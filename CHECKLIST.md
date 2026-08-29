# Development checklist

This checklist records implemented behavior separately from remaining automated verification and
production hardening. A checked documentation item means the repository contains the corresponding
configuration or implementation; it does not replace CI evidence.

## Project baseline

- [x] Python 3.13 and `pyproject.toml`
- [x] Ruff lint and format configuration
- [x] Strict mypy configuration
- [x] Pytest with an 85% coverage gate
- [x] GitHub Actions for lint, format, types, tests and image build
- [x] Dependabot, pre-commit and `.editorconfig`
- [x] MIT license, contributing guide, security policy and changelog
- [x] `.gitignore`, `.dockerignore` and secret-safe `.env.example`
- [x] English code/documentation with a Portuguese operational README

## Package distribution

- [x] PEP 621 metadata with README, SPDX license expression, authors, classifiers and project URLs
- [x] Package version sourced from `repolens_worker.__version__`
- [x] Wheel and source-distribution contents declared and documented
- [x] `repolens-worker-enqueue` console entry point
- [x] Isolated build and strict Twine metadata/README validation in CI
- [x] Manual TestPyPI/PyPI release procedure without committed credentials
- [x] GitHub Actions workflow for OIDC Trusted Publishing
- [x] Local Python 3.13 verification: 75 tests passed with 98.26% statement coverage
- [ ] Create the `pypi` and `testpypi` GitHub environments
- [ ] Register pending Trusted Publishers for `repolens-worker` in PyPI and TestPyPI
- [ ] Publish and install the first TestPyPI release
- [ ] Publish and install the first PyPI release

## Worker behavior

- [x] Versioned message contract with boundary validation
- [x] Public GitHub HTTPS allow-list and credential/query/fragment rejection
- [x] Optional pinned commit and exact resolved-commit validation
- [x] Explicit states and terminal-state transition rules
- [x] Safe shallow Git commands with `shell=False` and timeout
- [x] Checkout file-count and byte limits
- [x] Temporary-directory cleanup through context management
- [x] Real `repolens-core` adapter without repository code execution
- [x] Core report conversion to RepoLens API ingestion schema
- [x] Authenticated `POST /v1/projects/{project_id}/runs`
- [x] API credentials supplied by environment and excluded from queue messages/logs
- [x] Redis claims for `job_id` and project-scoped resolved commit
- [x] Retry re-entry from `retry_scheduled` fixed with an atomic Redis script
- [x] Exponential backoff with jitter and bounded attempts
- [x] Dramatiq dead-letter actor for permanent/exhausted failures
- [x] Separate HTTP connect/read timeouts and disabled redirects
- [x] Prometheus duration/outcome/repository-size metrics
- [x] Structured JSON logs correlated by `job_id`

## Local integration

- [x] Compose services for PostgreSQL, Redis, RepoLens API and worker
- [x] Published `repolens-api` installed via pinned `pip` version
- [x] Development-only PostgreSQL schema initialization for the published API wheel
- [x] API and Redis healthchecks
- [x] Non-root worker with read-only root filesystem and temporary `/tmp`
- [x] One-command local demonstration in `scripts/local_demo.sh`
- [x] Automatic project/token creation without printing or queueing the token
- [x] Local credentials persisted with restricted permissions in ignored `.env.local`
- [x] Validated local flow: project → token → queue → Core → API report
- [x] Redis/Dramatiq/Core Compose smoke with a local repository fixture

## Automated verification still required

- [ ] Integration test for `RedisStateStore` against a real Redis instance
- [ ] Concurrency test with two real worker processes claiming the same job/commit
- [ ] Local Git/HTTP server tests covering clone timeout and oversized transfer
- [x] API/transport tests covering 200, 201, 409, 429, 500, redirects and connection/read timeout
- [ ] Cleanup tests for success, clone failure, API failure and cancellation
- [ ] Automated Compose test against the published RepoLens API and PostgreSQL
- [ ] CI evidence that the configured coverage remains at or above 85%
- [ ] CI evidence that wheel/sdist build and strict Twine validation pass

## Production hardening still required

- [ ] Publish Alembic migrations inside the `repolens-api` distribution; never use `create_all` in production
- [ ] Move development credentials to a deployment secret manager
- [ ] Enforce a transfer limit that also accounts for temporary Git object storage
- [ ] Define dead-letter retention, inspection, replay and alerting procedures
- [ ] Publish/scrape the Prometheus endpoint through deployment configuration
- [ ] Add Redis authentication/TLS and API TLS at the deployment boundary
