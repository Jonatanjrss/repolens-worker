# Publishing RepoLens Worker

This document covers the first registration and subsequent releases of the `repolens-worker`
distribution. Publishing is intentionally separate from deploying a running worker.

## Release invariants

- `repolens_worker.__version__` is the single package-version source.
- A release tag must be exactly `v<version>`, for example `v0.1.0`.
- Build one wheel and one source distribution from a clean checkout.
- Upload the exact artifacts validated in TestPyPI to PyPI; do not rebuild between indexes.
- PyPI versions are immutable. Increment the version before rebuilding a rejected or changed
  release that has already been uploaded.
- Never commit a PyPI token, `.pypirc`, `.env` file or copied command output containing a token.

## Build and inspect locally

Python 3.13 is required:

```sh
python3.13 -m venv .venv-release
. .venv-release/bin/activate
python -m pip install --upgrade pip
python -m pip install '.[release]'

rm -rf ./build ./dist ./repolens_worker.egg-info
python -m build
python -m twine check --strict dist/*
```

The result must contain one `repolens_worker-<version>-py3-none-any.whl` and one
`repolens_worker-<version>.tar.gz`. Test the wheel without using the source checkout as the import
location. From the repository root, use a temporary virtual environment and an absolute wheel
path:

```sh
RELEASE_ROOT="$PWD"
PACKAGE_TEST_DIR="$(mktemp -d)"
python3.13 -m venv "$PACKAGE_TEST_DIR/venv"
"$PACKAGE_TEST_DIR/venv/bin/pip" install --no-deps "$RELEASE_ROOT"/dist/*.whl
cd "$PACKAGE_TEST_DIR"
"$PACKAGE_TEST_DIR/venv/bin/python" -c 'import repolens_worker; print(repolens_worker.__version__)'
cd "$RELEASE_ROOT"
```

## Manual upload with short-lived terminal variables

Create separate accounts/tokens for TestPyPI and PyPI. Upload to TestPyPI first:

```sh
export TWINE_USERNAME=__token__
read -rsp 'TestPyPI token: ' TWINE_PASSWORD && printf '\n'
export TWINE_PASSWORD
python -m twine upload --repository testpypi dist/*
unset TWINE_PASSWORD
```

Download only this distribution from TestPyPI, then let normal PyPI resolve its dependencies:

```sh
VERSION="$(python -c 'from repolens_worker import __version__; print(__version__)')"
TEST_DOWNLOAD_DIR="$(mktemp -d)"
python -m pip download \
  --index-url https://test.pypi.org/simple/ \
  --no-deps \
  --dest "$TEST_DOWNLOAD_DIR" \
  "repolens-worker==$VERSION"
python -m pip install --force-reinstall "$TEST_DOWNLOAD_DIR"/*.whl
python -c 'import repolens_worker; print(repolens_worker.__version__)'
```

If the TestPyPI artifact is correct, upload the already-built `dist/*` files to PyPI:

```sh
read -rsp 'PyPI token: ' TWINE_PASSWORD && printf '\n'
export TWINE_PASSWORD
python -m twine upload dist/*
unset TWINE_PASSWORD TWINE_USERNAME
```

## Trusted Publishing through GitHub Actions

Trusted Publishing is preferred because GitHub receives a short-lived, project-scoped credential
instead of storing a long-lived PyPI API token. Before the first run, create pending publishers in
both indexes with these exact values:

| Setting | PyPI | TestPyPI |
|---|---|---|
| PyPI project name | `repolens-worker` | `repolens-worker` |
| GitHub owner | `Jonatanjrss` | `Jonatanjrss` |
| GitHub repository | `repolens-worker` | `repolens-worker` |
| Workflow filename | `publish.yml` | `publish.yml` |
| Environment | `pypi` | `testpypi` |

Create matching GitHub environments. Require manual approval for the `pypi` environment. Do not
create `PYPI_API_TOKEN` or `TEST_PYPI_API_TOKEN` repository secrets for this workflow.

After `publish.yml` is present on the default branch, test the pipeline manually:

```sh
gh workflow run publish.yml --ref main
gh run watch
```

That event only publishes to TestPyPI. A second run with the same version will be rejected, so
increment `repolens_worker.__version__` whenever the artifact changes. To publish a production
release, update
`repolens_worker.__version__`, merge the change, and create the matching release:

```sh
VERSION="$(python -c 'from repolens_worker import __version__; print(__version__)')"
git tag -a "v$VERSION" -m "Release $VERSION"
git push origin "v$VERSION"
gh release create "v$VERSION" --verify-tag --generate-notes
```

The workflow rejects a GitHub Release whose tag does not match the package version, validates the
README and metadata with Twine, and publishes the same build artifact produced by the build job.
