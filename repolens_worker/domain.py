"""Pure domain model: validation, state transitions, retry policy and processing."""

from __future__ import annotations

import ipaddress
import random
import re
from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum
from pathlib import Path
from typing import Protocol
from urllib.parse import urlparse


class JobState(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    RETRY_SCHEDULED = "retry_scheduled"
    FAILED_PERMANENT = "failed_permanent"


class ErrorClass(StrEnum):
    PERMANENT = "permanent"
    TRANSIENT = "transient"
    CONFLICT = "conflict"


class PermanentJobError(Exception):
    """An invalid request or non-retryable downstream response."""


class TransientJobError(Exception):
    """An error which may succeed on a later attempt."""


@dataclass(frozen=True, slots=True)
class AnalysisMessage:
    version: int
    job_id: str
    repository_url: str
    ref: str
    requested_at: datetime
    attempt: int = 0
    commit: str | None = None

    def __post_init__(self) -> None:
        if self.version != 1:
            raise PermanentJobError("unsupported message version")
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}", self.job_id):
            raise PermanentJobError("job_id has invalid format")
        if not self.ref or len(self.ref) > 256 or "\x00" in self.ref:
            raise PermanentJobError("ref is invalid")
        if self.attempt < 0:
            raise PermanentJobError("attempt cannot be negative")
        if self.commit is not None and not re.fullmatch(r"[0-9a-fA-F]{40,64}", self.commit):
            raise PermanentJobError("commit is invalid")
        if self.requested_at.tzinfo is None:
            raise PermanentJobError("requested_at must include timezone")
        validate_repository_url(self.repository_url)


def validate_repository_url(value: str) -> str:
    """Allow only public GitHub HTTPS URLs; reject SSRF-shaped inputs."""
    parsed = urlparse(value)
    if parsed.scheme != "https" or parsed.username or parsed.password:
        raise PermanentJobError("repository_url must be HTTPS without credentials")
    if parsed.port not in (None, 443):
        raise PermanentJobError("repository_url has an unsafe port")
    host = (parsed.hostname or "").rstrip(".").lower()
    if host not in {"github.com", "www.github.com"}:
        raise PermanentJobError("repository host is not allowed")
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        address = None
    if address is not None or not re.fullmatch(r"/[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+/?", parsed.path):
        raise PermanentJobError("repository_url is not a public GitHub repository URL")
    if parsed.query or parsed.fragment:
        raise PermanentJobError("repository_url cannot contain query or fragment")
    return value


ALLOWED_TRANSITIONS: dict[JobState, frozenset[JobState]] = {
    JobState.QUEUED: frozenset({JobState.RUNNING, JobState.FAILED_PERMANENT}),
    JobState.RUNNING: frozenset(
        {JobState.SUCCEEDED, JobState.RETRY_SCHEDULED, JobState.FAILED_PERMANENT}
    ),
    JobState.RETRY_SCHEDULED: frozenset({JobState.RUNNING, JobState.FAILED_PERMANENT}),
    JobState.SUCCEEDED: frozenset(),
    JobState.FAILED_PERMANENT: frozenset(),
}


def transition(current: JobState, target: JobState) -> JobState:
    if target not in ALLOWED_TRANSITIONS[current]:
        raise PermanentJobError(f"invalid transition {current} -> {target}")
    return target


def retry_delay(
    attempt: int, *, base: float = 1.0, cap: float = 300.0, jitter: float = 0.0
) -> float:
    if attempt < 1:
        raise ValueError("attempt must be positive")
    delay: float = min(cap, base * (2.0 ** (attempt - 1)))
    random_offset: float = random.random() * jitter if jitter else 0.0
    return delay + random_offset


class RepositoryGateway(Protocol):
    def clone(self, url: str, ref: str, destination: Path, commit: str | None = None) -> str: ...


class CoreAnalyzer(Protocol):
    def analyze(self, repository: Path, commit: str) -> dict[str, object]: ...


class ResultGateway(Protocol):
    def publish(self, job_id: str, commit: str, result: dict[str, object]) -> int: ...


class StateStore(Protocol):
    def claim(self, job_id: str, commit: str | None = None) -> bool: ...
    def claim_commit(self, commit: str) -> bool: ...
    def release_commit(self, commit: str) -> None: ...
    def set_state(self, job_id: str, state: JobState) -> None: ...


@dataclass(slots=True)
class ProcessOutcome:
    state: JobState
    error: ErrorClass | None = None
    delay: float | None = None


@dataclass(slots=True)
class Processor:
    repositories: RepositoryGateway
    analyzer: CoreAnalyzer
    results: ResultGateway
    state: StateStore
    max_attempts: int = 5
    retry_jitter: float = 1.0
    _clock: object = field(default=None, repr=False)

    def process(self, message: AnalysisMessage) -> ProcessOutcome:
        """Synchronous orchestration. No thread, queue, or network assumptions."""
        if not self.state.claim(message.job_id):
            return ProcessOutcome(JobState.SUCCEEDED)
        self.state.set_state(message.job_id, JobState.RUNNING)
        import tempfile

        try:
            with tempfile.TemporaryDirectory(prefix=f"repolens-{message.job_id}-") as directory:
                if message.commit is None:
                    commit = self.repositories.clone(
                        message.repository_url, message.ref, Path(directory)
                    )
                else:
                    commit = self.repositories.clone(
                        message.repository_url, message.ref, Path(directory), message.commit
                    )
                if not self.state.claim_commit(commit):
                    self.state.set_state(message.job_id, JobState.SUCCEEDED)
                    return ProcessOutcome(JobState.SUCCEEDED)
                result = {
                    **self.analyzer.analyze(Path(directory), commit),
                    "_branch": message.ref,
                    "_scanned_at": message.requested_at.isoformat(),
                }
                status = self.results.publish(message.job_id, commit, result)
                if status in (200, 201):
                    self.state.set_state(message.job_id, JobState.SUCCEEDED)
                    return ProcessOutcome(JobState.SUCCEEDED)
                if status == 429 or status >= 500:
                    raise TransientJobError(f"result API returned {status}")
                raise PermanentJobError(f"result API returned {status}")
        except TransientJobError:
            if "commit" in locals():
                self.state.release_commit(commit)
            if message.attempt + 1 >= self.max_attempts:
                self.state.set_state(message.job_id, JobState.FAILED_PERMANENT)
                return ProcessOutcome(JobState.FAILED_PERMANENT, ErrorClass.TRANSIENT)
            self.state.set_state(message.job_id, JobState.RETRY_SCHEDULED)
            return ProcessOutcome(
                JobState.RETRY_SCHEDULED,
                ErrorClass.TRANSIENT,
                retry_delay(message.attempt + 1, jitter=self.retry_jitter),
            )
        except PermanentJobError:
            if "commit" in locals():
                self.state.release_commit(commit)
            self.state.set_state(message.job_id, JobState.FAILED_PERMANENT)
            return ProcessOutcome(JobState.FAILED_PERMANENT, ErrorClass.PERMANENT)
        except (TimeoutError, ConnectionError, OSError):
            if "commit" in locals():
                self.state.release_commit(commit)
            if message.attempt + 1 >= self.max_attempts:
                self.state.set_state(message.job_id, JobState.FAILED_PERMANENT)
                return ProcessOutcome(JobState.FAILED_PERMANENT, ErrorClass.TRANSIENT)
            self.state.set_state(message.job_id, JobState.RETRY_SCHEDULED)
            return ProcessOutcome(
                JobState.RETRY_SCHEDULED,
                ErrorClass.TRANSIENT,
                retry_delay(message.attempt + 1, jitter=self.retry_jitter),
            )
