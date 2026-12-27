"""Foundation pillar: presence and baseline quality of an always-on entry
point (`.github/copilot-instructions.md`, `AGENTS.md`, or `CLAUDE.md`).

Corresponds to plan.md pillar 1. This build covers presence, the
CLAUDE.md-to-AGENTS.md import, a length curve, a lightweight structure
heuristic, section-signal coverage, CLAUDE.md `@path` import resolution,
and entry-point parseability (plan-v2-fable.md §4.1).
"""
from __future__ import annotations

import itertools
import posixpath
import re
from pathlib import PurePosixPath

from airx.discovery import ArtifactIndex
from airx.model import (
    Applicability,
    ArtifactKind,
    Diagnostic,
    ParsedDocument,
    Pillar,
    Platform,
    RuleSource,
    Severity,
)
from airx.rules.registry import RuleScope, rule
from airx import markdown as md
from airx import config

_HEADING_RE = re.compile(r"^#{1,3}\s", re.MULTILINE)

# --- foundation.sections.coverage (plan-v2-fable.md §4.1) --------------------

_SECTION_HEADING_RE = re.compile(r"^#{1,6}\s.*", re.MULTILINE)
_SECTION_INTRO_CHARS = 200
#: (signal name, keyword set) in report order. A signal counts when any
#: heading line or the first `_SECTION_INTRO_CHARS` chars of the body
#: contain any keyword (case-insensitive).
#:
#: The keywords are literals except where a heading names the project between
#: two of them. "What <project> is" is an overview section by any reading, but
#: the literal "what is" never appears in it, so a CLAUDE.md with a plain
#: overview and a plain repository map was reported as covering neither —
#: which is the kind of miss that teaches a reader to discount the whole
#: finding. Those two shapes are matched as patterns instead.
_SECTION_SIGNALS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("overview", ("overview", "about", "purpose", "what is")),
    ("techstack", ("tech stack", "stack", "technologies", "built with", "framework", "language")),
    ("guidelines", ("guideline", "convention", "style", "standard", "rule")),
    ("structure", ("structure", "layout", "organization", "director", "folder")),
    ("resources", ("script", "command", "tooling", "resource", "mcp")),
)

#: Extra per-signal patterns, for the section names a substring cannot reach.
_SECTION_SIGNAL_RES: tuple[tuple[str, tuple[re.Pattern[str], ...]], ...] = (
    # "What this project is", "What <name> is" — the project's own name often
    # sits between the two words that make the phrase an overview heading, so
    # the literal "what is" never appears in the one heading shape it was
    # meant to catch.
    ("overview", (re.compile(r"\bwhat\b[^\n]{0,40}?\bis\b"),)),
    # "Repository map", "Codebase map" — the standard heading for the section
    # that tells an agent where things live.
    ("structure", (re.compile(r"\bmaps?\b"),)),
)


def _covered_signals(doc: ParsedDocument) -> frozenset[str]:
    """The subset of `_SECTION_SIGNALS` names this document satisfies, per the
    same heading+intro-text keyword match used by `check_sections_coverage`
    (shared so `foundation.entrypoints.consistent` scores topic coverage
    identically instead of re-deriving it)."""
    headings = "\n".join(_SECTION_HEADING_RE.findall(doc.body))
    haystack = (headings + "\n" + doc.body[:_SECTION_INTRO_CHARS]).lower()
    covered = {
        name for name, keywords in _SECTION_SIGNALS
        if any(kw in haystack for kw in keywords)
    }
    covered.update(
        name for name, patterns in _SECTION_SIGNAL_RES
        if any(p.search(haystack) for p in patterns)
    )
    return frozenset(covered)

# --- foundation.imports.resolve ----------------------------------------------

#: `@path` import tokens in CLAUDE.md: an `@` at line start or after whitespace,
#: followed by a path whose first character is alphanumeric/underscore. Tokens
#: like `@AGENTS.md` count; `user@example.com` does not (no preceding space).
_IMPORT_RE = re.compile(r"(?m)(?:^|\s)@([A-Za-z0-9_][A-Za-z0-9_./-]*)")

_ENTRYPOINT_KINDS = frozenset({
    ArtifactKind.ENTRYPOINT_COPILOT,
    ArtifactKind.ENTRYPOINT_CLAUDE,
    ArtifactKind.ENTRYPOINT_GEMINI,
})


def _entrypoints(index: ArtifactIndex) -> list[ParsedDocument]:
    return list(index.entrypoint_docs())


#: Like `_IMPORT_RE`, but also matching targets that start with a dot, such as
#: `@.github/copilot-instructions.md` and `@../AGENTS.md`.
_BRIDGE_IMPORT_RE = re.compile(r"(?m)(?:^|\s)@([A-Za-z0-9_./-]+)")


_ROOT_AGENTS_MD = PurePosixPath("AGENTS.md")


def _import_targets(doc: ParsedDocument, path: PurePosixPath) -> set[str]:
    """Repo-relative targets of the `@path` imports in the file at `path`. A
    trailing dot is sentence punctuation ("See @AGENTS.md."), not the path's."""
    return {
        posixpath.normpath(posixpath.join(path.parent.as_posix(), token.rstrip(".")))
        for token in _BRIDGE_IMPORT_RE.findall(md.strip_code(doc.body))
    }


def _content_entrypoints(index: ArtifactIndex) -> list[tuple[ParsedDocument, PurePosixPath]]:
    """Entry points to grade for shape and coverage. A pure bridge to another
    entry point (a CLAUDE.md holding only `@AGENTS.md`) is left out: its content
    is the imported file, which is graded in its own right."""
    paths = index.entrypoint_paths()
    graded = {p.as_posix() for p in paths}
    out = []
    for doc, path in zip(_entrypoints(index), paths):
        body = md.strip_code(doc.body)
        targets = _import_targets(doc, path)
        rest = re.sub(r"\s+", "", _BRIDGE_IMPORT_RE.sub("", body))
        if targets and targets <= graded - {path.as_posix()} and len(rest) < 40:
            continue
        out.append((doc, path))
    return out


@rule(
    id="foundation.entrypoint.present", pillar=Pillar.FOUNDATION, scope=RuleScope.REPO,
    applicability=Applicability.PRESENCE, weight=10, severity=Severity.ERROR,
    source=RuleSource.ADVISORY,
    doc_url="https://code.visualstudio.com/docs/copilot/customization/custom-instructions",
    summary="At least one always-on entry point exists (copilot-instructions.md, AGENTS.md, CLAUDE.md, or GEMINI.md).",
    why="Without an always-on entry point, AI assistants start every task with zero repository context.",
    fix="Create a .github/copilot-instructions.md, AGENTS.md, or CLAUDE.md describing the project.",
    fix_by_platform=(
        (Platform.COPILOT, "Create a .github/copilot-instructions.md or AGENTS.md describing the project."),
        (Platform.CLAUDE, "Create a CLAUDE.md or a root AGENTS.md describing the project."),
    ),
    effort="additive",
    objective_basis="None of the four documented entry-point paths exists in the scanned tree. "
                    "The absence of a file is an observation, not a judgement.",
)
def check_entrypoint_present(index: ArtifactIndex):
    has_any = bool(
        index.copilot_instructions or index.agents_md_paths or index.claude_md or index.gemini_md
    )
    if has_any:
        return 1.0, []
    return 0.0, [Diagnostic(
        rule_id="foundation.entrypoint.present", severity=Severity.ERROR,
        message="No always-on AI entry point found (.github/copilot-instructions.md, AGENTS.md, "
                "CLAUDE.md, or GEMINI.md).",
    )]


@rule(
    id="foundation.copilot.entrypoint", pillar=Pillar.FOUNDATION, scope=RuleScope.REPO,
    applicability=Applicability.PRESENCE, weight=4, severity=Severity.WARNING,
    source=RuleSource.SPEC,
    doc_url="https://docs.github.com/en/copilot/how-tos/copilot-on-github/customize-copilot/add-custom-instructions/add-repository-instructions",
    summary="GitHub Copilot has an entry point (.github/copilot-instructions.md, AGENTS.md, or GEMINI.md).",
    platforms=(Platform.COPILOT,),
    why="GitHub Copilot cloud agent auto-loads .github/copilot-instructions.md, AGENTS.md, CLAUDE.md, or GEMINI.md.",
    fix="Add a .github/copilot-instructions.md (or a root AGENTS.md) with project instructions.",
    effort="additive",
    implies=("foundation.entrypoint.present",),
)
def check_copilot_entrypoint(index: ArtifactIndex):
    if index.copilot_instructions or index.agents_md_paths or index.gemini_md:
        return 1.0, []
    return 0.0, [Diagnostic(rule_id="foundation.copilot.entrypoint", severity=Severity.WARNING,
                             message="No Copilot-visible entry point (.github/copilot-instructions.md, "
                                     "AGENTS.md, or GEMINI.md).")]


@rule(
    id="foundation.claude.entrypoint", pillar=Pillar.FOUNDATION, scope=RuleScope.REPO,
    applicability=Applicability.PRESENCE, weight=4, severity=Severity.WARNING,
    source=RuleSource.SPEC, doc_url="https://code.claude.com/docs/en/memory",
    summary="Claude Code has an entry point (CLAUDE.md, .claude/CLAUDE.md, or a root AGENTS.md).",
    platforms=(Platform.CLAUDE,),
    why="Claude Code auto-loads CLAUDE.md, or AGENTS.md when there is no CLAUDE.md (v2.1.277 or later); "
        "without either it starts with no project memory.",
    fix="Add a CLAUDE.md or a root AGENTS.md with project instructions.",
    effort="additive",
    implies=("foundation.entrypoint.present",),
)
def check_claude_entrypoint(index: ArtifactIndex):
    """A root AGENTS.md counts: Claude Code reads it when there is no CLAUDE.md,
    and when there is one, that is the entry point.

    CLAUDE.local.md also turns that fallback off, but it is a personal file that
    should not be in the repository; `safety.local-files.not-committed` reports
    it, and counting it here would make a local scan differ from a remote one.
    """
    if index.claude_md or _ROOT_AGENTS_MD in index.agents_md_paths:
        return 1.0, []
    # The suggested fix must match what actually exists in the repo.
    if index.copilot_instructions is not None:
        message = (
            "No CLAUDE.md or root AGENTS.md found. Claude Code does not read "
            ".github/copilot-instructions.md — bridge it with a CLAUDE.md containing "
            "'@.github/copilot-instructions.md'."
        )
    else:
        message = ("No CLAUDE.md or root AGENTS.md found; Claude Code starts every session "
                   "with no project memory.")
    return 0.0, [Diagnostic(
        rule_id="foundation.claude.entrypoint", severity=Severity.WARNING,
        message=message,
    )]


@rule(
    id="foundation.agentsmd.bridged", pillar=Pillar.FOUNDATION, scope=RuleScope.REPO,
    applicability=Applicability.QUALITY, weight=5, severity=Severity.WARNING,
    source=RuleSource.SPEC, doc_url="https://code.claude.com/docs/en/memory#agents-md",
    summary="If a root AGENTS.md and a CLAUDE.md both exist, CLAUDE.md must import AGENTS.md.",
    platforms=(Platform.CLAUDE,),
    why="Claude Code reads AGENTS.md on its own only when there is no CLAUDE.md. With both present and "
        "no import, it reads CLAUDE.md alone and never sees AGENTS.md.",
    fix="Import AGENTS.md from the existing CLAUDE.md ('@AGENTS.md').",
    effort="mechanical",
)
def check_agentsmd_bridged(index: ArtifactIndex):
    """Only the root AGENTS.md is judged; a nested one is a scoped file that a
    root CLAUDE.md is not expected to import."""
    if _ROOT_AGENTS_MD not in index.agents_md_paths:
        return None
    claude_docs = [
        (a.rel_path, a.doc) for a in index.artifacts
        if a.kind == ArtifactKind.ENTRYPOINT_CLAUDE and a.doc is not None
    ]
    if not claude_docs:
        return None  # N/A: AGENTS.md is read directly, or CLAUDE.md's content is unknown
    for path, doc in claude_docs:
        if _ROOT_AGENTS_MD.as_posix() in _import_targets(doc, path):
            return 1.0, []
        if index.agents_md is not None and doc.body.strip() == index.agents_md.body.strip():
            return 1.0, []  # a verbatim copy hides nothing from Claude Code
    path = claude_docs[0][0]
    token = posixpath.relpath(_ROOT_AGENTS_MD.as_posix(), path.parent.as_posix())
    return 0.0, [(path, Diagnostic(
        rule_id="foundation.agentsmd.bridged", severity=Severity.WARNING,
        message=f"{path} does not import AGENTS.md. When both exist Claude Code reads only CLAUDE.md, so "
                f"AGENTS.md is not loaded; add '@{token}' to {path}.",
    ))]


@rule(
    id="foundation.entrypoint.length", pillar=Pillar.FOUNDATION, scope=RuleScope.REPO,
    applicability=Applicability.QUALITY, weight=4, severity=Severity.WARNING,
    source=RuleSource.ADVISORY, doc_url="https://code.claude.com/docs/en/memory#write-effective-instructions",
    summary="Entry point length is in the effective range; long files reduce instruction adherence.",
    why="Very long entry points dilute instruction adherence, and near-empty ones carry no signal.",
    fix="Keep the entry point near 30-150 lines and move detail into path-scoped instructions or skills.",
    effort="authoring",
)
def check_entrypoint_length(index: ArtifactIndex):
    docs = _content_entrypoints(index)
    if not docs:
        return None
    sats: list[float] = []
    diags: list[tuple] = []
    lo_ideal, hi_ideal = config.ENTRYPOINT_IDEAL_LINES
    for doc, path in docs:
        n = doc.line_count
        if lo_ideal <= n <= hi_ideal:
            sats.append(1.0)
        elif n > config.ENTRYPOINT_MAX_LINES_HARD:
            sats.append(0.0)
            diags.append((path, Diagnostic(
                rule_id="foundation.entrypoint.length", severity=Severity.WARNING,
                message=f"{doc.path.name} is {n} lines, well past the recommended ~200-line ceiling; "
                        f"move content to path-scoped instructions or skills.",
            )))
        elif n < 5:
            sats.append(0.2)
        else:
            sats.append(0.6)
    return (sum(sats) / len(sats)), diags


@rule(
    id="foundation.entrypoint.structured", pillar=Pillar.FOUNDATION, scope=RuleScope.REPO,
    applicability=Applicability.QUALITY, weight=3, severity=Severity.WARNING,
    source=RuleSource.ADVISORY,
    doc_url="https://github.blog/ai-and-ml/github-copilot/5-tips-for-writing-better-custom-instructions-for-copilot/",
    summary="Entry point uses Markdown headings to organize distinct sections "
            "(overview, tech stack, guidelines, structure, resources).",
    why="Headings let both humans and models locate the relevant instructions quickly.",
    fix="Organize the entry point under Markdown headings such as overview, tech stack, guidelines, "
        "structure, and resources.",
    effort="authoring",
)
def check_entrypoint_structured(index: ArtifactIndex):
    docs = _content_entrypoints(index)
    if not docs:
        return None
    sats: list[float] = []
    diags: list[tuple] = []
    for doc, path in docs:
        heading_count = len(_HEADING_RE.findall(doc.raw_text))
        if heading_count >= 2:
            sats.append(1.0)
        else:
            sats.append(0.0)
            diags.append((path, Diagnostic(
                rule_id="foundation.entrypoint.structured", severity=Severity.WARNING,
                message=f"{doc.path.name} has {heading_count} heading(s); use Markdown headings to cover "
                        f"project overview, tech stack, guidelines, structure, and resources.",
            )))
    return (sum(sats) / len(sats)), diags


@rule(
    id="foundation.sections.coverage", pillar=Pillar.FOUNDATION, scope=RuleScope.REPO,
    applicability=Applicability.QUALITY, weight=6, severity=Severity.INFO,
    source=RuleSource.ADVISORY,
    doc_url="https://github.blog/ai-and-ml/github-copilot/5-tips-for-writing-better-custom-instructions-for-copilot/",
    summary="Entry point covers the five core section signals: overview, tech stack, "
            "guidelines, structure, resources.",
    why="Entry points that cover the five core topics give assistants a complete mental model "
        "of the project up front.",
    fix="Add the missing sections (overview, tech stack, guidelines, structure, resources) "
        "to the entry point.",
    effort="authoring",
)
def check_sections_coverage(index: ArtifactIndex):
    docs = _content_entrypoints(index)
    if not docs:
        return None
    total = len(_SECTION_SIGNALS)
    sats: list[float] = []
    diags: list[tuple] = []
    for doc, path in docs:
        covered = _covered_signals(doc)
        missing = [name for name, _ in _SECTION_SIGNALS if name not in covered]
        k = len(covered)
        sats.append(k / total)
        if missing:
            diags.append((path, Diagnostic(
                rule_id="foundation.sections.coverage", severity=Severity.INFO,
                message=f"{doc.path.name} covers {k}/{total} core sections; "
                        f"missing: {', '.join(missing)}.",
            )))
    return (sum(sats) / len(sats)), diags


@rule(
    id="foundation.imports.resolve", pillar=Pillar.FOUNDATION, scope=RuleScope.REPO,
    applicability=Applicability.QUALITY, weight=3, severity=Severity.ERROR,
    source=RuleSource.SPEC, platforms=(Platform.CLAUDE,),
    doc_url="https://code.claude.com/docs/en/memory#claude-md-imports",
    summary="Every @path import in CLAUDE.md resolves to an existing file inside the repository.",
    why="A broken @import silently drops the referenced instructions from Claude Code's context.",
    fix="Correct or remove each @path import in CLAUDE.md so it points at an existing file "
        "inside the repository.",
    effort="mechanical",
    spec_quote="CLAUDE.md files can import additional files using `@path/to/import` syntax. Imported files are expanded and loaded into context at launch alongside the CLAUDE.md that references them.",
)
def check_imports_resolve(index: ArtifactIndex):
    """Broken `@path` imports in CLAUDE.md, matched the way Claude Code matches
    them.

    Two things keep this from firing on text that is not an import at all:

    * Code is stripped first. "Import parsing skips Markdown code spans and
      fenced code blocks. To mention a path in your CLAUDE.md without importing
      it, wrap it in backticks" (code.claude.com/docs/en/memory). Without this,
      a `@pytest.mark.parametrize` inside a fenced example was an ERROR.
    * A token has to look like a path. `@alice` in prose and `@README` as an
      import are the same five characters plus an at-sign; a credit for the
      handle costs nothing, while an error on it is an accusation we cannot
      support. Only tokens carrying a `/` or a `.` are judged.
    """
    if index.claude_md is None:
        return None
    tokens = sorted({
        t for t in _IMPORT_RE.findall(md.strip_code(index.claude_md.raw_text))
        if "/" in t or "." in t
    })
    if not tokens:
        return None
    # Membership in the scanned snapshot, not a live filesystem probe: the
    # report must not depend on unscanned dirs or symlink targets (D3/D4).
    tree_files = {str(f) for f in index.tree.files} if index.tree is not None else set()
    ok = 0
    diags: list[tuple] = []
    for token in tokens:
        normalized = posixpath.normpath(token)
        if normalized.startswith(".."):
            reason = "escapes the repository root"
        elif normalized not in tree_files:
            reason = "does not exist in the scanned tree"
        else:
            ok += 1
            continue
        diags.append((index.claude_md_path, Diagnostic(
            rule_id="foundation.imports.resolve", severity=Severity.ERROR,
            message=f"CLAUDE.md imports '@{token}' but the target {reason}.",
        )))
    return (ok / len(tokens)), diags


@rule(
    id="foundation.entrypoint.parses", pillar=Pillar.FOUNDATION, scope=RuleScope.REPO,
    applicability=Applicability.QUALITY, weight=2, severity=Severity.ERROR,
    source=RuleSource.ADVISORY,  # allowlisted: bytes that do not decode or parse
    doc_url="https://code.visualstudio.com/docs/copilot/customization/custom-instructions",
    summary="Entry-point files decode as UTF-8 and any YAML frontmatter parses.",
    why="An entry point that fails to decode or parse is silently dropped or garbled "
        "when the assistant loads it.",
    fix="Re-save the entry point as UTF-8 and repair its YAML frontmatter fences.",
    effort="mechanical",
    objective_basis="The bytes did not decode as UTF-8 or the YAML frontmatter did not parse; a "
                    "file that cannot be read cannot be followed, whatever any specification "
                    "says about it.",
)
def check_entrypoint_parses(index: ArtifactIndex):
    entrypoints = [
        a for a in index.artifacts
        if a.kind in _ENTRYPOINT_KINDS or a.rel_path == PurePosixPath("AGENTS.md")
    ]
    if not entrypoints:
        return None
    diags: list[tuple] = []
    for artifact in entrypoints:
        if artifact.parse_error is not None:
            diags.append((artifact.rel_path, Diagnostic(
                rule_id="foundation.entrypoint.parses", severity=Severity.ERROR,
                message=f"{artifact.rel_path} failed to parse: {artifact.parse_error}",
            )))
    if diags:
        return 0.0, diags
    return 1.0, []


# =============================================================================
# foundation.entrypoint.conditional-references (v0.3.0)
# =============================================================================

@rule(
    id="foundation.entrypoint.conditional-references", pillar=Pillar.FOUNDATION, scope=RuleScope.REPO,
    applicability=Applicability.QUALITY, weight=3, severity=Severity.INFO,
    source=RuleSource.ADVISORY,
    doc_url="https://www.humanlayer.dev/blog/writing-a-good-claude-md",
    summary="References to companion instruction docs use a load condition (when/if) "
            "rather than unconditionally inlining all detail.",
    why="Progressive disclosure applies to the entry point too: a reference with no load "
        "condition gets read eagerly every session or never, instead of only when relevant.",
    fix="Introduce each companion-doc reference with a condition, e.g. "
        "'Read docs/testing.md when writing new tests.'.",
    effort="authoring",
)
def check_entrypoint_conditional_references(index: ArtifactIndex):
    docs = _entrypoints(index)
    if not docs:
        return None
    paths = index.entrypoint_paths()
    total_refs = 0
    # Scored per entry point and averaged, like every other multi-document rule
    # here: a repo-wide "any entry point got it right" flag would let one
    # well-written CLAUDE.md hide the same problem in GEMINI.md and
    # copilot-instructions.md, and would discard their diagnostics.
    sats: list[float] = []
    diags: list[tuple] = []
    for doc, path in zip(docs, paths):
        refs = md.extract_references(doc.body)
        if not refs:
            continue
        total_refs += len(refs)
        lines = doc.body.splitlines()
        conditional = False
        for i, line in enumerate(lines):
            if not any(ref in line for ref in refs):
                continue
            window = lines[max(0, i - 1): i + 2]
            if any(md.LOAD_TRIGGER_RE.search(neighbor) for neighbor in window):
                conditional = True
                break
        sats.append(1.0 if conditional else 0.0)
        if not conditional:
            diags.append((path, Diagnostic(
                rule_id="foundation.entrypoint.conditional-references", severity=Severity.INFO,
                message=f"{doc.path.name} references {len(refs)} companion doc(s) but none is "
                        f"introduced with a load condition; tell the agent when to read each "
                        f"one (e.g. 'Read X when ...').",
            )))
    if total_refs < config.MIN_REFERENCES_FOR_CONDITIONAL_CHECK or not sats:
        return None  # N/A: nothing to gate
    return sum(sats) / len(sats), diags


# =============================================================================
# foundation.entrypoints.consistent (v0.3.1)
# =============================================================================

def _is_pure_bridge(doc: ParsedDocument) -> bool:
    """True when `doc.body`, with every `@path` import token stripped, has
    fewer than 40 non-whitespace characters left — i.e. it is a mirror
    (e.g. a CLAUDE.md that is just `@AGENTS.md`) rather than independent
    content that could meaningfully diverge from what it mirrors."""
    stripped = _IMPORT_RE.sub("", doc.body)
    non_whitespace = re.sub(r"\s+", "", stripped)
    return len(non_whitespace) < 40


def _consistency_candidates(index: ArtifactIndex) -> list[tuple[ParsedDocument, PurePosixPath]]:
    """Entry-point docs eligible for the divergence comparison: the always-on
    entry points (nested AGENTS.md files are legitimately scoped differently
    and are not among them), minus pure bridges and near-empty stubs (both
    already penalized by other rules and carry no independent signal)."""
    return [
        (doc, path) for doc, path in zip(_entrypoints(index), index.entrypoint_paths())
        if doc.line_count >= 5 and not _is_pure_bridge(doc)
    ]


@rule(
    id="foundation.entrypoints.consistent", pillar=Pillar.FOUNDATION, scope=RuleScope.REPO,
    applicability=Applicability.QUALITY, weight=3, severity=Severity.INFO,
    source=RuleSource.ADVISORY,
    doc_url="https://github.blog/ai-and-ml/github-copilot/5-tips-for-writing-better-custom-instructions-for-copilot/",
    summary="Multiple entry points (copilot-instructions.md, AGENTS.md, CLAUDE.md, GEMINI.md) "
            "cover the same core topics, rather than one being stale.",
    why="Repos with several instruction files risk one being updated while the others silently "
        "go stale, so different agents (Copilot vs Claude vs Gemini) end up with contradictory "
        "or incomplete context.",
    fix="Review the diverged files and either consolidate into a single AGENTS.md bridged to the "
        "others, or update the stale file to cover the missing topics.",
    effort="authoring",
)
def check_entrypoints_consistent(index: ArtifactIndex):
    candidates = _consistency_candidates(index)
    if len(candidates) < 2:
        return None  # N/A: single source of truth, or everything else is a bridge/stub
    signals = [_covered_signals(doc) for doc, _ in candidates]
    pairs = list(itertools.combinations(range(len(candidates)), 2))
    consistent = 0
    diags: list[tuple] = []
    for i, j in pairs:
        doc_i, path_i = candidates[i]
        doc_j, path_j = candidates[j]
        diff = signals[i] ^ signals[j]
        if len(diff) < 2:
            consistent += 1
            continue
        only_i = ", ".join(sorted(signals[i] - signals[j])) or "none"
        only_j = ", ".join(sorted(signals[j] - signals[i])) or "none"
        if doc_i is index.copilot_instructions:
            target_path = path_j
        elif doc_j is index.copilot_instructions:
            target_path = path_i
        else:
            target_path = max(path_i, path_j)
        diags.append((target_path, Diagnostic(
            rule_id="foundation.entrypoints.consistent", severity=Severity.INFO,
            message=f"{doc_i.path.name} and {doc_j.path.name} cover different topics "
                    f"({doc_i.path.name} only: {only_i}; {doc_j.path.name} only: {only_j}) "
                    f"— check whether one has gone stale.",
        )))
    return consistent / len(pairs), diags
