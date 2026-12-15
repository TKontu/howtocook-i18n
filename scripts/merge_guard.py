#!/usr/bin/env python3
"""Merge one reviewed PR only at its reviewed head, leaving operator-owned paths to the operator.

Optional helper: the core workflow never depends on it. Needs an authenticated `gh`.

    python3 scripts/merge_guard.py PR --head FULL_REVIEWED_SHA [--dry-run]

Use it when a planner merges under delegated authority (`[policy] merge_authority`), and make it
the only merge path by denying raw `gh pr merge` in your agent's permission settings. It merges
only when the PR is open, not a draft, mergeable, targets the default branch, still has exactly the
reviewed head and changes no operator-owned path. GitHub re-checks the head at merge time
(`--match-head-commit`), and the merge is confirmed by re-reading the PR. Review, the local gate
and whether a PR decides an operator-owned question are the planner's duties; this script cannot
see them.

Operator-owned paths: `.agent/config.toml`, `.claude/*` and this script always; then either
`[merge_guard] operator_paths` (glob patterns; a plain directory covers everything under it) or,
when that is unset, the `[project] architecture` and `decisions` records the config declares.
`[merge_guard] method` is `merge` (default), `squash` or `rebase`. A config that cannot be read
or a malformed `[merge_guard]` refuses every merge.

A CI check that concluded failed (failure, error, cancelled, timed out, action required) refuses,
and so does one still queued, pending or in progress, since the reviewed head is not yet proven
green; `[merge_guard] allow_pending = true` lets pending checks through. A PR with no CI at all
is not blocked.

Optional local-gate rule, `[merge_guard] require_result = true`: the round ledger (`.agent-runs/`,
written by scripts/round.py) must hold a result for exactly the reviewed head whose checks all
passed and whose joined commands contain every string in `[merge_guard] gate` (for example
`["pytest", "ruff check"]`). A records-only PR, one whose every changed file matches
`[merge_guard] record_paths` (for example `["todo.md", "docs/runs/*"]`), may instead pass on a
result stored for exactly that head by `scripts/round.py reconcile-result`, in any round.
"""

from __future__ import annotations

import argparse
import fnmatch
import importlib.util
import json
import re
import subprocess
import sys
import tomllib
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
ALWAYS = (".agent/config.toml", ".claude/*", "scripts/merge_guard.py")
METHODS = ("merge", "squash", "rebase")
LEDGER = ROOT / ".agent-runs"
FAILED_CI = {"FAILURE", "ERROR", "CANCELLED", "TIMED_OUT", "ACTION_REQUIRED", "STARTUP_FAILURE"}
PENDING_STATES = {"PENDING", "EXPECTED"}  # a commit status that has not reported yet
Run = Callable[[Sequence[str]], tuple[int, str]]


class GuardError(RuntimeError):
    """The policy or the PR could not be read; nothing was merged."""


@dataclass(frozen=True)
class Policy:
    branch: str
    method: str
    operator_paths: tuple[str, ...]
    require_result: bool = False
    allow_pending: bool = False
    gate: tuple[str, ...] = ()
    record_paths: tuple[str, ...] = ()


def _patterns(guard: dict[str, Any], key: str) -> tuple[str, ...]:
    value = guard.get(key, [])
    if not (isinstance(value, list) and all(isinstance(p, str) and p for p in value)):
        raise GuardError(f"[merge_guard] {key} must be a list of strings")
    return tuple(value)


def load_policy(root: Path = ROOT) -> Policy:
    path = root / ".agent" / "config.toml"
    try:
        config: dict[str, Any] = tomllib.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        config = {}
    except (OSError, tomllib.TOMLDecodeError) as exc:
        raise GuardError(f"cannot read {path}: {exc}") from exc
    project = config.get("project", {})
    guard = config.get("merge_guard", {})
    method = guard.get("method", "merge")
    if method not in METHODS:
        choices = ", ".join(METHODS)
        raise GuardError(f"[merge_guard] method must be one of {choices}, not {method!r}")
    configured = guard.get("operator_paths")
    if configured is None:
        extra = [str(project[k]) for k in ("architecture", "decisions") if project.get(k)]
    elif isinstance(configured, list) and all(isinstance(p, str) and p for p in configured):
        extra = list(configured)
    else:
        raise GuardError("[merge_guard] operator_paths must be a list of path patterns")
    require_result = guard.get("require_result", False)
    if not isinstance(require_result, bool):
        raise GuardError("[merge_guard] require_result must be true or false")
    allow_pending = guard.get("allow_pending", False)
    if not isinstance(allow_pending, bool):
        raise GuardError("[merge_guard] allow_pending must be true or false")
    return Policy(
        branch=str(project.get("default_branch", "main")),
        method=method,
        operator_paths=tuple(dict.fromkeys([*ALWAYS, *extra])),
        require_result=require_result,
        allow_pending=allow_pending,
        gate=_patterns(guard, "gate"),
        record_paths=_patterns(guard, "record_paths"),
    )


def owned(path: str, patterns: Iterable[str]) -> bool:
    """A glob match, or the path is a named directory or lies under one."""
    for pattern in patterns:
        bare = pattern.rstrip("/")
        if fnmatch.fnmatch(path, pattern) or path == bare or path.startswith(bare + "/"):
            return True
    return False


def _run(cmd: Sequence[str]) -> tuple[int, str]:
    try:
        done = subprocess.run(list(cmd), capture_output=True, text=True, timeout=120, cwd=ROOT)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return 1, str(exc)
    return done.returncode, (done.stdout + done.stderr).strip()


def view(pr: int, run: Run) -> dict[str, Any]:
    fields = "state,isDraft,mergeable,headRefOid,baseRefName,statusCheckRollup"
    rc, out = run(["gh", "pr", "view", str(pr), "--json", fields])
    if rc:
        raise GuardError(f"gh pr view {pr} failed: {out[:300]}")
    try:
        record = json.loads(out)
    except json.JSONDecodeError as exc:
        raise GuardError(f"gh pr view {pr} returned no JSON: {out[:300]}") from exc
    if not isinstance(record, dict):
        raise GuardError(f"gh pr view {pr} returned {type(record).__name__}, not an object")
    return record


def changed_files(pr: int, run: Run) -> list[str]:
    """Every changed path (`gh pr view --json files` may cap the list)."""
    rc, out = run(["gh", "pr", "diff", str(pr), "--name-only"])
    if rc:
        raise GuardError(f"gh pr diff {pr} --name-only failed: {out[:300]}")
    return [line.strip() for line in out.splitlines() if line.strip()]


def problems(record: dict[str, Any], files: Sequence[str], head: str, policy: Policy) -> list[str]:
    found = []
    if record.get("state") != "OPEN":
        found.append(f"state is {record.get('state')}, not OPEN")
    if record.get("isDraft"):
        found.append("PR is a draft")
    if record.get("mergeable") != "MERGEABLE":
        found.append(f"mergeable is {record.get('mergeable')}")
    if record.get("baseRefName") != policy.branch:
        found.append(f"base is {record.get('baseRefName')}, not {policy.branch}")
    if record.get("headRefOid") != head:
        found.append(f"head is {record.get('headRefOid')}, not the reviewed {head}")
    if mine := sorted(f for f in files if owned(f, policy.operator_paths)):
        found.append("operator-owned paths, leave to the operator: " + ", ".join(mine))
    return found


def ci_problems(record: dict[str, Any], allow_pending: bool = False) -> list[str]:
    """CI checks that failed, or (unless ``allow_pending``) have not finished; no CI is no problem."""
    found = []
    for entry in record.get("statusCheckRollup") or []:
        if entry.get("__typename") == "StatusContext" or "state" in entry:
            outcome, name = (entry.get("state") or "").upper(), entry.get("context")
            bad, pending = outcome in {"FAILURE", "ERROR"}, outcome in PENDING_STATES
        else:
            outcome, name = (entry.get("conclusion") or "").upper(), entry.get("name")
            status = (entry.get("status") or "").upper()
            bad = outcome in FAILED_CI
            pending = not outcome and status != "COMPLETED"
            outcome = outcome or status or "PENDING"
        if bad:
            found.append(f"CI check {name} concluded {outcome}")
        elif pending and not allow_pending:
            found.append(f"CI check {name} is {outcome}; merge once it has passed")
    return found


def _round_module() -> Any:
    spec = importlib.util.spec_from_file_location("round_ledger", ROOT / "scripts" / "round.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _ledger_results(ledger: Path) -> list[dict[str, Any]]:
    """Every result recorded in any round manifest under the ledger root."""
    ledger_io = _round_module()
    found = []
    for manifest_path in sorted(ledger.glob("*/round.json")):
        root = manifest_path.parent
        try:
            manifest = ledger_io.read(manifest_path)
            for assignment in (manifest.get("assignments") or {}).values():
                for relative in assignment.get("results") or []:
                    found.append(ledger_io.read(ledger_io.inside(root, relative)))
        except (OSError, ValueError, AttributeError, TypeError):
            continue
    return found


def result_gaps(result: dict[str, Any], gate: Sequence[str]) -> list[str]:
    checks = result.get("checks") or []
    gaps = [
        f"check {' '.join(c.get('command') or [])!r} is {c.get('status')}"
        for c in checks
        if c.get("status") != "passed"
    ]
    if not checks:
        gaps.append("no checks")
    text = " ".join(" ".join(" ".join(c.get("command") or []) for c in checks).split())
    return gaps + [f"missing {name}" for name in gate if name not in text]


def ledger_problems(head: str, ledger: Path, gate: Sequence[str]) -> list[str]:
    """A passing complete result at the exact head suffices, even if others at it did not pass."""
    at_head = [r for r in _ledger_results(ledger) if r.get("head_sha") == head]
    if not at_head:
        return [f"no local-gate result recorded in {ledger} for head {head}"]
    gaps = [result_gaps(result, gate) for result in at_head]
    if any(not gap for gap in gaps):
        return []
    return [f"no passing complete local-gate result at {head}: " + "; ".join(g) for g in gaps if g]


def records_only(files: Sequence[str], record_paths: Sequence[str]) -> bool:
    return bool(files) and bool(record_paths) and all(
        any(fnmatch.fnmatchcase(path, pattern) for pattern in record_paths) for path in files
    )


def reconcile_passes(head: str, ledger: Path, gate: Sequence[str]) -> bool:
    """A stored reconcile result for exactly this head, in any round, with a complete gate."""
    for path in sorted(ledger.glob(f"*/reconcile-{head[:12]}.json")):
        try:
            result = json.loads(path.read_text())
        except (OSError, ValueError):
            continue
        if isinstance(result, dict) and result.get("head_sha") == head:
            if not result_gaps(result, gate):
                return True
    return False


def guard(
    pr: int,
    head: str,
    *,
    run: Run = _run,
    policy: Policy | None = None,
    dry_run: bool = False,
    ledger: Path | None = None,
) -> int:
    if not re.fullmatch(r"[0-9a-f]{40}", head):
        print("refusing: --head must be the full 40-character reviewed SHA", file=sys.stderr)
        return 2
    try:
        policy = policy or load_policy()
        record, files = view(pr, run), changed_files(pr, run)
        found = problems(record, files, head, policy) + ci_problems(record, policy.allow_pending)
        if policy.require_result:
            ledger = ledger or LEDGER
            if not (
                records_only(files, policy.record_paths)
                and reconcile_passes(head, ledger, policy.gate)
            ):
                found += ledger_problems(head, ledger, policy.gate)
    except GuardError as exc:
        print(f"refusing PR #{pr}: {exc}", file=sys.stderr)
        return 1
    if found:
        for problem in found:
            print(f"refusing PR #{pr}: {problem}", file=sys.stderr)
        return 1
    if dry_run:
        print(f"PR #{pr} may be merged at {head} ({policy.method}); dry run, nothing merged")
        return 0
    rc, out = run(["gh", "pr", "merge", str(pr), f"--{policy.method}", "--match-head-commit", head])
    if rc:
        print(f"gh pr merge {pr} failed: {out[:300]}", file=sys.stderr)
        return 1
    try:
        state = view(pr, run).get("state")
    except GuardError as exc:
        print(f"PR #{pr}: merge sent but its state is unreadable ({exc}); check it", file=sys.stderr)
        return 1
    if state != "MERGED":
        print(f"PR #{pr} state is {state} after merge; not merged", file=sys.stderr)
        return 1
    print(f"merged PR #{pr} at reviewed head {head}")
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("pr", type=int)
    parser.add_argument("--head", required=True, help="full reviewed head SHA")
    parser.add_argument("--dry-run", action="store_true", help="check only; merge nothing")
    args = parser.parse_args(argv)
    return guard(args.pr, args.head, dry_run=args.dry_run)


if __name__ == "__main__":
    sys.exit(main())
