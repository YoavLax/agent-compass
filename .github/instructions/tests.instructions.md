---
applyTo: "tests/**/*.py"
description: How the pytest suite is organised and what a rule test needs.
---

# Tests

- Build small repositories in `tmp_path` and call the rule function directly.
  Add a directory under `tests/fixtures/` only for a whole-report assertion,
  because every fixture is shared and changing one moves other tests' scores.
- Cover pass, fail and not applicable (`None`) for each rule. For a false
  positive, start from the real text that triggered it.
- Give files in a passing case at least 25 words of real instructions. Shorter
  ones count as stubs and earn partial credit, so the test fails for the wrong
  reason.
- Never touch the network. `tests/test_ingest.py` shows how to fake GitHub.
- Do not loosen `tests/fixtures/repo_hollow` or its assertion. It holds one
  near-empty file of every kind and once scored an A; it must stay at E or F.
- Do not weaken `tests/test_partial_snapshot.py` or `tests/test_determinism.py`
  to make a rule pass. They fail when the rule is wrong, not the test.

Run one file with `python -m pytest -q tests/test_rules_scoping.py`, then the
whole suite before you finish.
