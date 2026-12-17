# Development

For everyday use, [install the CLI with uv](../README.md#quick-start). To work on the code, run the following in the source checkout.

```sh
uv sync --locked
uv run pytest
uv run ruff check .
uv run ruff format --check .
uv run ty check
```

The tests run the installed entry point against temporary stores and real Git repositories. Verify each integration in fresh sessions using its guide. The CLI test suite runs independently of any agent harness.

See [SPEC.md](../SPEC.md) for the storage profile, session workflow and acceptance criteria.
The [release guide](releasing.md) covers testing, tagging and publishing the CLI on GitHub.
