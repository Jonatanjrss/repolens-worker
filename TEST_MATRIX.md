# Deterministic test matrix

`Implemented` means an automated test exists in this repository. `Planned` remains required by
`SPECIFICATIONS.md` and is tracked in `CHECKLIST.md`.

| Area | Cases | Fixture/level | Status |
|---|---|---|---|
| URL policy | GitHub HTTPS; HTTP; credentials; IP/private shape; query | pure values | Implemented |
| message | version, job ID, ref, timezone, attempt, pinned commit | pure values | Implemented |
| state machine | allowed edge and terminal rejection | pure values | Partial |
| retry | 429/5xx scheduling; 4xx/409 permanent; deterministic delay | fake API | Implemented |
| idempotency | duplicate `job_id` | memory store | Implemented |
| API mapping | Core status/schema mapping, project path and Bearer header | fake client | Implemented |
| Redis retry claim | running rejected; `retry_scheduled` re-entry accepted | Redis-shaped fake | Implemented |
| cleanup | successful processing | temporary-directory tracker | Implemented |
| queue boundary | malformed JSON, strict integers, retry options and dead letter | actor function/fakes | Implemented |
| HTTP client | JSON body, auth header, redirects and transport timeout | connection fake | Implemented |
| observability | JSON context and root logger setup | log records/fakes | Implemented |
| Redis integration | atomic state/commit claims and expiration | real local Redis | Planned |
| concurrency | two worker processes, same job and same commit | Redis + Dramatiq | Planned |
| Git safety | clone, timeout, pinned commit and checkout file/byte limits | local Git + fakes | Partial |
| HTTP behavior | 200/201/409/429/500, transport timeout, no redirect | fakes | Implemented |
| cleanup failures | clone/API exception, timeout and cancellation | temp-dir tracker | Planned |
| Compose smoke | Redis queue → Dramatiq → Core → fake API | Compose/local fixture | Implemented |
| Full local stack | worker → published API → PostgreSQL | Compose | Manually validated |
| Quality gate | 75 tests and 98.26% statement coverage on Python 3.13 | isolated container | Implemented |
