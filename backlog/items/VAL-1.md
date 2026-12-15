# VAL-1: Validation catches flattened steps and Chinese link text

Status and dependencies live in [TODO.md](../../TODO.md).

- Target references: ARCHITECTURE.md §1 (step numbering preserved, zero residual Chinese) and §4
  Stage 7 (numbered-step count preserved, zero Han characters in visible text).
- Objective: `translate.validate()` and `validate.check()` both report a translation that
  1. has a different number of numbered-list items than its source, or
  2. has Chinese text in a link label or image alt text. Today both strip the whole link or image
     before looking for Chinese.
- Scope / non-goals: `translate.py`, `validate.py` and `tests/`. Chinese in link and image targets
  stays allowed. No change to prompts, the glossary or normalization, and no handling of `tips/` files.
- Acceptance: a failing test first for each case in each of the two functions, plus a test that
  Chinese in link and image targets still passes; then
  `python3 -m unittest discover -s tests` passes. Offline, no model.
- Evidence / residuals: fixed on branch `fix/labels-and-validation`; tests failed before and pass after. Rerun on
  the saved pilot output: 17 of 20 recipes pass, 3 are now flagged for Chinese image captions.
