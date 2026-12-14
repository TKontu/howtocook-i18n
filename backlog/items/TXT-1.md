# TXT-1: Labels and closing line are identical in every file

Status and dependencies live in [TODO.md](../../TODO.md).

- Target references: ARCHITECTURE.md §1 (boilerplate always present, deterministic) and §4 stages 2 and 6.
- Objective: the difficulty label, calorie label and closing line always match the English in
  `glossary.json`, and validation reports a recipe where they do not.
- Premise: `normalize()` in `translate.py` replaces the Chinese strings only after the model has
  translated them, so it finds nothing. In a 20-recipe pilot on 2026-12-13 the closing line had 9
  different wordings and the calorie label 2.
- Scope / non-goals: `translate.py`, `validate.py`, `tests/`. No prompt tuning and no new glossary terms.
- Acceptance: a failing test first, using model output with a reworded closing line and
  "Estimated Calories:"; afterwards the output is canonical, and a missing or reworded line fails
  validation. `python3 -m unittest discover -s tests` passes. Offline, no model.
- Evidence / residuals: fixed on branch `fix/labels-and-validation`; tests failed before and pass after. Rerun on
  the saved pilot output: 17 of 20 recipes pass, 3 are now flagged for Chinese image captions.
