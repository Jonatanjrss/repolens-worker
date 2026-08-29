import json

import pytest

from repolens_worker import smoke


def test_smoke_repository_and_api(tmp_path, capsys) -> None:
    commit = smoke.SmokeRepository().clone("url", "main", tmp_path)
    assert commit == "0" * 40
    assert (tmp_path / "README.md").read_text(encoding="utf-8") == "fixture"
    assert smoke.SmokeApi().publish("job", commit, {"score": 99}) == 201
    assert "score=99" in capsys.readouterr().out


def test_smoke_actor_runs_processor(monkeypatch) -> None:
    stored = []

    class Analyzer:
        def analyze(self, repository, commit):
            return {"score": 100, "results": []}

    class Client:
        def set(self, *args, **kwargs) -> None:
            stored.append((args, kwargs))

    class Redis:
        @staticmethod
        def from_url(url):
            return Client()

    monkeypatch.setattr(smoke, "RepoLensCoreAnalyzer", Analyzer)
    monkeypatch.setattr(smoke.redis, "Redis", Redis)
    smoke.smoke_process.fn(
        json.dumps(
            {
                "job_id": "smoke-job",
                "repository_url": "https://github.com/acme/repo",
                "ref": "main",
                "requested_at": "2026-08-29T12:00:00+00:00",
            }
        )
    )
    assert stored[0][0][0] == smoke.RESULT_KEY
    assert stored[0][0][1] == "succeeded"


@pytest.mark.parametrize(("result", "fails"), [(b"succeeded", False), (None, True)])
def test_smoke_main_starts_and_stops_worker(monkeypatch, result, fails) -> None:
    events = []

    class Client:
        def delete(self, key) -> None:
            events.append(("delete", key))

        def get(self, key):
            events.append(("get", key))
            return result

    class Redis:
        @staticmethod
        def from_url(url):
            return Client()

    class Worker:
        def __init__(self, broker, queues) -> None:
            events.append(("worker", queues))

        def start(self) -> None:
            events.append("start")

        def stop(self) -> None:
            events.append("stop")

    monotonic = iter([0.0, 31.0] if fails else [0.0, 1.0])
    monkeypatch.setattr(smoke.redis, "Redis", Redis)
    monkeypatch.setattr(smoke.dramatiq, "Worker", Worker)
    monkeypatch.setattr(smoke.smoke_process, "send", lambda payload: events.append("sent"))
    monkeypatch.setattr(smoke.time, "monotonic", lambda: next(monotonic))
    if fails:
        with pytest.raises(SystemExit, match="smoke failed"):
            smoke.main()
    else:
        smoke.main()
    assert "start" in events
    assert "stop" in events
