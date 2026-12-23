# OUT-1: Checked JSON and Markdown output

Status and dependencies live in [TODO.md](../../TODO.md).

- Target references: [sync-pipeline-plan.md](../../docs/sync-pipeline-plan.md) (Output, Daily job
  steps 4–5, Work items), [docs/format-1/README.md](../../docs/format-1/README.md),
  [recipe_format.py](../../recipe_format.py).
- Objective: build `build_recipe.py` that converts a Chinese HowToCook recipe + `ingredients.json`
  into a checked Format-1 JSON file (`recipes/<id>.json`), a deterministically rendered Markdown
  file (`recipes/<id>.md`), copied images (`images/<id>/...`), and a checked `index.json`,
  reapplying any `corrections/<id>.json` overlay and using `llm.py` (`gq` lease + targeted unload)
  with 1 bounded validation-feedback retry.
- Scope / non-goals: `build_recipe.py`, `tests/test_out.py`, `TODO.md`. Change detection and update
  mode belong in `SYNC-1`.
- Acceptance: offline TDD tests pass covering deterministic source metadata parsing, ingredient
  canonicalization, validation-feedback retry, `corrections/<id>.json` overlays, deterministic
  Markdown rendering, and `recipe_format.check()`. Live 5-recipe pilot against `/work/howtocook-en`
  under a `gq` lease passes `python3 recipe_format.py` with `ok`.
- Evidence / residuals: implemented on branch `feat/out-1-structured-export` (`build_recipe.py`,
  `tests/test_out.py`). Offline unit tests pass (`python3 -m unittest discover -s tests`: 40 tests
  OK). Live 5-recipe pilot seen (2026-12-23) against `/work/howtocook-en` (`qwen4-35b-a3b-iq4`
  under `gq` lease, targeted unload confirmed): exported `curry-stir-fried-crab` and
  `microwave-black-cod-with-scallion-and-ginger` passing `python3 recipe_format.py` (`ok`), caught
  Chinese image path bug (fixed to ASCII-numbered `images/<id>/1.<ext>` + tested) and caught 1
  ungrounded LLM amount (`sesame-oil: amount 5 is not in the source line`, validating the safety
  check).
