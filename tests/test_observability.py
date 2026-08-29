import json
import logging

from repolens_worker.observability import JsonFormatter, configure_logging


def test_json_formatter_includes_context_without_unknown_fields() -> None:
    record = logging.LogRecord("worker", logging.INFO, __file__, 1, "finished", (), None)
    record.job_id = "job-1"
    record.state = "succeeded"
    payload = json.loads(JsonFormatter().format(record))
    assert payload["level"] == "INFO"
    assert payload["message"] == "finished"
    assert payload["job_id"] == "job-1"
    assert payload["state"] == "succeeded"
    assert "token" not in payload


def test_configure_logging_replaces_root_handlers() -> None:
    root = logging.getLogger()
    original_handlers = root.handlers.copy()
    original_level = root.level
    try:
        configure_logging()
        assert len(root.handlers) == 1
        assert isinstance(root.handlers[0].formatter, JsonFormatter)
        assert root.level == logging.INFO
    finally:
        root.handlers = original_handlers
        root.setLevel(original_level)
