"""Markdown primitives shared by the rule pillars and the clone-free ingest.

These live outside `airx.rules` on purpose. `airx.ingest` has to resolve
*exactly* the references the rules go on to read: if the online scan fetched a
different set of files than the rules load, the same commit would score
differently in the web app than on the CLI (determinism contract D3). One
definition makes that drift impossible instead of merely unlikely.

Everything here is a pure function of its input text — no filesystem access, no
ordering dependence — so callers decide which resolved targets actually exist.
"""
from __future__ import annotations

import posixpath
import re
from pathlib import PurePosixPath

#: A fenced code block, capturing its body. The fence markers may carry
#: leading whitespace (a fence nested under a list item, e.g. "   ```bash",
#: is still a fence) — matching only column-0 fences left indented examples
#: unstripped, so their contents were scanned as if they were live prose.
CODE_BLOCK_RE = re.compile(r"^[ \t]*(?:```|~~~)[^\n]*\n(.*?)^[ \t]*(?:```|~~~)[ \t]*$", re.MULTILINE | re.DOTALL)

#: One fence line: its marker run and its info string. An info string on a
#: backtick fence cannot itself contain a backtick (CommonMark), which keeps an
#: inline "```x```" from opening a block.
_FENCE_RE = re.compile(r"^[ \t]*(`{3,}|~{3,})[ \t]*([^`\n]*?)[ \t]*$")

#: An HTML comment. It renders to nothing, so a path in one is a note to
#: maintainers ("Generated from ... Source: x.md in the y repo"), not a link.
HTML_COMMENT_RE = re.compile(r"<!--.*?-->", re.DOTALL)

#: A bare number such as "3.3" or "v1.2.0": a step or a version, never a file.
_NUMBER_RE = re.compile(r"v?\d+(?:\.\d+)*", re.IGNORECASE)

#: A *relative* Markdown link target. Absolute (`/x`) and pure `#anchor` links
#: never match, and neither does anything carrying a URI scheme.
#:
#: The scheme guard is general (`[a-zA-Z][a-zA-Z0-9+.-]*:`) rather than a list
#: of known schemes. Enumerating `https?://|mailto:` let `file:///Users/x/R.md`
#: through as a *relative* target, and then `DIRECTIVE_RE` matched the `file:`
#: inside it a second time — one link in one repository produced three separate
#: findings, two of them about paths that were never written.
MD_LINK_RE = re.compile(
    r"!?\[[^\]]*\]\((?![a-zA-Z][a-zA-Z0-9+.\-]*:|/)([^)\s#]+)(?:#[^)]*)?\)"
)

#: Any Markdown link, whatever its target. Used to blank link syntax out of the
#: text before directive scanning, so a link's URL can never be read as prose.
ANY_LINK_RE = re.compile(r"!?\[[^\]]*\]\([^)]*\)")

#: An ATX heading line ("#" through "######"). A heading is a title/label —
#: "### Primary Working File: notes.md" names a file the section is *about*,
#: not a directive to load it — so headings are blanked out before directive
#: scanning the same way link syntax is, without touching the identical
#: phrase were it written as ordinary paragraph prose.
HEADING_LINE_RE = re.compile(r"^[ \t]*#{1,6}[ \t]+.*$", re.MULTILINE)

#: A `source:` / `file:` / `include:` directive pointing at a companion file.
#: The path must follow on the same line: a sentence ending in "file:" says
#: nothing about whatever the next paragraph happens to start with.
DIRECTIVE_RE = re.compile(
    r"(?:source|file|include):[ \t]*([A-Za-z0-9_.\-/]+\.[a-zA-Z0-9]+)", re.IGNORECASE,
)

#: An inline code span. Backtick-quoted text is how authors *mention* a path
#: without linking it, which is why Claude Code's own import parser skips code
#: spans ("To mention a path in your CLAUDE.md without importing it, wrap it in
#: backticks" — code.claude.com/docs/en/memory#import-additional-files).
CODE_SPAN_RE = re.compile(r"(`+)(?:(?!\1).)*?\1", re.DOTALL)

#: Prose that gates *when* a companion file should be read, e.g.
#: "Read docs/testing.md when writing new tests."
LOAD_TRIGGER_RE = re.compile(r"(?:when|if|read .* (?:for|when|if)|run .* when)", re.IGNORECASE)


def _fence_end(lines: list[str], start: int, *, nested: bool) -> int | None:
    """Index of the line closing the fence opened at `start`, or None.

    With `nested`, a fence carrying an info string inside the block opens an
    inner block that needs its own closing fence.
    """
    marker = _FENCE_RE.match(lines[start]).group(1)
    depth = 1
    for i in range(start + 1, len(lines)):
        match = _FENCE_RE.match(lines[i])
        if match is None or match.group(1)[0] != marker[0] or len(match.group(1)) < len(marker):
            continue
        if match.group(2):
            depth += nested
            continue
        depth -= 1
        if depth == 0:
            return i
    return None


def strip_code_blocks(body: str) -> str:
    """`body` with every fenced code block removed.

    Fenced blocks commonly hold illustrative example syntax — a template for a
    *generated* file, a sample CLI invocation, a Markdown snippet being taught —
    rather than live directives the agent should follow. Scanning them for
    references produces links to files that were never meant to exist, and (via
    ingest) network fetches for them.

    A Markdown example that itself contains a "```bash" block is read as nested,
    the way its author meant it. CommonMark would end the outer block at the
    inner closing fence and turn the rest of the example into live prose. When
    the fences do not balance that way, the CommonMark reading is used.
    """
    lines = body.split("\n")
    out: list[str] = []
    i = 0
    while i < len(lines):
        end = None
        if _FENCE_RE.match(lines[i]):
            end = _fence_end(lines, i, nested=True)
            if end is None:
                end = _fence_end(lines, i, nested=False)
        if end is None:
            out.append(lines[i])
            i += 1
        else:
            out.append("")
            i = end + 1
    return "\n".join(out)


def strip_code(body: str) -> str:
    """`body` with fenced blocks *and* inline code spans removed.

    Both are how authors quote syntax rather than invoke it. Claude Code's
    import parser draws the same line, and a path in backticks is the
    documented way to name a file without loading it.
    """
    return CODE_SPAN_RE.sub(" ", strip_code_blocks(body))


def is_file_like(ref: str) -> bool:
    """Whether `ref` names a file rather than a placeholder.

    `[the guide](URL)`, `[see](TBD)` and `[docs](path/to/file)` are templates
    and prose, not companion files: resolving them produces findings about
    paths no author ever intended to exist. A real reference carries an
    extension on its last segment, or is a directory.
    """
    if ref.endswith("/"):
        return True
    name = ref.rsplit("/", 1)[-1]
    if "." not in name or _NUMBER_RE.fullmatch(name):
        return False
    # ".ext" is the placeholder extension itself ("path/to/filename.ext",
    # shown literally in a template table of file links) — no real file ever
    # carries it, so a dot alone is not enough to call this file-like.
    return name.rsplit(".", 1)[-1].lower() != "ext"


def extract_references(body: str) -> list[str]:
    """Companion-file references in `body`: relative Markdown links plus
    `source:`/`file:`/`include:` directives, de-duplicated, first-seen order.

    Fenced code blocks, inline code spans and HTML comments are stripped first, link syntax
    and heading lines are blanked out before directives are scanned, and
    targets that do not name a file are dropped (see `strip_code`,
    `ANY_LINK_RE`, `HEADING_LINE_RE`, `is_file_like`).
    """
    body = HTML_COMMENT_RE.sub(" ", strip_code(body))
    refs: list[str] = []
    refs.extend(MD_LINK_RE.findall(body))
    # Directives are paragraph prose. Scanning link syntax for them reads a
    # link's URL as if the author had written it as a directive, and scanning
    # heading text reads a section title's own filename mention the same way.
    directive_source = HEADING_LINE_RE.sub(" ", ANY_LINK_RE.sub(" ", body))
    refs.extend(DIRECTIVE_RE.findall(directive_source))
    refs = [r for r in refs if is_file_like(r)]
    seen: set[str] = set()
    unique: list[str] = []
    for ref in refs:
        if ref not in seen:
            seen.add(ref)
            unique.append(ref)
    return unique


def referenced_markdown(text: str, from_rel: PurePosixPath) -> tuple[PurePosixPath, ...]:
    """Repo-relative `.md` targets linked from `from_rel`'s text, resolved
    against its directory, de-duplicated, in stable sorted order.

    Absolute, external, non-Markdown and repo-escaping links are dropped, as are
    links inside fenced code blocks. The caller decides which of the remaining
    targets actually exist.
    """
    targets: set[str] = set()
    for ref in MD_LINK_RE.findall(strip_code_blocks(text)):
        if not ref.endswith(".md"):
            continue
        target = posixpath.normpath(posixpath.join(posixpath.dirname(from_rel.as_posix()), ref))
        if target.startswith(".."):
            continue
        targets.add(target)
    return tuple(PurePosixPath(t) for t in sorted(targets))


#: An `@path` import, including targets that start with a dot. An `@` inside a
#: word (`user@example.com`) does not match.
IMPORT_RE = re.compile(r"(?m)(?:^|\s)@([A-Za-z0-9_./-]+)")

#: Entry points whose tools expand `@path` imports into context.
_IMPORTING_FILES = frozenset({"CLAUDE.md", "GEMINI.md"})


def import_tokens(text: str) -> tuple[str, ...]:
    """The `@path` tokens in `text` outside code, as written, minus a trailing
    dot, which is sentence punctuation ("See @AGENTS.md.")."""
    return tuple(t.rstrip(".") for t in IMPORT_RE.findall(strip_code(text)))


def imported_markdown(text: str, from_rel: PurePosixPath) -> tuple[PurePosixPath, ...]:
    """Repo-relative `.md` targets of the `@path` imports in `from_rel`'s text,
    sorted. Empty for files whose tools do not expand imports."""
    if from_rel.name not in _IMPORTING_FILES:
        return ()
    targets: set[str] = set()
    for token in import_tokens(text):
        target = posixpath.normpath(posixpath.join(from_rel.parent.as_posix(), token))
        if token.endswith(".md") and not target.startswith(("..", "/")):
            targets.add(target)
    return tuple(PurePosixPath(t) for t in sorted(targets))
