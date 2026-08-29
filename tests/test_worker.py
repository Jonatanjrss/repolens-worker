import http.client
import json
import logging
from types import SimpleNamespace

import pytest

from repolens_worker import worker
from repolens_worker.domain import ErrorClass, JobState, ProcessOutcome


def _message(**overrides) -> str:
    data = {
        "version": 1,
        "job_id": "job-1",
        "repository_url": "https://github.com/acme/repo",
        "ref": "main",
        "requested_at": "2026-08-29T12:00:00+00:00",
        "attempt": 0,
    }
    data.update(overrides)
    return json.dumps(data)


def _configure_processor(monkeypatch, outcome: ProcessOutcome):
    captured = {}

    class FakeRedis:
        @staticmethod
        def from_url(url):
            captured["redis_url"] = url
            return object()

    class FakeProcessor:
        def __init__(self, *args) -> None:
            captured["processor_args"] = args

        def process(self, message):
            captured["message"] = message
            return outcome

    monkeypatch.setattr(worker.redis, "Redis", FakeRedis)
    monkeypatch.setattr(worker, "Processor", FakeProcessor)
    monkeypatch.setattr(worker, "REPO_API_URL", "http://api:8000")
    monkeypatch.setattr(worker, "REPO_PROJECT_ID", "project-1")
    monkeypatch.setattr(worker, "REPO_API_TOKEN", "secret")
    return captured


def test_worker_processes_success(monkeypatch) -> None:
    captured = _configure_processor(monkeypatch, ProcessOutcome(JobState.SUCCEEDED))
    dead_letters = []
    monkeypatch.setattr(worker.dead_letter, "send", dead_letters.append)
    worker.process_analysis.fn(_message())
    assert captured["message"].job_id == "job-1"
    assert captured["redis_url"] == worker.REDIS_URL
    assert dead_letters == []


def test_worker_schedules_retry_with_keyword_options(monkeypatch) -> None:
    _configure_processor(
        monkeypatch,
        ProcessOutcome(JobState.RETRY_SCHEDULED, ErrorClass.TRANSIENT, delay=1.25),
    )
    scheduled = []

    def send_with_options(**options) -> None:
        scheduled.append(options)

    monkeypatch.setattr(worker.process_analysis, "send_with_options", send_with_options)
    worker.process_analysis.fn(_message(attempt=2))
    retry_payload = json.loads(scheduled[0]["args"][0])
    assert retry_payload["attempt"] == 3
    assert scheduled[0]["delay"] == 1250


def test_worker_dead_letters_terminal_outcome(monkeypatch) -> None:
    _configure_processor(
        monkeypatch,
        ProcessOutcome(JobState.FAILED_PERMANENT, ErrorClass.PERMANENT),
    )
    dead_letters = []
    monkeypatch.setattr(worker.dead_letter, "send", dead_letters.append)
    payload = _message()
    worker.process_analysis.fn(payload)
    assert dead_letters == [payload]


@pytest.mark.parametrize(
    "payload",
    [
        "not-json",
        "[]",
        "{}",
        _message(version=True),
        _message(attempt=False),
    ],
)
def test_worker_rejects_invalid_messages(monkeypatch, payload) -> None:
    dead_letters = []
    monkeypatch.setattr(worker.dead_letter, "send", dead_letters.append)
    worker.process_analysis.fn(payload)
    assert dead_letters == [payload]


def test_worker_requires_api_credentials(monkeypatch) -> None:
    dead_letters = []
    monkeypatch.setattr(worker, "REPO_API_URL", "")
    monkeypatch.setattr(worker, "REPO_PROJECT_ID", "")
    monkeypatch.setattr(worker, "REPO_API_TOKEN", "")
    monkeypatch.setattr(worker.dead_letter, "send", dead_letters.append)
    payload = _message()
    worker.process_analysis.fn(payload)
    assert dead_letters == [payload]


def test_dead_letter_logs_only_payload_size(caplog) -> None:
    with caplog.at_level(logging.ERROR, logger="repolens.worker"):
        worker.dead_letter.fn("secret-payload")
    assert caplog.records[-1].payload_size == len("secret-payload")
    assert "secret-payload" not in caplog.records[-1].getMessage()


class FakeSocket:
    def __init__(self) -> None:
        self.timeout = None

    def settimeout(self, timeout) -> None:
        self.timeout = timeout


class FakeConnection:
    instances = []
    error = None

    def __init__(self, host, port, timeout) -> None:
        self.host = host
        self.port = port
        self.connect_timeout = timeout
        self.sock = FakeSocket()
        self.request_data = None
        self.closed = False
        self.__class__.instances.append(self)

    def connect(self) -> None:
        if self.error is not None:
            raise self.error

    def request(self, method, path, body, headers) -> None:
        self.request_data = (method, path, json.loads(body), headers)

    def getresponse(self):
        return SimpleNamespace(status=201, read=lambda: b"")

    def close(self) -> None:
        self.closed = True


def test_http_client_posts_json_with_separate_timeouts(monkeypatch) -> None:
    FakeConnection.instances.clear()
    FakeConnection.error = None
    monkeypatch.setattr(http.client, "HTTPConnection", FakeConnection)
    client = worker._HttpClient("http://api.example:8080")
    response = client.post(
        "/runs",
        json={"score": 10},
        timeout=(2, 7),
        allow_redirects=False,
        headers={"Authorization": "Bearer token"},
    )
    connection = FakeConnection.instances[-1]
    assert response.status_code == 201
    assert connection.connect_timeout == 2
    assert connection.sock.timeout == 7
    assert connection.request_data[0:3] == ("POST", "/runs", {"score": 10})
    assert connection.closed


@pytest.mark.parametrize("url", ["api:8000", "ftp://api.example", "http:///missing-host"])
def test_http_client_rejects_invalid_base_url(url) -> None:
    with pytest.raises(ValueError, match="absolute"):
        worker._HttpClient(url)


def test_http_client_rejects_redirect_mode() -> None:
    with pytest.raises(ValueError, match="redirects"):
        worker._HttpClient("https://api.example").post(
            "/runs", json={}, timeout=(1, 1), allow_redirects=True
        )


@pytest.mark.parametrize(
    ("error", "expected"),
    [(TimeoutError("slow"), TimeoutError), (OSError("offline"), ConnectionError)],
)
def test_http_client_classifies_transport_errors(monkeypatch, error, expected) -> None:
    FakeConnection.instances.clear()
    FakeConnection.error = error
    monkeypatch.setattr(http.client, "HTTPConnection", FakeConnection)
    with pytest.raises(expected):
        worker._HttpClient("http://api.example").post(
            "/runs", json={}, timeout=(1, 2), allow_redirects=False
        )
    assert FakeConnection.instances[-1].closed
