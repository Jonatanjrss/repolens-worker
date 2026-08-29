# Message and integration contract

## Queue message v1

```json
{
  "version": 1,
  "job_id": "job-123",
  "repository_url": "https://github.com/org/repo",
  "ref": "main",
  "requested_at": "2026-08-26T12:00:00+00:00",
  "attempt": 0,
  "commit": "0123456789abcdef0123456789abcdef01234567"
}
```

`commit` is optional and pins the analysis to a 40–64 character hexadecimal commit. `job_id` is
the stable worker idempotency key. `attempt` starts at zero and is incremented only when the worker
schedules a retry. `requested_at` must include a timezone.

The repository URL must be plain HTTPS on `github.com` or `www.github.com`. Markdown links,
credentials, IP literals, query strings, fragments and non-standard ports are rejected.

API credentials are never included in queue messages. The worker reads `REPO_PROJECT_ID` and
`REPO_API_TOKEN` from its environment.

## API ingestion

The worker maps the RepoLens Core report to:

```text
POST /v1/projects/{REPO_PROJECT_ID}/runs
Authorization: Bearer {REPO_API_TOKEN}
```

The payload contains `commit_sha`, `branch`, `score`, `schema_version`, `scanned_at`, and normalized
rule results. Core statuses are mapped to the API status vocabulary by the HTTP adapter.

Response classification:

| Status | Worker classification |
|---|---|
| `200` | idempotent success |
| `201` | created success |
| `409` | permanent content conflict |
| `429` | transient/rate-limited |
| `5xx` | transient/downstream failure |
| other `4xx` | permanent request/authentication failure |

The API owns persistence idempotency by `(project_id, commit_sha)`. The worker additionally claims
`job_id` and `(project_id, resolved_commit)` in Redis to avoid duplicate processing without
blocking the same repository commit from being reported to a different project.

## State and retry contract

```text
queued → running → succeeded
                 ↘ retry_scheduled → running
queued/running/retry_scheduled → failed_permanent
```

`succeeded` and `failed_permanent` are terminal. Transient failures retry with capped exponential
backoff and jitter for at most five total attempts. Permanent failures and exhausted retries are
sent to the Dramatiq dead-letter queue.
