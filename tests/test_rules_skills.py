from pathlib import Path

from airx import fs
from airx.discovery import build_index
from airx.parser import parse
from airx.model import Severity
from airx.rules import skills as rules


def _index(root: Path):
    """skills.references.resolve answers from the repository listing, so it
    needs the scanned tree as well as the document."""
    return build_index(fs.scan(root))


def _doc(tmp_path: Path, name: str, frontmatter_yaml: str, body: str = "\n# Body\n"):
    skill_dir = tmp_path / name
    skill_dir.mkdir(parents=True, exist_ok=True)
    path = skill_dir / "SKILL.md"
    raw = f"---\n{frontmatter_yaml}\n---\n{body}"
    path.write_text(raw, encoding="utf-8")
    return parse(path)


def test_name_dirname_mismatch_is_error(tmp_path):
    doc = _doc(tmp_path, "deploy-helper", "name: deployer\ndescription: Deploys things when asked.")
    sat, diags = rules.check_name_dirname_match(doc)
    assert sat == 0.0
    assert diags[0].severity == Severity.ERROR


def test_name_dirname_match_passes(tmp_path):
    doc = _doc(tmp_path, "deploy-helper", "name: deploy-helper\ndescription: Deploys things when asked.")
    sat, diags = rules.check_name_dirname_match(doc)
    assert sat == 1.0
    assert diags == []


def test_name_type_coercion_detected(tmp_path):
    doc = _doc(tmp_path, "x", "name: true\ndescription: Deploys things when asked.")
    sat, diags = rules.check_name_type(doc)
    assert sat == 0.0
    assert "bool" in diags[0].message


def test_name_charset_rejects_uppercase_and_slash(tmp_path):
    doc = _doc(tmp_path, "x", "name: My/Skill\ndescription: Deploys things when asked.")
    sat, diags = rules.check_name_charset(doc)
    assert sat == 0.0


def test_description_person_voice_flags_first_person(tmp_path):
    doc = _doc(tmp_path, "x", "name: x\ndescription: I can help you deploy things.")
    sat, diags = rules.check_description_person_voice(doc)
    assert sat == 0.0


def test_description_person_voice_passes_third_person(tmp_path):
    doc = _doc(tmp_path, "x", "name: x\ndescription: Deploys packaged releases when asked.")
    sat, diags = rules.check_description_person_voice(doc)
    assert sat == 1.0


def test_description_person_voice_ignores_when_you_trigger_clause(tmp_path):
    doc = _doc(
        tmp_path, "x",
        "name: x\ndescription: Use when you need to fix a failing test before committing.",
    )
    sat, diags = rules.check_description_person_voice(doc)
    assert sat == 1.0
    assert diags == []


def test_description_person_voice_allows_second_person(tmp_path):
    """No page forbids addressing the reader, and the one this rule cites
    prescribes an imperative that is a step away from it."""
    doc = _doc(tmp_path, "x", "name: x\ndescription: You can generate reports and validate data.")
    assert rules.check_description_person_voice(doc) == (1.0, [])


def test_description_person_voice_flags_first_person_at_warning(tmp_path):
    """What is left of the rule: the skill narrating itself. WARNING, because
    nothing recommends it and nothing forbids it either."""
    doc = _doc(tmp_path, "y", "name: y\ndescription: I can generate reports and validate data.")
    sat, diags = rules.check_description_person_voice(doc)
    assert sat == 0.0
    assert diags[0].severity == Severity.WARNING
    assert "Use this skill when" in diags[0].message


def test_description_quality_scores_good_over_bad(tmp_path):
    good = _doc(
        tmp_path, "good",
        "name: good\n"
        "description: >-\n"
        "  Validates and deploys packaged releases to staging. Use this skill\n"
        "  whenever the user asks to deploy, ship, or release a build.\n",
    )
    bad = _doc(tmp_path, "bad", "name: bad\ndescription: Helps with stuff.")
    good_sat, _ = rules.check_description_quality(good)
    bad_sat, _ = rules.check_description_quality(bad)
    assert good_sat > bad_sat


def test_description_quality_na_when_user_invoked_only(tmp_path):
    """Found analyzing mattpocock/skills: 20 of 35 skills set
    `disable-model-invocation: true`, and nearly every low description-quality
    score in that repo belonged to one of them. The model never routes to a
    user-invoked-only skill, so this rule (and min-score/coherence below)
    must not penalize its description for lacking routing signal."""
    doc = _doc(
        tmp_path, "bad",
        "name: bad\ndescription: Helps with stuff.\ndisable-model-invocation: true\n",
    )
    assert rules.check_description_quality(doc) is None
    assert rules.check_description_min_score(doc) is None
    assert rules.check_coherence(doc) is None


def test_description_quality_still_applies_when_not_user_invoked_only(tmp_path):
    doc = _doc(tmp_path, "bad", "name: bad\ndescription: Helps with stuff.")
    assert rules.check_description_quality(doc) is not None
    assert rules.check_description_min_score(doc) is not None
    assert rules.check_coherence(doc) is not None


def test_yaml_anchor_detected(tmp_path):
    doc = _doc(tmp_path, "x", "name: &n x\ndescription: *n")
    sat, diags = rules.check_yaml_anchors(doc)
    assert sat == 0.0


def test_no_xml_ignores_bare_placeholder_tokens(tmp_path):
    """'<slug>', '<commit>' etc. are a common CLI/doc convention for 'insert
    the real value here' (also covers non-markup uses of angle brackets,
    like a C# generic type parameter '<T>') \u2014 not literal markup that
    would leak into a routing prompt."""
    doc = _doc(
        tmp_path, "x",
        "name: x\ndescription: 'Creates a new errors/<slug>.mdx page and measures the impact of <commit>.'",
    )
    sat, diags = rules.check_description_no_xml(doc)
    assert sat == 1.0
    assert diags == []


def test_no_xml_still_flags_real_markup(tmp_path):
    """A tag with an attribute (real JSX/HTML, e.g. `<Link prefetch={true}>`)
    or a matching closing tag is still flagged."""
    doc = _doc(
        tmp_path, "x",
        "name: x\ndescription: 'Audits <Link prefetch={true}> calls and rewrites <b>bold</b> text.'",
    )
    sat, diags = rules.check_description_no_xml(doc)
    assert sat == 0.0
    assert "<Link prefetch={true}>" in diags[0].message
    assert "<b>" in diags[0].message


def test_references_resolve_flags_broken_but_not_out_of_tree(tmp_path):
    """One diagnostic, not two. `scripts/missing.sh` is inside the scanned tree
    and absent from it, which is a fact; `../../outside.txt` leaves the tree
    entirely, so the listing has nothing to say about it either way."""
    doc = _doc(
        tmp_path, "refs",
        "name: refs\ndescription: Uses references. Use this skill when the user asks to test references.",
        body="\nSee [missing](scripts/missing.sh) and [outside](../../outside.txt).\n",
    )
    sat, diags = rules.check_references_resolve(doc, _index(tmp_path))
    assert sat == 0.0
    assert len(diags) == 1
    assert "scripts/missing.sh" in diags[0].message


def test_references_resolve_does_not_judge_unlisted_directories(tmp_path):
    """`build/` is never listed, so its files cannot be called missing."""
    doc = _doc(
        tmp_path, "refs", "name: refs\ndescription: Uses references. Use this skill when asked.",
        body="\nSee [a](../build/lib/a.ts) and [b](../lib/b.ts).\n",
    )
    _, diags = rules.check_references_resolve(doc, _index(tmp_path))
    assert ["../lib/b.ts" in d.message for d in diags] == [True]


def test_references_resolve_github_relative_links_from_the_repo_root(tmp_path):
    (tmp_path / "CONTRIBUTING.md").write_text("# Contributing\n", encoding="utf-8")
    doc = _doc(
        tmp_path, "refs", "name: refs\ndescription: Uses references. Use this skill when asked.",
        body="\nPer our [guide](../blob/main/CONTRIBUTING.md) and [gone](../blob/main/GONE.md).\n",
    )
    _, diags = rules.check_references_resolve(doc, _index(tmp_path))
    assert ["GONE.md" in d.message for d in diags] == [True]


def test_references_resolve_not_applicable_when_no_refs(tmp_path):
    doc = _doc(tmp_path, "norefs", "name: norefs\ndescription: Does something. Use this skill when asked to do something.")
    assert rules.check_references_resolve(doc, _index(tmp_path)) is None


def test_references_resolve_passes_for_valid_reference(tmp_path):
    skill_dir = tmp_path / "goodrefs"
    skill_dir.mkdir(parents=True, exist_ok=True)
    (skill_dir / "helper.py").write_text("print('hi')\n", encoding="utf-8")
    path = skill_dir / "SKILL.md"
    path.write_text(
        "---\nname: goodrefs\ndescription: Uses references. Use this skill when asked.\n---\n"
        "\nSee [helper](helper.py) for details.\n",
        encoding="utf-8",
    )
    doc = parse(path)
    sat, diags = rules.check_references_resolve(doc, _index(tmp_path))
    assert sat == 1.0
    assert diags == []


def test_references_resolve_accepts_a_directory_link(tmp_path):
    """A markdown link to a folder (e.g. `[templates/](templates/)`) is a
    normal way to point at a directory for browsing, not a broken file
    reference \u2014 it resolves as long as the directory is scan-visible and
    non-empty."""
    skill_dir = tmp_path / "dirrefs"
    (skill_dir / "templates").mkdir(parents=True, exist_ok=True)
    (skill_dir / "templates" / "reply-fix.md").write_text("Fixed.\n", encoding="utf-8")
    path = skill_dir / "SKILL.md"
    path.write_text(
        "---\nname: dirrefs\ndescription: Uses references. Use this skill when asked.\n---\n"
        "\nSee the templates under [templates/](templates/) for reply phrasing.\n",
        encoding="utf-8",
    )
    doc = parse(path)
    sat, diags = rules.check_references_resolve(doc, _index(tmp_path))
    assert sat == 1.0
    assert diags == []


def test_references_resolve_rejects_an_empty_directory_link(tmp_path):
    skill_dir = tmp_path / "emptydirrefs"
    (skill_dir / "templates").mkdir(parents=True, exist_ok=True)
    path = skill_dir / "SKILL.md"
    path.write_text(
        "---\nname: emptydirrefs\ndescription: Uses references. Use this skill when asked.\n---\n"
        "\nSee [templates/](templates/).\n",
        encoding="utf-8",
    )
    doc = parse(path)
    sat, diags = rules.check_references_resolve(doc, _index(tmp_path))
    assert sat == 0.0
    assert len(diags) == 1


def test_references_resolve_skips_example_syntax_in_code_blocks(tmp_path):
    """Illustrative example markdown inside a fenced code block (e.g. a
    template for a *generated* file) is not a live reference the agent needs
    to load, so it must not be flagged as a broken link."""
    doc = _doc(
        tmp_path, "codeblockrefs",
        "name: codeblockrefs\ndescription: Uses references. Use this skill when asked.",
        body=(
            "\nExample structure:\n"
            "\n```txt\n"
            "- [Main README](README.md): getting started\n"
            "- [Spec](spec/technical-spec.md): requirements\n"
            "```\n"
        ),
    )
    assert rules.check_references_resolve(doc, _index(tmp_path)) is None


def test_directive_pattern_ignores_prose_and_urls(tmp_path):
    """'file:'/'source:' inside ordinary prose must not smuggle a malformed
    duplicate reference (a stray leading '[' from an adjacent markdown link,
    or a truncated URL) into the extracted set \u2014 only the real markdown
    link should be captured."""
    skill_dir = tmp_path / "directiverefs"
    skill_dir.mkdir(parents=True, exist_ok=True)
    (skill_dir / "data.csv").write_text("a,b\n", encoding="utf-8")
    path = skill_dir / "SKILL.md"
    path.write_text(
        "---\nname: directiverefs\ndescription: Uses references. Use this skill when asked.\n---\n"
        "\nRefer to the example input file: [`data.csv`](data.csv).\n"
        "\nSee the source: <https://github.com/example/repo> for background.\n",
        encoding="utf-8",
    )
    doc = parse(path)
    sat, diags = rules.check_references_resolve(doc, _index(tmp_path))
    assert sat == 1.0
    assert diags == []


def test_sizing_lines_fails_over_threshold(tmp_path):
    body = "\n" + ("Line of text.\n" * 600)
    doc = _doc(tmp_path, "big", "name: big\ndescription: Does something. Use this skill when asked.", body=body)
    sat, diags = rules.check_sizing_lines(doc)
    assert sat == 0.0


def test_compat_claude_only_is_always_satisfied(tmp_path):
    doc = _doc(tmp_path, "x", "name: x\ndescription: Does something. Use this skill when asked.\nmodel: opus")
    sat, diags = rules.check_compat_claude_only(doc)
    assert sat == 1.0
    assert len(diags) == 1


# --- v0.3.0 schema fix: current SKILL.md/command frontmatter fields ----------

def test_unknown_fields_accepts_current_schema(tmp_path):
    doc = _doc(
        tmp_path, "reviewer",
        "name: reviewer\ndescription: Reviews diffs when asked.\n"
        "when_to_use: When a PR is open.\ndisallowed-tools: Bash\npaths: 'src/**'\n"
        "effort: high\nbackground: false\nshell: bash\narguments: pr-number",
    )
    sat, diags = rules.check_unknown_fields(doc)
    assert sat == 1.0
    assert diags == []


def test_unknown_fields_still_flags_real_typo(tmp_path):
    doc = _doc(
        tmp_path, "reviewer",
        "name: reviewer\ndescriptoin: Reviews diffs when asked.",
    )
    sat, diags = rules.check_unknown_fields(doc)
    assert sat == 0.0
    assert diags[0].severity == Severity.WARNING
    assert "descriptoin" in diags[0].message
    assert "description" in diags[0].message


def test_unknown_fields_flags_case_and_separator_variants(tmp_path):
    """A field the loader will not see because it is spelled with the wrong
    case or separator is a certain miss, not a near one."""
    doc = _doc(
        tmp_path, "reviewer",
        "name: reviewer\ndescription: Reviews diffs when asked.\nWhen_To_Use: On a PR.",
    )
    sat, diags = rules.check_unknown_fields(doc)
    assert sat == 0.0
    assert "when_to_use" in diags[0].message


def test_unknown_fields_reports_extension_keys_without_scoring_them(tmp_path):
    """Deliberate extension keys are ignored by loaders exactly as intended, so
    they are reported once per file at INFO and do not fail the skill."""
    doc = _doc(
        tmp_path, "reviewer",
        "name: reviewer\ndescription: Reviews diffs when asked.\n"
        "mytool-model: some-model\nmytool-effort: high\nstage: review",
    )
    sat, diags = rules.check_unknown_fields(doc)
    assert sat == 1.0
    assert len(diags) == 1
    assert diags[0].severity == Severity.INFO
    for field in ("mytool-model", "mytool-effort", "stage"):
        assert f"'{field}'" in diags[0].message


def _references(tmp_path: Path, body: str):
    doc = _doc(tmp_path, "skills/demo", "name: demo\ndescription: d", body)
    return rules.check_references_resolve(doc, _index(tmp_path))[1]


def test_reference_to_a_symlink_is_not_missing(tmp_path):
    (tmp_path / "real").mkdir()
    (tmp_path / "real/guide.md").write_text("x")
    (tmp_path / "skills/demo").mkdir(parents=True)
    (tmp_path / "skills/demo/docs").symlink_to(tmp_path / "real")
    assert _references(tmp_path, "See [the guide](docs/guide.md).\n") == []


def test_reference_rendered_from_a_committed_template_is_not_missing(tmp_path):
    (tmp_path / "skills/demo").mkdir(parents=True)
    (tmp_path / "skills/demo/config.md.j2").write_text("x")
    assert _references(tmp_path, "See [config](config.md) and [gone](gone.md).\n") != []
    assert _references(tmp_path, "See [config](config.md).\n") == []


def test_reference_written_from_the_repository_root_is_not_missing(tmp_path):
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs/guide.md").write_text("x")
    assert _references(tmp_path, "See [guide](docs/guide.md).\n") == []
    assert len(_references(tmp_path, "See [guide](../docs/guide.md).\n")) == 1
