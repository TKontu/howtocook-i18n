# SYNC-1: Change detection, update mode, safety rules, and history replay

Status and dependencies live in [TODO.md](../../TODO.md).

- Target references: [sync-pipeline-plan.md](../../docs/sync-pipeline-plan.md) (Daily job steps
  1–6, Safety rules, Done when).
- Objective: build `sync.py` managing `state.json`, classifying `new` / `changed` / `renamed` /
  `deleted` / `retry`, preserving permanent `<id>` across renames and updates, running update mode
  on changed recipes, enforcing safety rules (single-run lockfile, abort if >10% fail or >20
  deletions, keep last good version as `stale` on failure), and supporting `--replay` over real
  upstream Git history (May–Nov 2026 including mass edits).
- Scope / non-goals: `sync.py`, `tests/test_sync.py`, `TODO.md`. Cron wrapper, git push, and
  GitHub Actions watchdog belong in `SYNC-2`.
- Acceptance: offline TDD tests pass covering classification, rename ID preservation, safety
  aborts (>10% fail, >20 deletes), stale preservation in `index.json`, and lockfile contention.
  Live `--replay` over `/work/howtocook-en` May–Nov 2026 history completes cleanly and reports
  exact additions, updates, renames, and deletions.
- Evidence / residuals: implemented on branch `feat/sync-1-change-detection` (`sync.py`,
  `tests/test_sync.py`). Offline unit tests pass (`python3 -m unittest discover -s tests`: 46 tests
  OK). Live history replay seen (2026-12-23): `python3 sync.py --repo /work/howtocook-en --replay --since 2026-05-01 --until 2026-12-31`
  replayed 28 dish-touching commits from baseline 357 dishes to 363 dishes (`new=9 changed=1443
  renamed=0 deleted=3`), accurately capturing all four May 2026 mass edits (`~338`, `~361`,
  `~362`, `~363`).
