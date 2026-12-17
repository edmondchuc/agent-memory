# Releasing agent-memory on GitHub

Releases are manual. A push to `main` or a tag alone does not publish a
release. Each release pairs an annotated Git tag with a tested wheel and
Python source distribution built from that commit. Use the exact package
version for both the tag and the release title, for example `0.1.0`.

## Prepare and test

1. Record user-facing changes under **Unreleased** in [CHANGELOG.md](../CHANGELOG.md).
   For a release, move those notes under a new `## X.Y.Z - YYYY-MM-DD`
   heading below **Unreleased**. Include the pinned install command and any
   migration steps. Use absolute links so the notes work on GitHub Releases.
2. Set the version in `pyproject.toml`, run `uv lock` and update the pinned
   version in the [quick start](../README.md#install-the-cli). Commit the
   changes on `main` and start from a clean working tree.
3. Check the version, run the tests and build in a fresh output directory.
   Run the commands below from the repository root in the same shell.

```sh
set -e
test "$(git branch --show-current)" = main
test -z "$(git status --porcelain)"
uv sync --locked
version=$(uv version --short)
revision=$(git rev-parse HEAD)
uv run --locked ruff check .
uv run --locked ruff format --check .
uv run --locked ty check
uv run --locked pytest -q
out=$(mktemp -d)
uv build --out-dir "$out"
wheel="$out/agent_memory-$version-py3-none-any.whl"
source="$out/agent_memory-$version.tar.gz"
unzip -Z1 "$wheel"
tar -tf "$source"
```

Inspect both file lists. Check each package with a disposable tool
environment and memory store.

```sh
for package in "$wheel" "$source"; do
  (
    temp=$(mktemp -d)
    export UV_TOOL_DIR="$temp/tools" UV_TOOL_BIN_DIR="$temp/bin"
    export AGENT_MEMORY_HOME="$temp/memory"
    cd "$temp"
    uv tool install --python 3.15 "$package"
    "$UV_TOOL_BIN_DIR/agent-memory" init
    "$UV_TOOL_BIN_DIR/agent-memory" doctor
  )
done
```

## Publish

Extract the version entry and review it before publishing.

```sh
awk -v version="$version" '
  /^## / { if (found) exit; found = ($2 == version); next }
  found { print }
' CHANGELOG.md > "$out/notes.md"
test -s "$out/notes.md"
cat "$out/notes.md"
```

Verify that the version and commit are still correct before pushing.
Never move a published tag. Give fixes a new version.

```sh
test "$(git rev-parse HEAD)" = "$revision"
test -z "$(git status --porcelain)"
git tag -a "$version" "$revision" -m "agent-memory $version"
git push --atomic origin main "refs/tags/$version"
gh release create "$version" "$wheel" "$source" --verify-tag \
  --title "$version" --notes-file "$out/notes.md"
gh release view "$version" --json url,tagName,isDraft,assets
```

Check the published release and run the install command from the release
notes in a fresh tool environment. Confirm the tag resolves to the tested
commit and `agent-memory doctor` succeeds after initialisation.
