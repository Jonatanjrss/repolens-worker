# Changelog

## Unreleased

- Integrate the published RepoLens Core scanner and normalize reports for RepoLens API.
- Add authenticated project-scoped API ingestion and correct 200/201/409 classification.
- Fix Redis retry re-entry and Dramatiq delayed-message argument handling.
- Add bounded clone resources, pinned commits, HTTP redirect blocking and separate timeouts.
- Add structured logs, Prometheus metrics and a dead-letter actor.
- Add a complete local Compose stack with PostgreSQL, Redis and `repolens-api` installed by pip.
- Add a one-command local demonstration with safe project/token bootstrapping.
- Scope resolved-commit claims by project and run one Dramatiq process per constrained container.
- Disable the metrics HTTP server in the queue-producer CLI process.
- Add `.gitignore`, `.dockerignore`, `.env.example` and updated operational documentation.
- Add complete PyPI metadata, single-source versioning, a console entry point and explicit sdist
  contents.
- Add local release instructions plus OIDC Trusted Publishing workflows for TestPyPI and PyPI.
- Validate wheel, source distribution and rendered package metadata in CI.
- Restore compatibility with current Ruff and strict mypy while preserving worker behavior.
- Expand deterministic boundary, adapter, CLI, HTTP and smoke tests to 98% statement coverage.

## 0.1.0

- Initial safe synchronous processor and Dramatiq/Redis worker boundary.
