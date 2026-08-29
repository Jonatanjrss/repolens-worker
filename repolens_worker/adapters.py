"""Replaceable infrastructure adapters. They are deliberately thin."""

from __future__ import annotations

import json
import subprocess
import time
from datetime import datetime
from pathlib import Path
from typing import Any

from .domain import JobState, PermanentJobError, TransientJobError
from .observability import REPOSITORY_BYTES


class GitCliGateway:
    def __init__(
        self,
        timeout_seconds: int = 120,
        max_bytes: int = 256 * 1024 * 1024,
        max_files: int = 100_000,
    ) -> None:
        self.timeout_seconds = timeout_seconds
        self.max_bytes = max_bytes
        self.max_files = max_files

    def clone(self, url: str, ref: str, destination: Path, commit: str | None = None) -> str:
        command = [
            "git",
            "clone",
            "--depth",
            "1",
            "--branch",
            ref,
            "--no-tags",
            url,
            str(destination),
        ]
        try:
            process = subprocess.Popen(
                command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, shell=False
            )
            deadline = time.monotonic() + self.timeout_seconds
            while process.poll() is None:
                if time.monotonic() >= deadline:
                    process.kill()
                    process.communicate()
                    raise TransientJobError("git operation timed out")
                self._check_limits(destination)
                time.sleep(0.05)
            stdout, stderr = process.communicate()
            if process.returncode:
                raise subprocess.CalledProcessError(process.returncode, command, stdout, stderr)
            if commit is not None:
                present = subprocess.run(
                    ["git", "-C", str(destination), "cat-file", "-e", f"{commit}^{{commit}}"],
                    check=False,
                    timeout=10,
                    shell=False,
                    capture_output=True,
                    text=True,
                )
                if present.returncode:
                    subprocess.run(
                        ["git", "-C", str(destination), "fetch", "--depth", "1", "origin", commit],
                        check=True,
                        timeout=30,
                        shell=False,
                        capture_output=True,
                        text=True,
                    )
                subprocess.run(
                    ["git", "-C", str(destination), "checkout", "--detach", commit],
                    check=True,
                    timeout=10,
                    shell=False,
                    capture_output=True,
                    text=True,
                )
            resolved_commit = subprocess.run(
                ["git", "-C", str(destination), "rev-parse", "HEAD"],
                check=True,
                timeout=10,
                shell=False,
                capture_output=True,
                text=True,
            ).stdout.strip()
        except subprocess.TimeoutExpired as exc:
            raise TransientJobError("git operation timed out") from exc
        except subprocess.CalledProcessError as exc:
            raise PermanentJobError("repository could not be cloned") from exc
        if len(resolved_commit) != 40 or (
            commit is not None and resolved_commit.lower() != commit.lower()
        ):
            raise PermanentJobError("git returned an invalid commit")
        self._check_limits(destination)
        return resolved_commit

    def _check_limits(self, destination: Path) -> None:
        if not destination.exists():
            return
        total = 0
        files = 0
        for path in destination.rglob("*"):
            if ".git" in path.parts or not path.is_file():
                continue
            files += 1
            if files > self.max_files:
                raise PermanentJobError("repository has too many files")
            total += path.stat().st_size
            if total > self.max_bytes:
                raise PermanentJobError("repository exceeds size limit")


class JsonHttpResultGateway:
    """HTTP implementation seam; production wiring can use any safe HTTP client."""

    def __init__(self, client: Any, project_id: str, token: str) -> None:
        self.client = client
        self.project_id = project_id
        self.token = token

    def publish(self, job_id: str, commit: str, result: dict[str, object]) -> int:
        del job_id
        payload = _core_report_to_api(commit, result)
        response = self.client.post(
            f"/v1/projects/{self.project_id}/runs",
            json=payload,
            timeout=(5, 30),
            allow_redirects=False,
            headers={"Authorization": f"Bearer {self.token}"},
        )
        return int(response.status_code)


def _core_report_to_api(commit: str, result: dict[str, object]) -> dict[str, object]:
    """Map the Core 1.0 report to the API's ingestion schema version 1."""
    raw_results = result.get("results", [])
    repository_bytes = result.get("_repository_bytes")
    if isinstance(repository_bytes, (int, float)):
        REPOSITORY_BYTES.set(float(repository_bytes))
    api_results: list[dict[str, object]] = []
    for item in raw_results if isinstance(raw_results, list) else []:
        if not isinstance(item, dict):
            continue
        status = str(item.get("status", "skipped"))
        mapped = (
            "passed"
            if status == "pass"
            else "failed"
            if status in {"fail", "warning"}
            else "skipped"
        )
        api_results.append(
            {
                "rule_id": str(item.get("rule_id", "unknown")),
                "status": mapped,
                "points": item.get("weight", 0) if mapped == "passed" else 0,
                "evidence": item.get("evidence"),
                "guidance": str(item.get("guidance", "See the rule finding for guidance.")),
            }
        )
    raw_score = result.get("score", 0)
    score = int(raw_score) if isinstance(raw_score, (int, float, str)) else 0
    return {
        "commit_sha": commit,
        "branch": str(result.get("_branch", "unknown")),
        "score": score,
        "schema_version": "1",
        "scanned_at": str(result.get("_scanned_at", datetime.now().astimezone().isoformat())),
        "results": api_results,
    }


class MemoryStateStore:
    """Deterministic store useful for unit tests and local smoke runs."""

    def __init__(self) -> None:
        self.states: dict[str, JobState] = {}
        self.commits: set[str] = set()

    def claim(self, job_id: str, commit: str | None = None) -> bool:
        if job_id in self.states and self.states[job_id] in {
            JobState.SUCCEEDED,
            JobState.RUNNING,
            JobState.FAILED_PERMANENT,
        }:
            return False
        if commit is not None and commit in self.commits:
            return False
        self.states.setdefault(job_id, JobState.QUEUED)
        return True

    def set_state(self, job_id: str, state: JobState) -> None:
        self.states[job_id] = state

    def claim_commit(self, commit: str) -> bool:
        if commit in self.commits:
            return False
        self.commits.add(commit)
        return True

    def release_commit(self, commit: str) -> None:
        self.commits.discard(commit)


class StaticAnalyzer:
    """Safe placeholder for RepoLens Core: reads metadata only, never imports repository code."""

    def analyze(self, repository: Path, commit: str) -> dict[str, object]:
        files = sum(
            1 for path in repository.rglob("*") if path.is_file() and ".git" not in path.parts
        )
        return {"commit": commit, "file_count": files}


class RepoLensCoreAnalyzer:
    """Adapter for the real Core package; repository code is only read by Core."""

    def analyze(self, repository: Path, commit: str) -> dict[str, object]:
        try:
            from repolens.api import scan_repository  # type: ignore[import-untyped]
            from repolens.reporting.json import render_json  # type: ignore[import-untyped]
        except ImportError as exc:
            raise PermanentJobError("repolens-core is not installed") from exc
        report = scan_repository(repository)
        decoded: object = json.loads(render_json(report))
        if not isinstance(decoded, dict):
            raise PermanentJobError("repolens-core returned an invalid report")
        payload: dict[str, object] = {}
        for key, value in decoded.items():
            payload[str(key)] = value
        payload["commit"] = commit
        payload["_repository_bytes"] = sum(
            path.stat().st_size
            for path in repository.rglob("*")
            if path.is_file() and ".git" not in path.parts
        )
        return payload


class RedisStateStore:
    def __init__(self, client: Any, scope: str = "global") -> None:
        self.client = client
        self.scope = scope

    def claim(self, job_id: str, commit: str | None = None) -> bool:
        key = f"repolens:job:{job_id}"
        del commit
        script = """
        local current = redis.call('GET', KEYS[1])
        if not current then
          redis.call('SET', KEYS[1], ARGV[1], 'EX', ARGV[2])
          return 1
        end
        local decoded = cjson.decode(current)
        if decoded['state'] == 'retry_scheduled' then
          redis.call('SET', KEYS[1], ARGV[1], 'EX', ARGV[2])
          return 1
        end
        return 0
        """
        return bool(self.client.eval(script, 1, key, json.dumps({"state": "queued"}), 86400))

    def set_state(self, job_id: str, state: JobState) -> None:
        self.client.set(f"repolens:job:{job_id}", json.dumps({"state": state.value}), ex=86400)

    def claim_commit(self, commit: str) -> bool:
        return bool(
            self.client.set(
                f"repolens:project:{self.scope}:commit:{commit}", "1", nx=True, ex=86400 * 30
            )
        )

    def release_commit(self, commit: str) -> None:
        self.client.delete(f"repolens:project:{self.scope}:commit:{commit}")
