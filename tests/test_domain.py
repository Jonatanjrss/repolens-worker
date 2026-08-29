from datetime import UTC, datetime

import pytest

from repolens_worker.adapters import MemoryStateStore
from repolens_worker.domain import (
    AnalysisMessage,
    ErrorClass,
    JobState,
    PermanentJobError,
    Processor,
    ProcessOutcome,
    TransientJobError,
    retry_delay,
    transition,
    validate_repository_url,
)


def message(attempt=0):
    return AnalysisMessage(
        1, "job-1", "https://github.com/acme/repo", "main", datetime.now(UTC), attempt
    )


@pytest.mark.parametrize(
    "url",
    [
        "http://github.com/a/b",
        "https://127.0.0.1/a/b",
        "https://user:pass@github.com/a/b",
        "https://gitlab.com/a/b",
        "https://github.com/a/b?x=1",
    ],
)
def test_url_policy_rejects_ssrf_and_unsupported_hosts(url):
    with pytest.raises(PermanentJobError):
        validate_repository_url(url)


def test_url_policy_accepts_public_github():
    assert validate_repository_url("https://github.com/a-b/repo_1")


def test_state_machine_is_terminal():
    assert transition(JobState.QUEUED, JobState.RUNNING) == JobState.RUNNING
    with pytest.raises(PermanentJobError):
        transition(JobState.SUCCEEDED, JobState.RUNNING)


def test_retry_is_bounded_and_deterministic_without_jitter():
    assert retry_delay(1) == 1
    assert retry_delay(3) == 4
    assert retry_delay(99, cap=10) == 10


class Repo:
    def clone(self, url, ref, destination):
        (destination / "safe.txt").write_text("data")
        return "a" * 40


class Core:
    def analyze(self, repository, commit):
        assert repository.exists()
        return {"ok": True}


class Api:
    def __init__(self, status=201):
        self.status = status

    def publish(self, job_id, commit, result):
        return self.status


@pytest.mark.parametrize("status", [200, 201])
def test_processor_success_and_cleanup(monkeypatch, tmp_path, status):
    made = []
    original = __import__("tempfile").TemporaryDirectory

    class Tracking(original):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            made.append(self)

    monkeypatch.setattr("tempfile.TemporaryDirectory", Tracking)
    store = MemoryStateStore()
    outcome = Processor(Repo(), Core(), Api(status), store).process(message())
    assert outcome == ProcessOutcome(JobState.SUCCEEDED)
    assert not made[0].name or not __import__("os").path.exists(made[0].name)


@pytest.mark.parametrize("status", [429, 500, 503])
def test_transient_api_is_scheduled(status):
    store = MemoryStateStore()
    outcome = Processor(Repo(), Core(), Api(status), store).process(message())
    assert outcome.state == JobState.RETRY_SCHEDULED
    assert outcome.error == ErrorClass.TRANSIENT


def test_duplicate_job_is_idempotent():
    store = MemoryStateStore()
    processor = Processor(Repo(), Core(), Api(), store)
    assert processor.process(message()).state == JobState.SUCCEEDED
    assert processor.process(message()).state == JobState.SUCCEEDED


def test_permanent_api_failure_does_not_retry():
    outcome = Processor(Repo(), Core(), Api(400), MemoryStateStore()).process(message())
    assert outcome.state == JobState.FAILED_PERMANENT
    assert outcome.error == ErrorClass.PERMANENT


def test_api_content_conflict_is_permanent() -> None:
    outcome = Processor(Repo(), Core(), Api(409), MemoryStateStore()).process(message())
    assert outcome.state == JobState.FAILED_PERMANENT
    assert outcome.error == ErrorClass.PERMANENT


@pytest.mark.parametrize(
    ("overrides", "message_text"),
    [
        ({"version": 2}, "unsupported message version"),
        ({"job_id": "bad id"}, "job_id"),
        ({"ref": ""}, "ref is invalid"),
        ({"ref": "bad\x00ref"}, "ref is invalid"),
        ({"attempt": -1}, "attempt cannot be negative"),
        ({"requested_at": datetime.now()}, "include timezone"),
    ],
)
def test_message_boundary_validation(overrides, message_text) -> None:
    values = {
        "version": 1,
        "job_id": "job-1",
        "repository_url": "https://github.com/acme/repo",
        "ref": "main",
        "requested_at": datetime.now(UTC),
        "attempt": 0,
    }
    values.update(overrides)
    with pytest.raises(PermanentJobError, match=message_text):
        AnalysisMessage(**values)


@pytest.mark.parametrize(
    "url",
    [
        "https://github.com:444/acme/repo",
        "https://github.com/acme",
        "https://github.com/acme/repo#readme",
    ],
)
def test_url_policy_rejects_unsafe_ports_paths_and_fragments(url) -> None:
    with pytest.raises(PermanentJobError):
        validate_repository_url(url)


def test_retry_rejects_invalid_attempt_and_applies_jitter(monkeypatch) -> None:
    with pytest.raises(ValueError, match="positive"):
        retry_delay(0)
    monkeypatch.setattr("repolens_worker.domain.random.random", lambda: 0.5)
    assert retry_delay(2, base=2, jitter=4) == 6


class PinnedRepo:
    def __init__(self) -> None:
        self.commit = None

    def clone(self, url, ref, destination, commit=None):
        self.commit = commit
        return commit or "a" * 40


def test_processor_passes_pinned_commit_and_skips_duplicate_commit() -> None:
    repository = PinnedRepo()
    store = MemoryStateStore()
    pinned = "b" * 40
    assert store.claim_commit(pinned)
    outcome = Processor(repository, Core(), Api(), store).process(
        AnalysisMessage(
            1,
            "pinned-job",
            "https://github.com/acme/repo",
            "main",
            datetime.now(UTC),
            commit=pinned,
        )
    )
    assert outcome.state == JobState.SUCCEEDED
    assert repository.commit == pinned


class RaisingCore:
    def __init__(self, error) -> None:
        self.error = error

    def analyze(self, repository, commit):
        raise self.error


@pytest.mark.parametrize("error", [TransientJobError("temporary"), TimeoutError("timeout")])
def test_processor_schedules_retry_and_releases_commit(error) -> None:
    store = MemoryStateStore()
    outcome = Processor(Repo(), RaisingCore(error), Api(), store, retry_jitter=0).process(message())
    assert outcome == ProcessOutcome(JobState.RETRY_SCHEDULED, ErrorClass.TRANSIENT, 1)
    assert store.claim_commit("a" * 40)


@pytest.mark.parametrize("error", [TransientJobError("temporary"), ConnectionError("offline")])
def test_processor_exhausts_transient_failures(error) -> None:
    store = MemoryStateStore()
    outcome = Processor(Repo(), RaisingCore(error), Api(), store, max_attempts=1).process(message())
    assert outcome == ProcessOutcome(JobState.FAILED_PERMANENT, ErrorClass.TRANSIENT)
    assert store.claim_commit("a" * 40)


def test_processor_classifies_permanent_analyzer_failure() -> None:
    store = MemoryStateStore()
    outcome = Processor(
        Repo(), RaisingCore(PermanentJobError("bad repository")), Api(), store
    ).process(message())
    assert outcome == ProcessOutcome(JobState.FAILED_PERMANENT, ErrorClass.PERMANENT)
    assert store.claim_commit("a" * 40)
