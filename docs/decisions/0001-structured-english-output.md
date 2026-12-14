# 0001: Publish structured English recipes on a generated branch

Status: **accepted** by the operator, 2026-12-14 (proposed 2026-12-13).

**Decision.** Publish JSON and Markdown with stable English ids on a generated `english` branch of
`TKontu/HowToCook-EN`, and keep `master` an exact copy of upstream. Files that pass every check are
published without a person approving each run.

**Why.** The purpose is now recipes other projects can import, first Kyokki. Kyokki needs separate
ingredients, amounts and steps, and a permanent key per ingredient so that names can change. Upstream's index and lint scripts
would also pick up English files placed beside the Chinese ones.

**Replaces** in ARCHITECTURE.md: sibling `*.en.md` files and Chinese filenames (§2), the link rewrite
(§4 stage 9), and the critic and back-translation passes as required stages (§4 stages 4-5). ARCHITECTURE.md
is updated to match.

**Details:** [the plan](../sync-pipeline-plan.md).
