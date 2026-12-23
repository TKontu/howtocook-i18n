# SYNC-2: Daily job, publishing, and 7-day watchdog

Status and dependencies live in [TODO.md](../../TODO.md).

- Target references: [sync-pipeline-plan.md](../../docs/sync-pipeline-plan.md) (The daily job,
  Safety rules, Work items).
- Objective: provide `scripts/daily_sync.sh` (cron-safe wrapper that fetches upstream,
  fast-forwards `master`, runs `sync.py` into an isolated `english` worktree, and commits/pushes
  one commit naming the upstream SHA when `--push` is passed) and `docs/fork-watchdog.yml` (a
  no-GPU GitHub Actions workflow for `TKontu/HowToCook-EN` that opens an issue if `english` lags
  upstream by >7 days).
- Scope / non-goals: `scripts/daily_sync.sh`, `docs/fork-watchdog.yml`, `tests/test_sync_job.py`,
  `TODO.md`. Installing the crontab entry and copying `fork-watchdog.yml` to `TKontu/HowToCook-EN`
  happen after `RUN-1` (first full translation + 20-recipe operator review).
- Acceptance: `bash -n scripts/daily_sync.sh` passes, offline tests in `tests/test_sync_job.py`
  pass (including end-to-end `--dry-run` on a real local git repo).
- Evidence / residuals: implemented on branch `feat/sync-2-daily-job` (`scripts/daily_sync.sh`,
  `docs/fork-watchdog.yml`, `tests/test_sync_job.py`). Offline unit tests pass (`python3 -m
  unittest discover -s tests`: 49 tests OK), including `bash -n` and end-to-end `--dry-run`
  worktree creation against a real local git repo. Residual: activating the devbox cron entry and
  installing `docs/fork-watchdog.yml` into `TKontu/HowToCook-EN` await `RUN-1` (first full
  translation + 20-recipe operator review).
