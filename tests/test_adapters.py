import builtins
import subprocess
from datetime import UTC, datetime

import pytest

from repolens_worker import adapters
from repolens_worker.adapters import (
    GitCliGateway,
    JsonHttpResultGateway,
    MemoryStateStore,
    RedisStateStore,
    RepoLensCoreAnalyzer,
    StaticAnalyzer,
    _core_report_to_api,
)
from repolens_worker.domain import (
    AnalysisMessage,
    JobState,
    PermanentJobError,
    TransientJobError,
)


def test_core_report_is_normalized_for_api() -> None:
    payload = _core_report_to_api(
        "a" * 40,
        {
            "score": 87,
            "_branch": "main",
            "_scanned_at": "2026-08-29T12:00:00+00:00",
            "results": [
                {
                    "rule_id": "R1",
                    "status": "pass",
                    "weight": 10,
                    "evidence": [],
                    "guidance": "Keep it up.",
                },
                {
                    "rule_id": "R2",
                    "status": "warning",
                    "weight": 5,
                    "evidence": [],
                    "guidance": "Improve it.",
                },
            ],
        },
    )
    assert payload["schema_version"] == "1"
    assert payload["commit_sha"] == "a" * 40
    assert payload["results"][0]["status"] == "passed"  # type: ignore[index]
    assert payload["results"][1]["status"] == "failed"  # type: ignore[index]


def test_core_report_handles_unknown_values_and_records_size() -> None:
    payload = _core_report_to_api(
        "b" * 40,
        {
            "score": object(),
            "_repository_bytes": 12.5,
            "results": [None, {"rule_id": "R3", "status": "unknown"}],
        },
    )
    assert payload["score"] == 0
    assert payload["branch"] == "unknown"
    assert payload["results"][0]["status"] == "skipped"  # type: ignore[index]


def test_core_report_ignores_non_list_results() -> None:
    payload = _core_report_to_api("c" * 40, {"score": "7", "results": {"bad": "shape"}})
    assert payload["score"] == 7
    assert payload["results"] == []


def test_api_gateway_uses_project_path_and_bearer_token() -> None:
    class Client:
        def post(self, path, **kwargs):
            self.path, self.kwargs = path, kwargs
            return type("Response", (), {"status_code": 201})()

    client = Client()
    status = JsonHttpResultGateway(client, "project-1", "secret").publish(
        "job-1", "a" * 40, {"score": 1, "results": []}
    )
    assert status == 201
    assert client.path == "/v1/projects/project-1/runs"
    assert client.kwargs["headers"] == {"Authorization": "Bearer secret"}


@pytest.mark.parametrize("commit", ["short", "g" * 40])
def test_message_rejects_invalid_pinned_commit(commit: str) -> None:
    with pytest.raises(PermanentJobError):
        AnalysisMessage(
            1, "job-1", "https://github.com/a/b", "main", datetime.now(UTC), commit=commit
        )


def test_redis_claim_allows_retry_but_not_running_job() -> None:
    class RedisFake:
        def __init__(self):
            self.value = None

        def eval(self, script, keys, key, queued, expiry):
            del script, keys, key, expiry
            if self.value is None or self.value == '{"state": "retry_scheduled"}':
                self.value = queued
                return 1
            return 0

        def set(self, *args, **kwargs):
            del kwargs
            self.value = args[1]

        def delete(self, *args):
            del args

    store = RedisStateStore(RedisFake())
    assert store.claim("job-1")
    store.set_state("job-1", JobState.RUNNING)
    assert not store.claim("job-1")
    store.set_state("job-1", JobState.RETRY_SCHEDULED)
    assert store.claim("job-1")


def test_redis_commit_claim_is_scoped_by_project() -> None:
    class RedisFake:
        def __init__(self) -> None:
            self.keys: list[str] = []

        def set(self, key, *args, **kwargs):
            del args, kwargs
            self.keys.append(key)
            return True

        def delete(self, key):
            self.keys.append(key)

    client = RedisFake()
    store = RedisStateStore(client, scope="project-123")
    assert store.claim_commit("a" * 40)
    store.release_commit("a" * 40)
    assert client.keys == [
        f"repolens:project:project-123:commit:{'a' * 40}",
        f"repolens:project:project-123:commit:{'a' * 40}",
    ]


def test_memory_store_commit_and_terminal_claims() -> None:
    store = MemoryStateStore()
    assert store.claim("job")
    store.set_state("job", JobState.SUCCEEDED)
    assert not store.claim("job")
    assert store.claim_commit("a" * 40)
    assert not store.claim_commit("a" * 40)
    assert not store.claim("other", "a" * 40)
    store.release_commit("a" * 40)
    assert store.claim_commit("a" * 40)


def test_static_analyzer_counts_only_checkout_files(tmp_path) -> None:
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "main.py").write_text("pass", encoding="utf-8")
    (tmp_path / ".git").mkdir()
    (tmp_path / ".git" / "config").write_text("ignored", encoding="utf-8")
    assert StaticAnalyzer().analyze(tmp_path, "a" * 40) == {
        "commit": "a" * 40,
        "file_count": 1,
    }


def _git(repository, *args: str) -> str:
    return subprocess.run(
        ["git", "-C", str(repository), *args],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()


def _create_git_repository(repository) -> tuple[str, str]:
    repository.mkdir()
    subprocess.run(
        ["git", "init", "-b", "main", str(repository)], check=True, capture_output=True, text=True
    )
    _git(repository, "config", "user.email", "tests@example.invalid")
    _git(repository, "config", "user.name", "RepoLens Tests")
    (repository / "README.md").write_text("first", encoding="utf-8")
    _git(repository, "add", "README.md")
    _git(repository, "commit", "-m", "first")
    first = _git(repository, "rev-parse", "HEAD")
    (repository / "README.md").write_text("second", encoding="utf-8")
    _git(repository, "commit", "-am", "second")
    return first, _git(repository, "rev-parse", "HEAD")


def test_git_gateway_clones_and_checks_out_pinned_commits(tmp_path) -> None:
    source = tmp_path / "source"
    first, latest = _create_git_repository(source)
    gateway = GitCliGateway(timeout_seconds=10, max_bytes=1024 * 1024)

    assert gateway.clone(source.as_uri(), "main", tmp_path / "latest") == latest
    assert gateway.clone(source.as_uri(), "main", tmp_path / "pinned-latest", latest) == latest
    assert gateway.clone(source.as_uri(), "main", tmp_path / "pinned-first", first) == first


def test_git_gateway_classifies_clone_and_command_timeouts(tmp_path, monkeypatch) -> None:
    with pytest.raises(PermanentJobError, match="could not be cloned"):
        GitCliGateway(timeout_seconds=10).clone(
            (tmp_path / "missing").as_uri(), "main", tmp_path / "clone"
        )

    class PendingProcess:
        returncode = None
        killed = False

        def poll(self):
            return None

        def kill(self):
            self.killed = True

        def communicate(self):
            return "", ""

    process = PendingProcess()
    monotonic_values = iter([0.0, 2.0])
    monkeypatch.setattr(adapters.subprocess, "Popen", lambda *args, **kwargs: process)
    monkeypatch.setattr(adapters.time, "monotonic", lambda: next(monotonic_values))
    with pytest.raises(TransientJobError, match="timed out"):
        GitCliGateway(timeout_seconds=1).clone("url", "main", tmp_path / "timeout")
    assert process.killed


def test_git_gateway_classifies_subprocess_timeout(tmp_path, monkeypatch) -> None:
    class FinishedProcess:
        returncode = 0

        def poll(self):
            return 0

        def communicate(self):
            return "", ""

    monkeypatch.setattr(adapters.subprocess, "Popen", lambda *args, **kwargs: FinishedProcess())
    monkeypatch.setattr(
        adapters.subprocess,
        "run",
        lambda *args, **kwargs: (_ for _ in ()).throw(
            subprocess.TimeoutExpired(cmd="git", timeout=10)
        ),
    )
    with pytest.raises(TransientJobError, match="timed out"):
        GitCliGateway().clone("url", "main", tmp_path / "timeout")


def test_git_gateway_enforces_checkout_limits(tmp_path) -> None:
    missing = tmp_path / "missing"
    GitCliGateway()._check_limits(missing)

    checkout = tmp_path / "checkout"
    checkout.mkdir()
    (checkout / "one").write_text("1", encoding="utf-8")
    with pytest.raises(PermanentJobError, match="too many files"):
        GitCliGateway(max_files=0)._check_limits(checkout)
    with pytest.raises(PermanentJobError, match="size limit"):
        GitCliGateway(max_bytes=0)._check_limits(checkout)


def test_core_analyzer_normalizes_json_and_rejects_wrong_shape(tmp_path, monkeypatch) -> None:
    from repolens import api as core_api
    from repolens.reporting import json as report_json

    (tmp_path / "file.py").write_text("pass", encoding="utf-8")
    monkeypatch.setattr(core_api, "scan_repository", lambda repository: {"root": str(repository)})
    monkeypatch.setattr(report_json, "render_json", lambda report: '{"score": 10}')
    payload = RepoLensCoreAnalyzer().analyze(tmp_path, "d" * 40)
    assert payload["score"] == 10
    assert payload["commit"] == "d" * 40
    assert payload["_repository_bytes"] == 4

    monkeypatch.setattr(report_json, "render_json", lambda report: "[]")
    with pytest.raises(PermanentJobError, match="invalid report"):
        RepoLensCoreAnalyzer().analyze(tmp_path, "d" * 40)


def test_core_analyzer_classifies_missing_dependency(tmp_path, monkeypatch) -> None:
    original_import = builtins.__import__

    def blocked_import(name, *args, **kwargs):
        if name == "repolens.api":
            raise ImportError("blocked for test")
        return original_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", blocked_import)
    with pytest.raises(PermanentJobError, match="not installed"):
        RepoLensCoreAnalyzer().analyze(tmp_path, "d" * 40)
