#!/usr/bin/env python3
"""Incremental upstream sync engine for HowToCook -> Format-1 English branch.

Tracks per-file state in state.json, preserves permanent recipe IDs across renames and edits,
uses update mode for changed recipes, enforces safety thresholds (>10% fail or >20 deletes abort
publish), keeps last-good files marked `stale` on per-file failure, and supports `--replay` over
upstream Git history.

Usage:
  python3 sync.py --repo /work/howtocook-en --out /tmp/english-branch --model qwen4-35b-a3b-iq4
  python3 sync.py --repo /work/howtocook-en --replay --since 2026-05-01 --until 2026-12-01
"""
import argparse
import fcntl
import hashlib
import json
import subprocess
import sys
from pathlib import Path

import build_recipe
import llm
import recipe_format

DEFAULT_MAX_FAIL_RATIO = 0.10
DEFAULT_MAX_DELETES = 20


class SyncLockedError(RuntimeError):
    """Raised when another sync.py process already holds the run lock."""


class RunLock:
    """Exclusive non-blocking flock guard so only one sync runs at a time."""

    def __init__(self, path: Path):
        self.path = path
        self._fp = None

    def __enter__(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._fp = open(self.path, "a+", encoding="utf-8")
        try:
            fcntl.flock(self._fp.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as e:
            self._fp.close()
            self._fp = None
            raise SyncLockedError(f"another sync run holds {self.path}") from e
        return self

    def __exit__(self, exc_type, exc, tb):
        if self._fp is not None:
            try:
                fcntl.flock(self._fp.fileno(), fcntl.LOCK_UN)
            finally:
                self._fp.close()
                self._fp = None
        return False


def file_sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def scan_dish_hashes(repo: Path) -> dict[str, str]:
    out = {}
    for f in sorted(repo.glob("dishes/**/*.md")):
        if "template" in f.parts or f.name.endswith(".en.md"):
            continue
        out[str(f.relative_to(repo))] = file_sha256(f)
    return out


def classify_changes(current_hashes: dict[str, str], state_files: dict[str, dict]) -> dict:
    """Classify current corpus paths against saved state.json entries."""
    unchanged, changed, retry = [], [], []
    missing_from_current = {}
    added_in_current = {}

    for path, h in sorted(current_hashes.items()):
        rec = state_files.get(path)
        if rec is None:
            added_in_current[path] = h
        elif rec.get("hash") != h:
            changed.append(path)
        elif rec.get("status") != "ok":
            retry.append(path)
        else:
            unchanged.append(path)

    for path, rec in sorted(state_files.items()):
        if path not in current_hashes:
            missing_from_current[path] = rec.get("hash", "")

    # Detect exact-content renames (disappeared path -> new path with identical hash)
    by_hash: dict[str, list[str]] = {}
    for old_path, old_h in missing_from_current.items():
        if old_h:
            by_hash.setdefault(old_h, []).append(old_path)

    renamed = []
    new_paths = []
    matched_old = set()
    for new_path, new_h in sorted(added_in_current.items()):
        cands = [p for p in by_hash.get(new_h, []) if p not in matched_old]
        if cands:
            old_path = cands[0]
            matched_old.add(old_path)
            renamed.append((old_path, new_path))
        else:
            new_paths.append(new_path)

    deleted = sorted(p for p in missing_from_current if p not in matched_old)
    return {
        "new": new_paths,
        "changed": changed,
        "renamed": renamed,
        "deleted": deleted,
        "retry": retry,
        "unchanged": unchanged,
    }


def check_safety(
    attempted: int,
    failed: int,
    deleted_count: int,
    max_fail_ratio: float = DEFAULT_MAX_FAIL_RATIO,
    max_deletes: int = DEFAULT_MAX_DELETES,
) -> tuple[bool, str]:
    """Enforce publish safety thresholds from docs/sync-pipeline-plan.md."""
    if deleted_count > max_deletes:
        return False, f"safety abort: {deleted_count} deletions exceed limit of {max_deletes}"
    if attempted > 0 and (failed / attempted) > max_fail_ratio:
        return False, f"safety abort: {failed}/{attempted} failures exceed {max_fail_ratio:.0%} limit"
    return True, ""


def git_show_file(repo: Path, commit: str, rel_path: str) -> str | None:
    if not commit or commit == "0" * 40:
        return None
    proc = subprocess.run(
        ["git", "-C", str(repo), "show", f"{commit}:{rel_path}"],
        capture_output=True, text=True, check=False,
    )
    return proc.stdout if proc.returncode == 0 else None


def write_index_with_state(out_root: Path, upstream_commit: str, state_files: dict[str, dict]) -> None:
    """Write index.json reflecting per-recipe `ok` / `stale` status from state.json."""
    status_by_id = {rec["id"]: rec.get("status", "ok") for rec in state_files.values() if rec.get("id")}
    recipes = []
    for path in sorted((out_root / "recipes").glob("*.json")):
        r = recipe_format.load(path)
        recipes.append({
            "id": r["id"],
            "name": r["name"],
            "category": r["category"],
            "status": status_by_id.get(r["id"], "ok"),
            "sha256": recipe_format.digest(path),
        })
    index = {
        "format": recipe_format.FORMAT,
        "upstream_commit": upstream_commit,
        "ingredients_sha256": recipe_format.digest(out_root / "ingredients.json"),
        "recipes": recipes,
    }
    (out_root / "index.json").write_text(
        json.dumps(index, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


def _git_tree_dishes(repo: Path, commit: str) -> dict[str, str]:
    proc = subprocess.run(
        ["git", "-C", str(repo), "-c", "core.quotepath=false", "ls-tree", "-r",
         "--format=%(objectname)\t%(path)", commit, "--", "dishes"],
        capture_output=True, text=True, check=True,
    )
    out = {}
    for line in proc.stdout.splitlines():
        if "\t" not in line:
            continue
        blob_sha, path = line.split("\t", 1)
        if not path.endswith(".md") or path.endswith(".en.md") or "/template/" in path or path.startswith("dishes/template/"):
            continue
        out[path] = blob_sha
    return out


def replay_history(repo: Path, since: str, until: str) -> list[dict]:
    """Replay upstream Git history over dishes/ using classify_changes() without mutating anything."""
    proc = subprocess.run(
        ["git", "-C", str(repo), "log", "--reverse", "--format=%H %cs %s",
         f"--since={since}", f"--until={until}", "--", "dishes"],
        capture_output=True, text=True, check=True,
    )
    commits = [line.split(" ", 2) for line in proc.stdout.splitlines() if line.strip()]
    state_files: dict[str, dict] = {}
    summary = []
    for i, parts in enumerate(commits):
        sha, date_s = parts[0], parts[1]
        subj = parts[2] if len(parts) > 2 else ""
        tree = _git_tree_dishes(repo, sha)
        if i == 0:
            # Seed baseline from first commit in window
            state_files = {p: {"id": p, "hash": h, "status": "ok"} for p, h in tree.items()}
            summary.append({"commit": sha[:7], "date": date_s, "baseline": len(tree), "subject": subj})
            continue
        plan = classify_changes(tree, state_files)
        # Apply transitions to simulated state
        for old_p, new_p in plan["renamed"]:
            rec = state_files.pop(old_p)
            state_files[new_p] = rec
        for p in plan["deleted"]:
            state_files.pop(p, None)
        for p in plan["new"] + plan["changed"]:
            prev_id = state_files.get(p, {}).get("id", p)
            state_files[p] = {"id": prev_id, "hash": tree[p], "status": "ok"}
        if any(plan[k] for k in ("new", "changed", "renamed", "deleted")):
            summary.append({
                "commit": sha[:7],
                "date": date_s,
                "new": len(plan["new"]),
                "changed": len(plan["changed"]),
                "renamed": len(plan["renamed"]),
                "deleted": len(plan["deleted"]),
                "subject": subj,
            })
    return summary


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", type=Path, required=True)
    ap.add_argument("--out", type=Path)
    ap.add_argument("--ingredients", type=Path, default=Path(__file__).resolve().parent / "ingredients.json")
    ap.add_argument("--corrections", type=Path, default=Path(__file__).resolve().parent / "corrections")
    ap.add_argument("--model", default="qwen4-35b-a3b-iq4")
    ap.add_argument("--host", default="")
    ap.add_argument("--env-file", type=Path, default=Path(__file__).resolve().parent / ".env")
    ap.add_argument("--lease-est", default="15m")
    ap.add_argument("--no-lease", action="store_true")
    ap.add_argument("--no-unload", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--max-deletes", type=int, default=DEFAULT_MAX_DELETES)
    ap.add_argument("--max-fail-ratio", type=float, default=DEFAULT_MAX_FAIL_RATIO)
    ap.add_argument("--replay", action="store_true")
    ap.add_argument("--since", default="2026-05-01")
    ap.add_argument("--until", default="2026-12-01")
    a = ap.parse_args(argv)

    if a.replay:
        rows = replay_history(a.repo, a.since, a.until)
        print(f"replayed {len(rows)} dish-touching commits ({a.since} .. {a.until}):")
        tot_new = tot_chg = tot_ren = tot_del = 0
        for r in rows:
            if "baseline" in r:
                print(f"  {r['date']} {r['commit']} BASELINE ({r['baseline']} dishes) {r['subject']}")
            else:
                tot_new += r["new"]; tot_chg += r["changed"]
                tot_ren += r["renamed"]; tot_del += r["deleted"]
                print(f"  {r['date']} {r['commit']} +{r['new']} ~{r['changed']} R{r['renamed']} -{r['deleted']}  {r['subject']}")
        print(f"totals: new={tot_new} changed={tot_chg} renamed={tot_ren} deleted={tot_del}")
        return

    if not a.out:
        ap.error("--out is required unless --replay is set")

    with RunLock(a.out / ".sync.lock"):
        commit = build_recipe.git_head_commit(a.repo)
        state_path = a.out / "state.json"
        state = json.loads(state_path.read_text(encoding="utf-8")) if state_path.exists() else {
            "format": recipe_format.FORMAT, "upstream_commit": "", "files": {}
        }
        prev_commit = state.get("upstream_commit", "")
        state_files = dict(state.get("files", {}))

        current_hashes = scan_dish_hashes(a.repo)
        plan = classify_changes(current_hashes, state_files)
        to_process = plan["new"] + plan["changed"] + plan["retry"]
        print(
            f"plan: new={len(plan['new'])} changed={len(plan['changed'])} "
            f"renamed={len(plan['renamed'])} deleted={len(plan['deleted'])} "
            f"retry={len(plan['retry'])} unchanged={len(plan['unchanged'])}"
        )

        if not (to_process or plan["renamed"] or plan["deleted"]):
            print("up to date; no GPU used")
            return

        if a.dry_run:
            return

        ok_del, del_reason = check_safety(0, 0, len(plan["deleted"]), a.max_fail_ratio, a.max_deletes)
        if not ok_del:
            print(del_reason, file=sys.stderr)
            sys.exit(2)

        ingredients = json.loads(a.ingredients.read_text(encoding="utf-8"))["ingredients"]
        (a.out / "recipes").mkdir(parents=True, exist_ok=True)

        # Apply renames immediately (preserving permanent id)
        for old_p, new_p in plan["renamed"]:
            rec = state_files.pop(old_p)
            state_files[new_p] = rec
            rid = rec["id"]
            jpath = a.out / "recipes" / f"{rid}.json"
            if jpath.exists():
                r_obj = recipe_format.load(jpath)
                r_obj["source"] = {"path": new_p, "commit": commit}
                jpath.write_text(json.dumps(r_obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

        attempted = failed = 0
        if to_process:
            host, api_key = llm.resolve_config(host=a.host, env_file=a.env_file)
            known_ids = {rec["id"] for rec in state_files.values() if rec.get("id")}
            with llm.GpuLease(
                a.model,
                estimate=a.lease_est,
                note=f"SYNC-1 {len(to_process)} recipes",
                enabled=not a.no_lease,
            ) as active_model:
                try:
                    for rel in to_process:
                        attempted += 1
                        src = a.repo / rel
                        raw_zh = src.read_text(encoding="utf-8")
                        meta = build_recipe.parse_source_meta(raw_zh, rel, commit)
                        prev_rec = state_files.get(rel)
                        existing_id = prev_rec["id"] if prev_rec else None
                        existing_recipe = None
                        old_zh = None
                        if existing_id and rel in plan["changed"]:
                            jpath = a.out / "recipes" / f"{existing_id}.json"
                            if jpath.exists():
                                existing_recipe = recipe_format.load(jpath)
                                old_zh = git_show_file(a.repo, prev_commit, rel)

                        recipe, problems = build_recipe.convert_recipe(
                            raw_zh, rel, commit, ingredients, active_model, host,
                            api_key=api_key, recipe_id=existing_id, known_ids=known_ids,
                            corrections_dir=a.corrections, old_zh=old_zh,
                            existing_recipe=existing_recipe,
                        )
                        if not problems:
                            rid = recipe["id"]
                            known_ids.add(rid)
                            jpath = a.out / "recipes" / f"{rid}.json"
                            jpath.write_text(json.dumps(recipe, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
                            (a.out / "recipes" / f"{rid}.md").write_text(
                                build_recipe.render_markdown(recipe), encoding="utf-8"
                            )
                            build_recipe.copy_recipe_images(src, meta, rid, a.out)
                            state_files[rel] = {
                                "id": rid,
                                "hash": current_hashes[rel],
                                "output_hash": recipe_format.digest(jpath),
                                "model": active_model,
                                "status": "ok",
                            }
                            print(f"OK    {rel} -> {rid}")
                        else:
                            failed += 1
                            print(f"FAIL  {rel}: {problems}", file=sys.stderr)
                            if prev_rec:
                                # Keep last good English file, mark stale
                                state_files[rel] = {**prev_rec, "status": "stale"}
                finally:
                    if not a.no_unload:
                        try:
                            unloaded = llm.unload_model(active_model, host, api_key=api_key)
                            if unloaded:
                                print(f"unloaded: {', '.join(unloaded)}")
                        except Exception as e:
                            print(f"warning: unload failed: {e}", file=sys.stderr)

        ok_safe, reason = check_safety(attempted, failed, len(plan["deleted"]), a.max_fail_ratio, a.max_deletes)
        if not ok_safe:
            print(reason, file=sys.stderr)
            sys.exit(2)

        # Apply deletions only after safety check passes
        for rel in plan["deleted"]:
            rec = state_files.pop(rel, None)
            if rec and rec.get("id"):
                rid = rec["id"]
                for ext in (".json", ".md"):
                    p = a.out / "recipes" / f"{rid}{ext}"
                    if p.exists():
                        p.unlink()

        (a.out / "ingredients.json").write_text(
            json.dumps({"format": recipe_format.FORMAT, "ingredients": ingredients}, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        write_index_with_state(a.out, commit, state_files)
        state_path.write_text(
            json.dumps({"format": recipe_format.FORMAT, "upstream_commit": commit, "files": state_files},
                       ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        check_problems = recipe_format.check(a.out)
        if check_problems:
            print("SYNC EXPORT CHECK FAILED:", check_problems, file=sys.stderr)
            sys.exit(1)
        print(f"sync ok: attempted={attempted} failed={failed} deleted={len(plan['deleted'])}")


if __name__ == "__main__":
    main()
