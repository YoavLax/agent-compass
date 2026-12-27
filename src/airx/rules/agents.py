"""Agents pillar: custom agent files and reusable prompt files
(plan-v2-fable.md §4.5).

Covers `.github/agents/**/*.md`, `.claude/agents/**/*.md`, and
`.github/prompts/**/*.prompt.md`. All rules here are REPO-scope: agent and
prompt artifacts are discovered as `Artifact`s on the `ArtifactIndex` (not as
skill documents), so each rule iterates the relevant artifact tuple in sorted
order, evaluates per file, aggregates by mean, and attaches per-file
`(rel_path, Diagnostic)` findings. Every rule is N/A when no agent
(respectively prompt) files exist.

Description scoring and person-voice detection are deliberately shared with
the skills pillar: `score_description` and the first/second-person regexes are
reused from `airx.rules.skills` so both pillars grade text identically.
"""
from __future__ import annotations

from pathlib import PurePosixPath

from airx import config
from airx.discovery import ArtifactIndex
from airx.model import (
    Applicability, Artifact, ArtifactKind, Diagnostic, Pillar, Platform, RuleSource, Severity,
)
from airx.rules import skills as skills_rules
from airx.rules.fields import classify_unknown_fields, extensions_message, typo_message
from airx.rules.registry import RuleScope, rule
from airx.rules.skills import score_description
from airx.substance import presence_credit
from airx.tokenizer import estimate_tokens

_DOC_URL_CLAUDE_AGENTS = "https://code.claude.com/docs/en/sub-agents"
_DOC_URL_COPILOT_AGENTS = "https://code.visualstudio.com/docs/copilot/customization/custom-agents"
_DOC_URL_PROMPTS = "https://code.visualstudio.com/docs/copilot/customization/prompt-files"
_DOC_URL_COMMANDS = "https://code.claude.com/docs/en/commands"
_DOC_URL_CLAUDE_SKILLS = "https://code.claude.com/docs/en/skills"
_DOC_URL_MCP = "https://code.claude.com/docs/en/mcp"

#: Container keys under which MCP server definitions live (mirrors
#: airx.rules.tooling._MCP_SERVER_KEYS; duplicated locally to keep the two
#: pillars independent of each other's internals).
_MCP_SERVER_KEYS: tuple[str, ...] = ("mcpServers", "servers")

#: One diagnostic per file, keyed by repo-relative path (scoring normalizes
#: these tuples into path-annotated findings).
FileDiag = tuple[PurePosixPath, Diagnostic]

#: Directories each assistant loads project skills from. Copilot:
#: docs.github.com/en/copilot/concepts/agents/about-agent-skills. Claude Code:
#: code.claude.com/docs/en/skills, which does not list `.agents/skills`.
_COPILOT_SKILL_ROOTS = (".github", ".claude", ".agents")
_CLAUDE_SKILL_ROOTS = (".claude",)


def _sorted_artifacts(artifacts: tuple[Artifact, ...]) -> list[Artifact]:
    return sorted(artifacts, key=lambda a: a.rel_path.as_posix())


def _agent_docs(index: ArtifactIndex) -> list[Artifact]:
    """Agent artifacts that parsed successfully, in sorted path order."""
    return [a for a in _sorted_artifacts(index.agents) if a.doc is not None]


def _mean(sats: list[float]) -> float:
    return sum(sats) / len(sats)


def _description_of(artifact: Artifact) -> str | None:
    desc = artifact.doc.frontmatter.get("description") if artifact.doc else None
    if isinstance(desc, str) and desc.strip():
        return desc
    return None


def _is_user_invocable(artifact: Artifact) -> bool:
    """`user-invocable: false` hides a skill from the `/` menu, so it cannot
    stand in for a command."""
    if artifact.doc is None:
        return True
    return str(artifact.doc.frontmatter.get("user-invocable", True)).lower() != "false"


def _slash_skills(index: ArtifactIndex, roots: tuple[str, ...]) -> list[Artifact]:
    """Skills a user can run as `/name`, loaded from `<root>/skills/`.

    The directory may also be reached through a symlink, since sharing one
    folder by linking `.claude/skills` to it is common. A link's target is
    unknown (`RepoTree.links`), so a link to a whole directory vouches for every
    skill and a link to one skill vouches for skills with that folder name.
    """
    def under_root(path: PurePosixPath) -> bool:
        return path.name == "skills" and path.parent.name in roots

    links = index.tree.links if index.tree else frozenset()
    all_linked = any(under_root(link) or link.as_posix() in roots for link in links)
    linked_names = {link.name for link in links if under_root(link.parent)}
    return [
        a for a in _sorted_artifacts(index.artifacts)
        if a.kind == ArtifactKind.SKILL
        # A skill that failed to parse is `skills.parses`' finding, not a skill.
        and (a.doc is not None or a.not_analyzed)
        and _is_user_invocable(a)
        and (
            all_linked
            or a.rel_path.parent.name in linked_names
            or any(under_root(parent) for parent in a.rel_path.parents)
        )
    ]


# =============================================================================
# presence
# =============================================================================

@rule(
    id="agents.present", pillar=Pillar.AGENTS, scope=RuleScope.REPO,
    applicability=Applicability.PRESENCE, weight=5, severity=Severity.INFO,
    source=RuleSource.ADVISORY, doc_url=_DOC_URL_CLAUDE_AGENTS,
    summary="At least one custom agent file exists (.github/agents/ or .claude/agents/).",
    why="Custom agents give recurring tasks a scoped persona with its own tools and instructions instead of re-prompting from scratch.",
    fix="Add an agent Markdown file under .claude/agents/ or .github/agents/ with name, description, and tools frontmatter.",
    fix_by_platform=(
        (Platform.COPILOT, "Add an agent Markdown file under .github/agents/ with name, description, "
                           "and tools frontmatter."),
        (Platform.CLAUDE, "Add an agent Markdown file under .claude/agents/ with name, description, "
                          "and tools frontmatter."),
    ),
    effort="authoring",
)
def check_agents_present(index: ArtifactIndex):
    if index.agents:
        credit, fullest, words = presence_credit(index.agents, index.tree)
        if credit >= 1.0:
            return 1.0, []
        return credit, [(fullest.rel_path, Diagnostic(
            rule_id="agents.present", severity=Severity.INFO,
            message=f"The fullest agent has only {words} word(s) of instructions; "
                    f"under {config.ARTIFACT_MIN_WORDS} it counts as a stub.",
        ))]
    return 0.0, [Diagnostic(
        rule_id="agents.present", severity=Severity.INFO,
        message="No custom agent files found (.github/agents/**/*.md or .claude/agents/**/*.md).",
    )]


@rule(
    id="prompts.present", pillar=Pillar.AGENTS, scope=RuleScope.REPO,
    applicability=Applicability.PRESENCE, weight=3, severity=Severity.INFO,
    source=RuleSource.ADVISORY, doc_url=_DOC_URL_PROMPTS,
    platforms=(Platform.COPILOT,),
    why="A skill or prompt file turns a common workflow into a one-command invocation shared by the whole team.",
    fix="Add a skill under .github/skills/<name>/SKILL.md for a recurring task, invoked as /<name>.",
    effort="authoring",
    summary="At least one reusable workflow exists for Copilot: a skill in .github/skills/, "
            ".claude/skills/ or .agents/skills/, or a prompt file (.github/prompts/**/*.prompt.md).",
)
def check_prompts_present(index: ArtifactIndex):
    # VS Code: "For new reusable workflows, create an agent skill." Prompt files
    # still count, but a repository that moved to skills is not missing them.
    workflows = [*index.prompts, *_slash_skills(index, _COPILOT_SKILL_ROOTS)]
    if workflows:
        credit, fullest, words = presence_credit(workflows, index.tree)
        if credit >= 1.0:
            return 1.0, []
        return credit, [(fullest.rel_path, Diagnostic(
            rule_id="prompts.present", severity=Severity.INFO,
            message=f"The fullest prompt file or skill has only {words} word(s) of instructions; "
                    f"under {config.ARTIFACT_MIN_WORDS} it counts as a stub.",
        ))]
    return 0.0, [Diagnostic(
        rule_id="prompts.present", severity=Severity.INFO,
        message="No reusable workflow found for Copilot (a skill in .github/skills/, .claude/skills/ "
                "or .agents/skills/, or a prompt file in .github/prompts/).",
    )]


@rule(
    id="agents.commands.present", pillar=Pillar.AGENTS, scope=RuleScope.REPO,
    applicability=Applicability.PRESENCE, weight=3, severity=Severity.INFO,
    source=RuleSource.ADVISORY, doc_url=_DOC_URL_CLAUDE_SKILLS,
    platforms=(Platform.CLAUDE,),
    why="A skill or custom command turns a recurring workflow (review checklist, release steps) into a "
        "one-invocation, reviewable, versioned prompt instead of a re-typed instruction.",
    fix="Add a skill under .claude/skills/<name>/SKILL.md for a recurring task, invoked as /<name>.",
    effort="authoring",
    summary="At least one reusable workflow exists for Claude Code: a skill in .claude/skills/ "
            "or a custom command (.claude/commands/**/*.md).",
)
def check_commands_present(index: ArtifactIndex):
    # Claude Code: "Custom commands have been merged into skills."
    workflows = [*index.commands, *_slash_skills(index, _CLAUDE_SKILL_ROOTS)]
    if workflows:
        credit, fullest, words = presence_credit(workflows, index.tree)
        if credit >= 1.0:
            return 1.0, []
        return credit, [(fullest.rel_path, Diagnostic(
            rule_id="agents.commands.present", severity=Severity.INFO,
            message=f"The fullest command or skill has only {words} word(s) of instructions; "
                    f"under {config.ARTIFACT_MIN_WORDS} it counts as a stub.",
        ))]
    return 0.0, [Diagnostic(
        rule_id="agents.commands.present", severity=Severity.INFO,
        message="No reusable workflow found for Claude Code (a skill in .claude/skills/ or a "
                "command in .claude/commands/).",
    )]


# =============================================================================
# agent frontmatter
# =============================================================================

@rule(
    id="agents.frontmatter.present", pillar=Pillar.AGENTS, scope=RuleScope.REPO,
    applicability=Applicability.QUALITY, weight=4, severity=Severity.ERROR,
    source=RuleSource.SPEC, doc_url=_DOC_URL_CLAUDE_AGENTS,
    why="An agent file without frontmatter has no name, description, or tool scope, so the platform cannot route to it.",
    fix="Add a YAML frontmatter block (---) with at least name and description to each agent file.",
    effort="additive",
    summary="Every agent file has non-empty YAML frontmatter.",
    spec_quote="Subagents are Markdown files with YAML frontmatter.",
)
def check_agents_frontmatter_present(index: ArtifactIndex):
    # Contents rule: judge only the agent files this snapshot actually read.
    agents = _sorted_artifacts(index.analyzed(index.agents))
    if not agents:
        return None
    sats: list[float] = []
    diags: list[FileDiag] = []
    for a in agents:
        if a.doc is None:
            sats.append(0.0)
            diags.append((a.rel_path, Diagnostic(
                rule_id="agents.frontmatter.present", severity=Severity.ERROR,
                message=f"Agent file failed to parse: {a.parse_error}",
            )))
        elif not a.doc.frontmatter:
            sats.append(0.0)
            diags.append((a.rel_path, Diagnostic(
                rule_id="agents.frontmatter.present", severity=Severity.ERROR,
                message="Agent file has no YAML frontmatter; add a --- block with name, description, and tools.",
            )))
        else:
            sats.append(1.0)
    return _mean(sats), diags


@rule(
    id="agents.name.required", pillar=Pillar.AGENTS, scope=RuleScope.REPO,
    applicability=Applicability.QUALITY, weight=4, severity=Severity.ERROR,
    source=RuleSource.SPEC, doc_url=_DOC_URL_CLAUDE_AGENTS,
    platforms=(Platform.CLAUDE,),
    why="Claude Code identifies a subagent by its frontmatter name; without it the agent cannot be invoked.",
    fix="Add a non-empty `name:` field to each .claude/agents/*.md frontmatter.",
    effort="mechanical",
    summary="Every .claude/agents/ file declares a non-empty string `name`.",
    spec_quote="The following fields can be used in the YAML frontmatter. Only `name` and `description` are required.",
)
def check_agents_name_required(index: ArtifactIndex):
    claude_agents = [
        a for a in _agent_docs(index) if a.platform == Platform.CLAUDE
    ]
    if not claude_agents:
        return None  # N/A: .github/agents files use the filename as the name.
    sats: list[float] = []
    diags: list[FileDiag] = []
    for a in claude_agents:
        name = a.doc.frontmatter.get("name")
        if isinstance(name, str) and name.strip():
            sats.append(1.0)
        else:
            sats.append(0.0)
            diags.append((a.rel_path, Diagnostic(
                rule_id="agents.name.required", severity=Severity.ERROR,
                message="Claude agent file is missing a non-empty string `name` in frontmatter.",
            )))
    return _mean(sats), diags


@rule(
    id="agents.description.required", pillar=Pillar.AGENTS, scope=RuleScope.REPO,
    applicability=Applicability.QUALITY, weight=4, severity=Severity.ERROR,
    source=RuleSource.SPEC, doc_url=_DOC_URL_CLAUDE_AGENTS,
    why="The description is what the platform matches against to decide when to delegate to the agent.",
    fix="Add a non-empty `description:` field describing what the agent does and when to use it.",
    effort="authoring",
    summary="Every agent file declares a non-empty string `description`.",
    spec_quote="The following fields can be used in the YAML frontmatter. Only `name` and `description` are required.",
)
def check_agents_description_required(index: ArtifactIndex):
    agents = _agent_docs(index)
    if not agents:
        return None
    sats: list[float] = []
    diags: list[FileDiag] = []
    for a in agents:
        desc = a.doc.frontmatter.get("description")
        if isinstance(desc, str) and desc.strip():
            sats.append(1.0)
        else:
            sats.append(0.0)
            diags.append((a.rel_path, Diagnostic(
                rule_id="agents.description.required", severity=Severity.ERROR,
                message="Agent file is missing a non-empty string `description` in frontmatter.",
            )))
    return _mean(sats), diags


@rule(
    id="agents.description.quality", pillar=Pillar.AGENTS, scope=RuleScope.REPO,
    applicability=Applicability.QUALITY, weight=4, severity=Severity.WARNING,
    source=RuleSource.ADVISORY, doc_url="https://agentskills.io/skill-creation/optimizing-descriptions",
    why="A specific, trigger-rich description determines whether the platform ever delegates work to the agent.",
    fix="Rewrite the description with action verbs, trigger phrases, and domain keywords (mirror a well-scored SKILL.md description).",
    effort="authoring",
    summary="Graded 0-100 score of agent description discoverability (shared with the skills scorer).",
)
def check_agents_description_quality(index: ArtifactIndex):
    scored = [(a, _description_of(a)) for a in _agent_docs(index)]
    scored = [(a, d) for a, d in scored if d is not None]
    if not scored:
        return None  # N/A: missing descriptions are agents.description.required's finding.
    sats: list[float] = []
    diags: list[FileDiag] = []
    for a, desc in scored:
        score, suggestions = score_description(desc)
        sats.append(score / 100.0)
        suffix = " Suggestions: " + "; ".join(suggestions) if suggestions else ""
        diags.append((a.rel_path, Diagnostic(
            rule_id="agents.description.quality", severity=Severity.INFO,
            message=f"Description quality score: {score}/100.{suffix}",
        )))
    return _mean(sats), diags


@rule(
    id="agents.description.person-voice", pillar=Pillar.AGENTS, scope=RuleScope.REPO,
    applicability=Applicability.QUALITY, weight=2, severity=Severity.WARNING,
    source=RuleSource.ADVISORY, doc_url="https://agentskills.io/skill-creation/optimizing-descriptions",
    why="Third-person descriptions route better because the model reads them as capability statements, not dialogue.",
    fix="Rewrite the description in third person, e.g. 'Reviews...' instead of 'I review...' or 'You can...'.",
    effort="mechanical",
    summary="Agent descriptions are written in third person, not first/second person.",
)
def check_agents_description_person_voice(index: ArtifactIndex):
    scored = [(a, _description_of(a)) for a in _agent_docs(index)]
    scored = [(a, d) for a, d in scored if d is not None]
    if not scored:
        return None
    sats: list[float] = []
    diags: list[FileDiag] = []
    for a, desc in scored:
        m = skills_rules._FIRST_PERSON_RE.search(desc)
        voice = "first"
        if m is None:
            m = skills_rules._SECOND_PERSON_RE.search(desc)
            voice = "second"
        if m is None:
            sats.append(1.0)
        else:
            sats.append(0.0)
            diags.append((a.rel_path, Diagnostic(
                rule_id="agents.description.person-voice", severity=Severity.WARNING,
                message=f"Agent description uses {voice}-person voice ('{m.group().strip()}'). "
                        f"Use third person, e.g. 'Reviews...' or 'Generates...'.",
            )))
    return _mean(sats), diags


@rule(
    id="agents.tools.declared", pillar=Pillar.AGENTS, scope=RuleScope.REPO,
    applicability=Applicability.QUALITY, weight=5, severity=Severity.WARNING,
    source=RuleSource.ADVISORY, doc_url=_DOC_URL_CLAUDE_AGENTS,
    why="An agent without a `tools` declaration inherits every tool; least privilege limits blast radius and sharpens behavior.",
    fix="Declare an explicit `tools:` list with only the tools the agent needs.",
    effort="additive",
    summary="Every agent file declares a `tools` field (least privilege over inherit-everything).",
)
def check_agents_tools_declared(index: ArtifactIndex):
    agents = _agent_docs(index)
    if not agents:
        return None
    sats: list[float] = []
    diags: list[FileDiag] = []
    for a in agents:
        if "tools" in a.doc.frontmatter:
            sats.append(1.0)
        else:
            sats.append(0.0)
            diags.append((a.rel_path, Diagnostic(
                rule_id="agents.tools.declared", severity=Severity.WARNING,
                message="Agent file declares no `tools` field, so it inherits every available tool.",
            )))
    return _mean(sats), diags


@rule(
    id="agents.unknown-fields", pillar=Pillar.AGENTS, scope=RuleScope.REPO,
    applicability=Applicability.QUALITY, weight=2, severity=Severity.WARNING,
    source=RuleSource.ADVISORY, doc_url=_DOC_URL_COPILOT_AGENTS,
    why="A misspelled agent frontmatter field is silently ignored, so the setting its author "
        "wrote never takes effect.",
    fix="Correct any frontmatter field that misspells a known agent field.",
    effort="mechanical",
    summary="Agent frontmatter contains no misspelling of a known agent field.",
)
def check_agents_unknown_fields(index: ArtifactIndex):
    """Scored on the typos only — see `airx.rules.fields` for why extension
    keys are reported without being counted against the repository."""
    agents = _agent_docs(index)
    if not agents:
        return None
    sats: list[float] = []
    diags: list[FileDiag] = []
    for a in agents:
        verdict = classify_unknown_fields(a.doc.frontmatter, config.KNOWN_AGENT_FIELDS)
        sats.append(0.0 if verdict.typos else 1.0)
        for field, suggestion in verdict.typos:
            diags.append((a.rel_path, Diagnostic(
                rule_id="agents.unknown-fields", severity=Severity.WARNING,
                message=typo_message(field, suggestion),
            )))
        if verdict.extensions:
            diags.append((a.rel_path, Diagnostic(
                rule_id="agents.unknown-fields", severity=Severity.INFO,
                message=extensions_message(verdict.extensions, "agent"),
            )))
    return _mean(sats), diags


@rule(
    id="agents.sizing", pillar=Pillar.AGENTS, scope=RuleScope.REPO,
    applicability=Applicability.QUALITY, weight=3, severity=Severity.WARNING,
    source=RuleSource.SPEC, doc_url=_DOC_URL_CLAUDE_AGENTS,
    why="Oversized agent files consume context on every delegation and dilute the instructions that matter.",
    fix="Trim the agent file below 500 lines / ~8,000 tokens; move reference material elsewhere.",
    effort="authoring",
    summary=f"Every agent file is at most {config.AGENT_MAX_LINES} lines and ~{config.AGENT_MAX_TOKENS} tokens.",
)
def check_agents_sizing(index: ArtifactIndex):
    agents = _agent_docs(index)
    if not agents:
        return None
    sats: list[float] = []
    diags: list[FileDiag] = []
    for a in agents:
        lines = a.doc.line_count
        tokens = estimate_tokens(a.doc.raw_text)
        issues: list[str] = []
        if lines > config.AGENT_MAX_LINES:
            issues.append(f"{lines} lines (limit {config.AGENT_MAX_LINES})")
        if tokens > config.AGENT_MAX_TOKENS:
            issues.append(f"~{tokens} tokens (limit {config.AGENT_MAX_TOKENS})")
        if not issues:
            sats.append(1.0)
        else:
            sats.append(0.0)
            diags.append((a.rel_path, Diagnostic(
                rule_id="agents.sizing", severity=Severity.WARNING,
                message=f"Agent file is oversized: {'; '.join(issues)}.",
            )))
    return _mean(sats), diags


# =============================================================================
# prompt frontmatter
# =============================================================================

#: Built-in agents a prompt's `agent:` field may name without any agent file
#: existing. The VS Code prompt-file reference gives `agent:` as "the agent used
#: for running the prompt: `ask`, `agent`, `plan`, or the name of a custom
#: agent", and its own worked example is literally `agent: 'agent'`. Treating
#: these as dangling references reported every correctly-written prompt file in
#: a repository as broken.
BUILTIN_AGENTS: frozenset[str] = frozenset({"ask", "agent", "plan"})


def _known_agent_names(index: ArtifactIndex) -> frozenset[str]:
    """Names a prompt's `agent:` field can legitimately reference: the built-in
    agents, plus each agent file's filename stem and its frontmatter `name`."""
    names: set[str] = set(BUILTIN_AGENTS)
    for a in _sorted_artifacts(index.agents):
        names.add(a.rel_path.stem)
        if a.doc is not None:
            name = a.doc.frontmatter.get("name")
            if isinstance(name, str) and name.strip():
                names.add(name.strip())
    return frozenset(names)


@rule(
    id="prompts.frontmatter.valid", pillar=Pillar.AGENTS, scope=RuleScope.REPO,
    applicability=Applicability.QUALITY, weight=3, severity=Severity.WARNING,
    source=RuleSource.SPEC, doc_url=_DOC_URL_PROMPTS,
    platforms=(Platform.COPILOT,),
    why="A misspelled prompt field is ignored, and a dangling agent reference makes the prompt silently fall back to the default agent.",
    fix="Correct any frontmatter field that misspells a known prompt field, and point `agent:` at an existing agent file's name or filename stem.",
    effort="mechanical",
    summary="Prompt frontmatter misspells no known field, and any `agent:` reference resolves to an existing agent.",
)
def check_prompts_frontmatter_valid(index: ArtifactIndex):
    prompts = [a for a in _sorted_artifacts(index.prompts) if a.doc is not None]
    if not prompts:
        return None
    agent_names = _known_agent_names(index)
    sats: list[float] = []
    diags: list[FileDiag] = []
    for p in prompts:
        fm = p.doc.frontmatter
        file_diags: list[Diagnostic] = []
        scored_diags = 0  # only these decide the file's satisfaction
        if fm:  # a prompt with no frontmatter passes: nothing to validate.
            verdict = classify_unknown_fields(fm, config.KNOWN_PROMPT_FIELDS)
            for field, suggestion in verdict.typos:
                file_diags.append(Diagnostic(
                    rule_id="prompts.frontmatter.valid", severity=Severity.WARNING,
                    message=typo_message(field, suggestion),
                ))
                scored_diags += 1
            if verdict.extensions:
                file_diags.append(Diagnostic(
                    rule_id="prompts.frontmatter.valid", severity=Severity.INFO,
                    message=extensions_message(verdict.extensions, "prompt"),
                ))
            agent_ref = fm.get("agent")
            if isinstance(agent_ref, str) and agent_ref.strip() and agent_ref.strip() not in agent_names:
                file_diags.append(Diagnostic(
                    rule_id="prompts.frontmatter.valid", severity=Severity.WARNING,
                    message=f"Prompt references agent '{agent_ref.strip()}' but no agent file with that "
                            f"frontmatter name or filename stem exists.",
                ))
                scored_diags += 1
        sats.append(1.0 if not scored_diags else 0.0)
        diags.extend((p.rel_path, d) for d in file_diags)
    return _mean(sats), diags


# =============================================================================
# command frontmatter (v0.3.0)
# =============================================================================

@rule(
    id="agents.commands.frontmatter.valid", pillar=Pillar.AGENTS, scope=RuleScope.REPO,
    applicability=Applicability.QUALITY, weight=3, severity=Severity.WARNING,
    source=RuleSource.SPEC, doc_url=_DOC_URL_COMMANDS,
    platforms=(Platform.CLAUDE,),
    why="A misspelled command field is silently ignored, and a dangling `agent:` reference makes "
        "`context: fork` silently fall back to the default general-purpose agent.",
    fix="Correct any frontmatter field that misspells a known command field, and point `agent:` "
        "at an existing agent file's name or filename stem.",
    effort="mechanical",
    summary="Claude command frontmatter misspells no known field, and any `agent:` reference "
            "resolves to an existing agent.",
)
def check_commands_frontmatter_valid(index: ArtifactIndex):
    commands = [a for a in _sorted_artifacts(index.commands) if a.doc is not None]
    if not commands:
        return None
    agent_names = _known_agent_names(index)
    sats: list[float] = []
    diags: list[FileDiag] = []
    for c in commands:
        fm = c.doc.frontmatter
        file_diags: list[Diagnostic] = []
        scored_diags = 0  # only these decide the file's satisfaction
        if fm:  # a command with no frontmatter passes: nothing to validate.
            verdict = classify_unknown_fields(fm, config.KNOWN_COMMAND_FIELDS)
            for field, suggestion in verdict.typos:
                file_diags.append(Diagnostic(
                    rule_id="agents.commands.frontmatter.valid", severity=Severity.WARNING,
                    message=typo_message(field, suggestion),
                ))
                scored_diags += 1
            if verdict.extensions:
                file_diags.append(Diagnostic(
                    rule_id="agents.commands.frontmatter.valid", severity=Severity.INFO,
                    message=extensions_message(verdict.extensions, "command"),
                ))
            agent_ref = fm.get("agent")
            if isinstance(agent_ref, str) and agent_ref.strip() and agent_ref.strip() not in agent_names:
                file_diags.append(Diagnostic(
                    rule_id="agents.commands.frontmatter.valid", severity=Severity.WARNING,
                    message=f"Command references agent '{agent_ref.strip()}' but no agent file with that "
                            f"frontmatter name or filename stem exists.",
                ))
                scored_diags += 1
        sats.append(1.0 if not scored_diags else 0.0)
        diags.extend((c.rel_path, d) for d in file_diags)
    return _mean(sats), diags


# =============================================================================
# agents.mcp-servers.resolve (v0.3.0)
# =============================================================================

def _known_mcp_server_names(index: ArtifactIndex) -> frozenset[str]:
    """Server names declared across every MCP config file in the repository."""
    names: set[str] = set()
    for artifact in index.mcp:
        data = artifact.json_data
        if not isinstance(data, dict):
            continue
        for key in _MCP_SERVER_KEYS:
            container = data.get(key)
            if isinstance(container, dict):
                names.update(str(name) for name in container)
    return frozenset(names)


def _mcp_server_refs(fm) -> list[str]:
    """Normalize an agent's `mcp-servers`/`mcpServers` frontmatter field (a
    comma-separated string or a YAML list) into a list of server-name strings.
    List entries that are inline `{name: config}` objects contribute their key."""
    raw = fm.get("mcpServers", fm.get("mcp-servers"))
    if raw is None:
        return []
    if isinstance(raw, str):
        return [s.strip() for s in raw.split(",") if s.strip()]
    if isinstance(raw, list):
        refs: list[str] = []
        for item in raw:
            if isinstance(item, str) and item.strip():
                refs.append(item.strip())
            elif isinstance(item, dict) and len(item) == 1:
                refs.append(str(next(iter(item))))
        return refs
    return []


@rule(
    id="agents.mcp-servers.resolve", pillar=Pillar.AGENTS, scope=RuleScope.REPO,
    applicability=Applicability.QUALITY, weight=3, severity=Severity.WARNING,
    source=RuleSource.SPEC, doc_url=_DOC_URL_MCP,
    why="An agent scoped to a nonexistent MCP server silently loses that tool access instead of "
        "failing loudly, so the agent quietly can't do what its author intended.",
    fix="Fix the server name, or declare the missing server in .mcp.json / .vscode/mcp.json.",
    effort="mechanical",
    summary="Values in an agent's `mcp-servers`/`mcpServers` frontmatter field correspond to "
            "server names actually declared in the repository's MCP config.",
)
def check_agents_mcp_servers_resolve(index: ArtifactIndex):
    agents = [a for a in _agent_docs(index) if _mcp_server_refs(a.doc.frontmatter)]
    if not agents:
        return None  # N/A: no agent scopes itself to specific MCP servers
    known = _known_mcp_server_names(index)
    sats: list[float] = []
    diags: list[FileDiag] = []
    for a in agents:
        unresolved = [name for name in _mcp_server_refs(a.doc.frontmatter) if name not in known]
        if not unresolved:
            sats.append(1.0)
        else:
            sats.append(0.0)
            for name in unresolved:
                diags.append((a.rel_path, Diagnostic(
                    rule_id="agents.mcp-servers.resolve", severity=Severity.WARNING,
                    message=f"Agent references MCP server '{name}' but no MCP config in this "
                            f"repository declares a server with that name.",
                )))
    return _mean(sats), diags
