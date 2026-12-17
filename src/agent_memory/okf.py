"""Markdown concepts and generated sections of OKF v0.3 indexes."""

import re
from dataclasses import dataclass
from datetime import UTC, datetime
from io import StringIO
from pathlib import Path
from typing import Any

from ruamel.yaml import YAML
from ruamel.yaml.error import YAMLError

from .files import StoreError, check, read, write

START = "<!-- agent-memory:start -->"
END = "<!-- agent-memory:end -->"
ROOT_HEADER = '---\nokf_version: "0.3"\n---\n'
RESERVED = {"index", "log"}


def concept_path(folder: Path, name: str) -> Path:
    if name in RESERVED or not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,119}", name):
        raise StoreError(f"invalid or reserved memory ID: {name!r}")
    path = folder / f"{name}.md"
    check(path)
    return path


def split_document(text: str) -> tuple[dict[str, Any], str]:
    match = re.match(r"\A---\n(.*?)^---(?:\n|\Z)", text, re.MULTILINE | re.DOTALL)
    if not match:
        raise StoreError("missing YAML frontmatter delimiters")
    yaml = YAML()
    yaml.preserve_quotes = True
    try:
        meta = yaml.load(match[1])
    # Tagged scalars can fail inside ruamel constructors before a YAMLError.
    except (
        YAMLError,
        AssertionError,
        ValueError,
        RecursionError,
        LookupError,
        AttributeError,
        TypeError,
        ArithmeticError,
    ) as exc:
        raise StoreError("invalid YAML frontmatter") from exc
    if not isinstance(meta, dict):
        raise StoreError("frontmatter must be a mapping")
    return meta, text[match.end() :]


def parse(text: str) -> tuple[dict[str, Any], str]:
    meta, body = split_document(text)
    for field in ("type", "title", "description"):
        if not isinstance(meta.get(field), str) or not meta[field].strip():
            raise StoreError(f"missing or empty {field}")
    if not body.strip():
        raise StoreError("empty memory body")
    return meta, body


def check_markers(text: str) -> None:
    if re.search(r"^<{7} .*?^={7}$.*?^>{7} ", text, re.MULTILINE | re.DOTALL):
        raise StoreError("unresolved Git markers in memory concept")


def sources(meta: dict) -> list:
    values = meta.get("sources", [])
    return values if isinstance(values, list) else [values]


def revise(
    meta: dict,
    old_body: str,
    fields: dict[str, str],
    body: str | None,
    origins: list[str],
    *,
    linked: bool = False,
) -> str | None:
    """Return replacement content, or None for an idempotent update."""
    body = old_body if body is None else body
    changed = any(meta.get(k) != v for k, v in fields.items()) or body.rstrip(
        "\n"
    ) != old_body.rstrip("\n")
    refs = sources(meta)
    for resource in origins:
        if not resource.strip():
            raise StoreError("empty source")
        if not any(isinstance(r, dict) and r.get("resource") == resource for r in refs):
            refs.append({"resource": resource})
            meta["sources"] = refs
            changed = True
    if not changed:
        return None
    meta.update(fields)
    generated = meta.setdefault("generated", {})
    if not isinstance(generated, dict):
        raise StoreError("invalid generated metadata")
    if linked:
        check_markers(body)
        generated.setdefault("by", "process:agent-memory")
    else:
        generated.update(
            by="process:agent-memory",
            at=datetime.now(UTC).isoformat().replace("+00:00", "Z"),
        )
    return render(meta, body)


def render(meta: dict[str, Any], body: str) -> str:
    stream = StringIO()
    YAML().dump(meta, stream)
    text = f"---\n{stream.getvalue()}---\n{body}"
    if not text.endswith("\n"):
        text += "\n"
    parse(text)
    return text


def plain(text: str) -> str:
    # Metadata cannot insert extra index lines, links or managed boundaries.
    return re.sub(r"[\\\[\]()<>]", "", " ".join(text.split())).strip() or "…"


def concepts(folder: Path) -> dict[str, str]:
    check(folder)
    entries = {}
    for path in folder.iterdir() if folder.exists() else ():
        check(path)
        if path.is_dir():
            raise StoreError(f"unexpected directory in project memory: {path}")
        if path.suffix != ".md" or path.stem in RESERVED:
            continue
        concept_path(folder, path.stem)
        entries[path.stem] = read(path)
    return entries


def listing(
    folder: Path,
    *,
    change: tuple[str, str | None] | None = None,
    hidden: set[str] | None = None,
    kind: str | None = None,
    query: str | None = None,
) -> list[str]:
    entries = concepts(folder)
    for name in hidden or ():
        entries.pop(name, None)
    if change:
        name, content = change
        if content is None:
            entries.pop(name)
        else:
            entries[name] = content
    return lines_for(entries, kind, query)


def lines_for(
    entries: dict[str, str], kind: str | None = None, query: str | None = None
) -> list[str]:
    lines = []
    for name, text in sorted(entries.items()):
        try:
            meta, _ = parse(text)
        except StoreError as exc:
            raise StoreError(f"{name}.md: {exc}") from exc
        if kind and kind != meta["type"]:
            continue
        if (
            query
            and query.casefold()
            not in f"{name} {meta['title']} {meta['description']}".casefold()
        ):
            continue
        lines.append(
            f"- [{plain(meta['title'])}]({name}.md) — {plain(meta['description'])}"
        )
    return lines


def managed(text: str) -> tuple[str, str, str]:
    before, start, rest = text.partition(START)
    block, end, after = rest.partition(END)
    if not (start and end) or text.count(START) != 1 or text.count(END) != 1:
        raise StoreError("missing or malformed managed index markers")
    return before, block.strip(), after


@dataclass(frozen=True)
class IndexUpdate:
    path: Path
    previous: str | None
    text: str

    def save(self) -> None:
        if self.previous != self.text:
            write(self.path, self.text, expected=self.previous)


def index_update(
    folder: Path, heading: str, lines: list[str], *, root: bool = False
) -> IndexUpdate:
    path = folder / "index.md"
    check(path)
    previous = read(path) if path.exists() else None
    return IndexUpdate(path, previous, build_index(previous, heading, lines, root=root))


def build_index(
    text: str | None, heading: str, lines: list[str], *, root: bool = False
) -> str:
    if text is not None:
        if root:
            if split_document(text)[0].get("okf_version") != "0.3":
                raise StoreError(f"expected okf_version 0.3 in {heading}")
        elif text.startswith("---\n"):
            raise StoreError(f"unexpected subdirectory frontmatter in {heading}")
        if START in text or END in text:
            before, _, after = managed(text)
        else:
            before, after = text.rstrip() + "\n\n", "\n"
    else:
        before = (ROOT_HEADER if root else "") + f"# {heading}\n\n"
        after = "\n"
    return before + START + "\n" + "\n".join(lines) + "\n" + END + after
