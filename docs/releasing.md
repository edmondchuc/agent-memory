# Publishing agent-memory

The [release workflow](../.github/workflows/publish.yml) builds the source
archive and wheel, runs the tests and installs the wheel in an isolated
tool environment. Only the publish job can obtain a PyPI identity.

## First release

Add a GitHub pending publisher under [PyPI account publishing](https://pypi.org/manage/account/publishing/).
Use the following values for this repository.

| Field | Value |
| --- | --- |
| PyPI project name | `agent-memory` |
| Owner | `edmondchuc` |
| Repository name | `agent-memory` |
| Workflow name | `publish.yml` |
| Environment name | `pypi` |

The [pending publisher](https://docs.pypi.org/trusted-publishers/creating-a-project-through-oidc/)
creates the project at first publication. It does not reserve the name.
No API token is needed. Restrict the GitHub `pypi` environment to `main`
and enable reviewer approval where available.

## Each release

1. Check the version in `pyproject.toml` and refresh `uv.lock` with `uv lock`
   if the version changed. Check the public description in [PYPI.md](PYPI.md).
2. Run **Publish to PyPI** from GitHub Actions on `main` with publication
   unchecked. Inspect the resulting `distributions` artifact.
3. Run the workflow again at the same revision with publication checked.
   Only the `main` branch can publish. A normal push never triggers a release.
4. In a fresh tool environment, run `uv tool install --python 3.15 agent-memory`,
   check the installed version with `uv tool list`, then follow the
   [quick start](../README.md#quick-start).
