"""Dramatiq boundary; all behavior remains in Processor."""

from __future__ import annotations

import json
import logging
import os
import time
from datetime import datetime
from types import SimpleNamespace
from urllib.parse import urlparse

import dramatiq
import redis
from dramatiq.brokers.redis import RedisBroker
from prometheus_client import start_http_server

from .adapters import GitCliGateway, JsonHttpResultGateway, RedisStateStore, RepoLensCoreAnalyzer
from .domain import AnalysisMessage, PermanentJobError, Processor
from .observability import PROCESSING_SECONDS, PROCESSING_TOTAL, configure_logging

logger = logging.getLogger("repolens.worker")
configure_logging()

REDIS_URL = os.environ.get("REDIS_URL", "redis://redis:6379/0")
REPO_API_URL = os.environ.get("REPO_API_URL", "")
REPO_PROJECT_ID = os.environ.get("REPO_PROJECT_ID", "")
REPO_API_TOKEN = os.environ.get("REPO_API_TOKEN", "")
dramatiq.set_broker(RedisBroker(url=REDIS_URL))  # type: ignore[no-untyped-call]

if metrics_port := os.environ.get("METRICS_PORT"):
    if os.environ.get("REPOLENS_DISABLE_METRICS_SERVER") == "1":
        metrics_port = None
if metrics_port:
    start_http_server(int(metrics_port))


@dramatiq.actor(queue_name="repolens-dlq", max_retries=0)
def dead_letter(payload: str) -> None:
    logger.error("job_dead_lettered", extra={"payload_size": len(payload)})


@dramatiq.actor(max_retries=0)
def process_analysis(payload: str) -> None:
    started = time.monotonic()
    data: dict[str, object] | None = None
    try:
        decoded: object = json.loads(payload)
        if not isinstance(decoded, dict):
            raise PermanentJobError("message must be a JSON object")
        data = {str(key): value for key, value in decoded.items()}
        raw_version = data["version"]
        raw_attempt = data.get("attempt", 0)
        if (
            not isinstance(raw_version, int)
            or isinstance(raw_version, bool)
            or not isinstance(raw_attempt, int)
            or isinstance(raw_attempt, bool)
        ):
            raise PermanentJobError("version and attempt must be integers")
        message = AnalysisMessage(
            version=raw_version,
            job_id=str(data["job_id"]),
            repository_url=str(data["repository_url"]),
            ref=str(data["ref"]),
            requested_at=datetime.fromisoformat(str(data["requested_at"])),
            attempt=raw_attempt,
            commit=str(data["commit"]) if data.get("commit") is not None else None,
        )
        if not REPO_API_URL or not REPO_PROJECT_ID or not REPO_API_TOKEN:
            raise PermanentJobError("REPO_API_URL, REPO_PROJECT_ID and REPO_API_TOKEN are required")
        client = redis.Redis.from_url(REDIS_URL)
        processor = Processor(
            GitCliGateway(),
            RepoLensCoreAnalyzer(),
            JsonHttpResultGateway(_HttpClient(REPO_API_URL), REPO_PROJECT_ID, REPO_API_TOKEN),
            RedisStateStore(client, scope=REPO_PROJECT_ID),
        )
        outcome = processor.process(message)
        PROCESSING_TOTAL.labels(outcome=outcome.state.value).inc()
        logger.info(
            "job_finished",
            extra={
                "job_id": message.job_id,
                "state": outcome.state.value,
                "attempt": message.attempt,
                "error": outcome.error.value if outcome.error else None,
                "retry_delay": outcome.delay,
            },
        )
        if outcome.state.value == "retry_scheduled":
            retry_payload = json.dumps({**data, "attempt": message.attempt + 1})
            process_analysis.send_with_options(
                args=(retry_payload,), delay=int((outcome.delay or 1) * 1000)
            )
        elif outcome.state.value == "failed_permanent":
            dead_letter.send(payload)
    except (PermanentJobError, KeyError, TypeError, ValueError, json.JSONDecodeError) as exc:
        PROCESSING_TOTAL.labels(outcome="failed_permanent").inc()
        logger.error("job_rejected", extra={"error": str(exc), "payload_size": len(payload)})
        dead_letter.send(payload)
    finally:
        PROCESSING_SECONDS.observe(time.monotonic() - started)


class _HttpClient:
    def __init__(self, base_url: str) -> None:
        parsed = urlparse(base_url)
        if parsed.scheme not in {"http", "https"} or not parsed.hostname:
            raise ValueError("REPO_API_URL must be an absolute HTTP(S) URL")
        self.scheme = parsed.scheme
        self.host = parsed.hostname
        self.port = parsed.port or (443 if parsed.scheme == "https" else 80)

    def post(
        self,
        path: str,
        *,
        json: dict[str, object],
        timeout: tuple[int, int],
        allow_redirects: bool,
        headers: dict[str, str] | None = None,
    ) -> object:
        if allow_redirects:
            raise ValueError("redirects are not supported")
        import http.client

        connection_type = (
            http.client.HTTPSConnection if self.scheme == "https" else http.client.HTTPConnection
        )
        connection = connection_type(self.host, self.port, timeout=timeout[0])
        try:
            connection.connect()
            if connection.sock is not None:
                connection.sock.settimeout(timeout[1])
            request_headers = {"Content-Type": "application/json", **(headers or {})}
            connection.request(
                "POST", path, body=__import__("json").dumps(json).encode(), headers=request_headers
            )
            response = connection.getresponse()
            response.read()
            return SimpleNamespace(status_code=response.status)
        except TimeoutError as exc:
            raise TimeoutError("result API request timed out") from exc
        except OSError as exc:
            raise ConnectionError("result API request failed") from exc
        finally:
            connection.close()
