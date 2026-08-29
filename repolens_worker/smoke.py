"""Compose smoke path: Redis queue -> Dramatiq actor -> Core -> result API fake."""

import json
import os
import time
from datetime import UTC, datetime
from pathlib import Path

import dramatiq
import redis
from dramatiq.brokers.redis import RedisBroker

from .adapters import MemoryStateStore, RepoLensCoreAnalyzer
from .domain import AnalysisMessage, Processor

REDIS_URL = os.environ.get("REDIS_URL", "redis://localhost:6379/0")
broker = RedisBroker(url=REDIS_URL, middleware=[])  # type: ignore[no-untyped-call]
dramatiq.set_broker(broker)
RESULT_KEY = "repolens:smoke:result"


class SmokeRepository:
    def clone(self, url: str, ref: str, destination: Path, commit: str | None = None) -> str:
        del url, ref, commit
        (destination / "README.md").write_text("fixture", encoding="utf-8")
        return "0" * 40


class SmokeApi:
    def publish(self, job_id: str, commit: str, result: dict[str, object]) -> int:
        print(f"smoke result job_id={job_id} commit={commit} score={result['score']}")
        return 201


@dramatiq.actor
def smoke_process(payload: str) -> None:
    data = json.loads(payload)
    message = AnalysisMessage(
        1,
        data["job_id"],
        data["repository_url"],
        data["ref"],
        datetime.fromisoformat(data["requested_at"]),
    )
    outcome = Processor(
        SmokeRepository(), RepoLensCoreAnalyzer(), SmokeApi(), MemoryStateStore()
    ).process(message)
    redis.Redis.from_url(REDIS_URL).set(RESULT_KEY, outcome.state.value, ex=60)


def main() -> None:
    client = redis.Redis.from_url(REDIS_URL)
    client.delete(RESULT_KEY)
    worker = dramatiq.Worker(broker, queues=["default"])  # type: ignore[no-untyped-call]
    worker.start()  # type: ignore[no-untyped-call]
    try:
        smoke_process.send(
            json.dumps(
                {
                    "job_id": "compose-smoke",
                    "repository_url": "https://github.com/example/repo",
                    "ref": "main",
                    "requested_at": datetime.now(UTC).isoformat(),
                }
            )
        )
        deadline = time.monotonic() + 30
        result = None
        while time.monotonic() < deadline:
            result = client.get(RESULT_KEY)
            if result:
                break
            time.sleep(0.1)
        if result != b"succeeded":
            raise SystemExit(f"smoke failed: {result!r}")
        print("smoke succeeded")
    finally:
        worker.stop()  # type: ignore[no-untyped-call]


if __name__ == "__main__":
    main()
