# Releasing agent-memory on GitHub

Releases are manual. A push to `main` or a tag alone does not publish a
release. Each release pairs an annotated Git tag with a tested wheel and
Python source distribution built from that commit.

## Prepare and test

1. Set the version in `pyproject.toml` and run `uv lock`. Commit the changes
   on `main` and start from a clean working tree.
2. Check the version, run the tests and build in a fresh output directory.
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

Choose the tag for this version and set the shell variable `tag` to its
exact name. Write release notes in `$out/notes.md`. Include the install
command pinned to that tag and any migration steps. Verify that the version
and commit are still correct before pushing. Never move a published tag.
Give fixes a new version.

```sh
test -s "$out/notes.md"
git check-ref-format "refs/tags/${tag:?Set the release tag first}"
test "$(git rev-parse HEAD)" = "$revision"
test -z "$(git status --porcelain)"
git tag -a "$tag" "$revision" -m "agent-memory $tag"
git push --atomic origin main "refs/tags/$tag"
gh release create "$tag" "$wheel" "$source" --verify-tag \
  --title "agent-memory $tag" --notes-file "$out/notes.md"
gh release view "$tag" --json url,tagName,isDraft,assets
```

Check the published release and run the install command from the release
notes in a fresh tool environment. Confirm the tag resolves to the tested
commit and `agent-memory doctor` succeeds after initialisation.
