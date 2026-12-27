---
applyTo: "src/airx/rules/**/*.py"
description: Contract for scoring rules in the rule engine.
---

# Scoring rules

- Return `None` when a rule does not apply. Returning `0.0` instead counts
  against the repository, because only `None` leaves the pillar's denominator.
- Read files through the index, never the filesystem. Use
  `index.analyzed(index.<kind>)` for contents and `index.tree.resolves(path)`
  for existence, because an online scan lists every file but fetches only some.
- Sort artifacts by `rel_path.as_posix()` before iterating, so that findings
  come out in the same order on Windows, macOS and Linux.
- An `error` caps the whole grade, so it needs proof: set exactly one of
  `spec_quote` (copied verbatim from `doc_url`) or `objective_basis`. Import
  fails otherwise. If you can write neither, use `warning`.
- Put thresholds and weights in `src/airx/config.py` with a comment on where
  the number comes from, since a reader has to be able to dispute it.
- Prefer missing a problem to inventing one. A false finding tells a maintainer
  that a working file is broken.

After a change that can move a score:

1. Bump `RULESET_VERSION` in `src/airx/rules/registry.py`.
2. Regenerate the catalog with `airx rules --format md > docs/RULES.md`.
3. Say **scores change** in `CHANGELOG.md`, because users gate CI on the score.
4. Run `airx analyze` on a few real repositories and read the new findings.
   Fixtures only contain the mistakes we already thought of.
