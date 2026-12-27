"""How much an artifact actually says, for the presence rules.

A presence rule that asks only "does the file exist?" is satisfied by a file
that says "Do the thing.", and a repository made of nothing but such files once
scored an A. These helpers grade the existence claim by content instead: below
a small floor the credit is proportional, above it the credit is full.

The floors measure *whether* there is content, not whether it is any good. No
static check can tell useful instructions from confident filler, and nothing
here pretends to. They are low so that short, real files keep their credit
(`config.ARTIFACT_MIN_WORDS`), and going past them earns nothing extra.
"""
from __future__ import annotations

import posixpath
import re
import shlex
from pathlib import PurePosixPath
from typing import Any, Iterable

import yaml

from airx import config
from airx import markdown as md
from airx.fs import RepoTree
from airx.model import ParsedDocument

_WORD_RE = re.compile(r"\w[\w'./:-]*")
_HEADING_RE = re.compile(r"\s{0,3}#{1,6}\s")
_COMMENT_RE = re.compile(r"<!--.*?-->", re.DOTALL)


def word_count(body: str) -> int:
    """Words in `body` outside HTML comments and headings.

    Comments are not instructions and a heading names content rather than
    being it. Code counts: for many skills the command *is* the instruction.
    """
    words = 0
    in_fence = False
    for line in _COMMENT_RE.sub(" ", body).splitlines():
        if line.lstrip().startswith(("```", "~~~")):
            in_fence = not in_fence
            continue
        # A `# comment` inside a fence is not a heading.
        if in_fence or not _HEADING_RE.match(line):
            words += len(_WORD_RE.findall(line))
    return words


def _points_at_content(doc: ParsedDocument, rel: PurePosixPath, tree: RepoTree | None) -> bool:
    """Whether the body hands off to a document that exists. A two-line command
    that loads a real runbook is a pointer, not a stub."""
    if tree is None:
        return False
    targets = md.referenced_markdown(doc.body, rel) + md.imported_markdown(doc.body, rel)
    return any(t != rel and tree.resolves(t.as_posix()) for t in targets)


def presence_credit(
    artifacts: Iterable[Any], tree: RepoTree | None,
) -> tuple[float, Any, int]:
    """`(credit, fullest artifact, its word count)` for one kind of artifact.

    The best single file sets the credit, so stubs cannot be summed into
    substance and one short file beside real ones costs nothing. A file this
    snapshot never read, or one that failed to parse, keeps full credit: the
    first is a limit of the scan and the second has a rule of its own.
    """
    best: tuple[float, Any, int] = (0.0, None, 0)
    for artifact in artifacts:
        if artifact.doc is None:
            return 1.0, artifact, 0
        words = word_count(artifact.doc.body)
        credit = min(1.0, words / config.ARTIFACT_MIN_WORDS)
        if credit < 1.0 and _points_at_content(artifact.doc, artifact.rel_path, tree):
            credit = 1.0
        if best[1] is None or credit > best[0]:
            best = (credit, artifact, words)
        if credit >= 1.0:
            break
    return best


# --- configuration that does nothing -----------------------------------------

#: Programs that exit without doing work. A server, hook or setup step made
#: only of these is configured in name alone.
_NOOP_PROGRAMS = frozenset({":", "true", "false", "echo", "printf", "exit", "sleep"})
_SHELL_SPLIT_RE = re.compile(r"\n|;|&&|\|\|")
#: A pipe, redirection or substitution can make `echo` do real work.
_SHELL_ACTIVE_CHARS = frozenset("|><`$")


def _is_noop_segment(segment: str) -> bool:
    segment = segment.strip()
    if not segment or segment.startswith("#"):
        return True
    if not _SHELL_ACTIVE_CHARS.isdisjoint(segment):
        return False
    try:
        words = shlex.split(segment)
    except ValueError:
        return False
    return bool(words) and posixpath.basename(words[0]) in _NOOP_PROGRAMS


def is_noop_command(command: str) -> bool:
    """Whether every part of a shell command does nothing."""
    return all(_is_noop_segment(s) for s in _SHELL_SPLIT_RE.split(command))


def mcp_declares_server(data: Any, server_keys: Iterable[str]) -> bool:
    """Whether a parsed MCP file declares at least one server that could run."""
    if not isinstance(data, dict):
        return True  # malformed; `tooling.mcp.valid` reports it
    container = next((data[k] for k in server_keys if k in data), None)
    if container is None:
        return False
    if not isinstance(container, dict):
        return True
    return any(
        not (isinstance(s, dict) and "url" not in s
             and isinstance(s.get("command"), str) and is_noop_command(s["command"]))
        for s in container.values()
    )


#: Keys holding a hook's command: `command` in Claude Code settings, the
#: others in `.github/hooks/*.json`.
_HOOK_COMMAND_KEYS = ("command", "bash", "powershell")


def hooks_do_something(node: Any) -> bool:
    """Whether a `hooks` structure holds at least one entry that does work.

    An entry of a kind with no shell command (`prompt`, `agent`, `http`)
    counts, since there is nothing in it to call empty.
    """
    if isinstance(node, list):
        return any(hooks_do_something(item) for item in node)
    if not isinstance(node, dict):
        return False
    commands = [node[k] for k in _HOOK_COMMAND_KEYS if isinstance(node.get(k), str)]
    if commands:
        return any(not is_noop_command(c) for c in commands)
    if isinstance(node.get("type"), str):
        return True
    return any(hooks_do_something(value) for value in node.values())


def workflow_does_something(text: str) -> bool:
    """Whether a workflow has a step beyond checking out the code and echoing."""
    try:
        data = yaml.safe_load(text)
    except (yaml.YAMLError, ValueError, RecursionError):
        return True  # cannot be judged, so not judged
    jobs = data.get("jobs") if isinstance(data, dict) else None
    if not isinstance(jobs, dict):
        return False
    for job in jobs.values():
        if not isinstance(job, dict):
            continue
        if isinstance(job.get("uses"), str):
            return True
        steps = job.get("steps")
        for step in steps if isinstance(steps, list) else ():
            if not isinstance(step, dict):
                continue
            uses, run = step.get("uses"), step.get("run")
            if isinstance(uses, str) and not uses.startswith("actions/checkout@"):
                return True
            if isinstance(run, str) and not is_noop_command(run):
                return True
    return False
