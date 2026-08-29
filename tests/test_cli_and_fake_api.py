import io
import json

from repolens_worker import cli, fake_api, worker


def test_cli_reads_stdin_and_enqueues_json(monkeypatch) -> None:
    sent = []
    monkeypatch.setattr(cli.sys, "stdin", io.StringIO('{"version": 1, "job_id": "job"}'))
    monkeypatch.setattr(worker.process_analysis, "send", sent.append)
    monkeypatch.delenv("REPOLENS_DISABLE_METRICS_SERVER", raising=False)
    cli.main()
    assert json.loads(sent[0]) == {"version": 1, "job_id": "job"}
    assert cli.os.environ["REPOLENS_DISABLE_METRICS_SERVER"] == "1"


def test_fake_api_handler_reads_body_and_returns_created() -> None:
    handler = object.__new__(fake_api.Handler)
    body = b'{"commit_sha":"abc"}'
    handler.path = "/v1/projects/project-1/runs"
    handler.headers = {"Content-Length": str(len(body))}
    handler.rfile = io.BytesIO(body)
    responses = []
    handler.send_response = responses.append
    handler.end_headers = lambda: responses.append("ended")
    handler.do_POST()
    handler.log_message("ignored %s", "value")
    assert responses == [201, "ended"]


def test_fake_api_handler_rejects_invalid_path() -> None:
    handler = object.__new__(fake_api.Handler)
    body = b"{}"
    handler.path = "/wrong"
    handler.headers = {"Content-Length": str(len(body))}
    handler.rfile = io.BytesIO(body)
    responses = []
    handler.send_response = responses.append
    handler.end_headers = lambda: responses.append("ended")
    handler.do_POST()
    assert responses == [404, "ended"]


def test_fake_api_main_serves_forever(monkeypatch) -> None:
    calls = []

    class Server:
        def __init__(self, address, handler) -> None:
            calls.extend([address, handler])

        def serve_forever(self) -> None:
            calls.append("served")

    monkeypatch.setattr(fake_api, "HTTPServer", Server)
    fake_api.main()
    assert calls == [("0.0.0.0", 8080), fake_api.Handler, "served"]
