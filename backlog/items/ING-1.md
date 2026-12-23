# ING-1: Reviewed ingredient dictionary

Status and dependencies live in [TODO.md](../../TODO.md).

- Target references: [sync-pipeline-plan.md](../../docs/sync-pipeline-plan.md) (Output, Work items),
  [docs/format-1/README.md](../../docs/format-1/README.md) (Ingredients rules).
- Objective: build `build_ingredients.py` to scan the real Chinese corpus, seed from
  `docs/format-1/ingredients.json`, propose keys/names/synonyms via `llama-swap` under a `gq` lease
  in bounded batches, enforce zero collisions via `recipe_format.check_ingredients()`, and generate
  `ingredients.json` plus a top-100 review table (`docs/ingredients-review.md`).
- Scope / non-goals: `build_ingredients.py`, `ingredients.json`, `docs/ingredients-review.md`,
  `tests/test_ingredients.py`, `TODO.md`. Does not convert recipes yet (`OUT-1`).
- Acceptance: offline TDD tests pass for extraction, batching, synonym merging, collision
  avoidance, and `recipe_format.check_ingredients()`. Live run against `/work/howtocook-en` under
  a `gq` lease produces `ingredients.json` with 0 checker errors and targeted unload confirmed.
- Evidence / residuals: implemented on branch `feat/ing-1-ingredients` (`build_ingredients.py`,
  `ingredients.json`, `docs/ingredients-review.md`, `tests/test_ingredients.py`). Offline unit
  tests pass (`python3 -m unittest discover -s tests`: 34 tests OK). Live run seen (2026-12-23):
  `python3 build_ingredients.py --repo /work/howtocook-en --model qwen4-35b-a3b-iq4 --batch-size 45 --lease-est 10m`
  classified 1,043 unknown tokens across 363 dishes in 4m 28s (24/24 batches, 256 tools skipped)
  into **607 canonical keys** in `ingredients.json` with 0 `recipe_format.check_ingredients()`
  errors and targeted unload (`c0.qwen4-35b-a3b-iq4`). Residual: top-100 review table is in
  `docs/ingredients-review.md` for operator spot-check; LLM-built (not expert-reviewed).
