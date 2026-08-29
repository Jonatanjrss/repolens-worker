# Contributing

Use Conventional Commits. Run `ruff check .`, `ruff format --check .`, `mypy`, and `pytest` before
opening a pull request.
Tests must use local fakes and must not access the public internet. Keep infrastructure behind
small protocols and preserve the terminal-state and idempotency guarantees.

Use `./scripts/local_demo.sh` for a manual end-to-end check. Never commit `.env`, `.env.local`, API
tokens, project credentials, database volumes or copied command output containing secrets.

Before proposing a release, update `repolens_worker.__version__`, run `python -m build` and
`python -m twine check --strict dist/*`, and verify that the release tag is exactly `v<version>`.
Follow `docs/PUBLISHING.md`; never add PyPI credentials to the repository.
