# ADR-0001: Dramatiq and Redis

Status: accepted.

Dramatiq is selected for a small Python worker with explicit retry scheduling and Redis as the
already-required minimal persistence/queue. Celery offers a larger feature surface and more
configuration; RQ is simpler but has weaker first-class message middleware and retry ergonomics
for this demonstration. The choice is reversible because queue access is isolated at `worker.py`.

The synchronous `Processor` is intentionally dependency-injected. This keeps security policy and
state behavior deterministic, prevents the worker framework from becoming business logic, and
allows fake Git/API/Redis adapters in CI.
