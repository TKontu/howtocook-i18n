#!/usr/bin/env python3
"""Build and validate the permanent Format-1 ingredient dictionary (ingredients.json).

Scans HowToCook dishes/**/*.md, seeds from an existing dictionary (e.g. docs/format-1/ingredients.json),
uses local llama-swap under a gq lease in bounded batches to propose keys/names/synonyms for unknown
Chinese ingredient names, enforces zero collisions via recipe_format.check_ingredients(), and writes
ingredients.json plus a top-N review table.

Usage:
  python3 build_ingredients.py --repo /work/howtocook-en --model qwen4-35b-a3b-iq4
  python3 build_ingredients.py --repo /work/howtocook-en --dry-run
"""
import argparse
import copy
import json
import re
import sys
from collections import Counter
from pathlib import Path

import llm
import recipe_format

SEC_RE = re.compile(r"^##\s+(.+)$", re.M)
MD_LINK_RE = re.compile(r"!?\[([^\]]*)\]\([^)]*\)")
PARENS_RE = re.compile(r"[（(][^）)]*[）)]")
AMT_TAIL_RE = re.compile(r"\s*[:：=]?\s*\d+(?:\.\d+)?(?:\s*[-~～]\s*\d+(?:\.\d+)?)?\s*[a-zA-Z克斤两毫升个根颗瓣片块勺把碗瓶盖滴袋包盒罐根]*\s*$")
SLUG_NON_ALNUM = re.compile(r"[^a-z0-9]+")
SPLIT_RE = re.compile(r"[、，,/]+")


def clean_ingredient_token(raw: str) -> list[str]:
    """Strip markdown formatting, parenthetical notes, and trailing quantities; split simple lists."""
    s = MD_LINK_RE.sub(r"\1", raw)
    s = s.replace("**", "").replace("__", "").replace("`", "")
    s = PARENS_RE.sub("", s)
    s = s.strip(" \t-•*·。.;；:：")
    if not s:
        return []
    parts = [p.strip() for p in SPLIT_RE.split(s)] if len(s) <= 24 else [s]
    out = []
    for p in parts:
        p = AMT_TAIL_RE.sub("", p).strip(" \t-•*·。.;；:：")
        if p and len(p) <= 30 and recipe_format.HAN.search(p):
            out.append(p)
    return out


def extract_raw_ingredients(repo: Path) -> Counter:
    """Scan dishes/**/*.md and count cleaned Chinese tokens from 必备原料和工具."""
    counts: Counter = Counter()
    files = sorted(
        f for f in repo.glob("dishes/**/*.md")
        if "template" not in f.parts and not f.name.endswith(".en.md")
    )
    for f in files:
        text = f.read_text(encoding="utf-8", errors="replace")
        parts = SEC_RE.split(text)
        for i in range(1, len(parts), 2):
            if "必备原料" not in parts[i]:
                continue
            body = parts[i + 1] if i + 1 < len(parts) else ""
            for line in body.splitlines():
                s = line.strip()
                if s.startswith(("-", "*", "+")):
                    for tok in clean_ingredient_token(s[1:].strip()):
                        counts[tok] += 1
    return counts


def slugify(text: str) -> str:
    return SLUG_NON_ALNUM.sub("-", text.strip().lower()).strip("-")


def known_zh_map(ingredients: dict) -> dict[str, str]:
    mapping: dict[str, str] = {}
    for key, item in ingredients.items():
        for zh in item.get("names_zh", []):
            mapping[zh.casefold()] = key
    return mapping


def _strip_json_fences(text: str) -> str:
    s = text.strip()
    if s.startswith("```"):
        lines = s.splitlines()
        if lines and lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]
        s = "\n".join(lines).strip()
    start = s.find("[")
    end = s.rfind("]")
    if start != -1 and end != -1 and end > start:
        return s[start:end + 1]
    return s


def propose_batch(
    items: list[tuple[str, int]],
    existing: dict,
    model: str,
    host: str,
    api_key: str = "",
    chat_fn=None,
) -> list[dict]:
    """Ask the LLM to classify a batch of Chinese tokens into ingredient keys or skip tools."""
    call = chat_fn or llm.call_chat
    existing_sample = ", ".join(
        f"{k} ({v['name']}: {'/'.join(v['names_zh'][:3])})"
        for k, v in list(existing.items())[:120]
    )
    system = (
        "You are building a permanent English culinary ingredient dictionary for Chinese recipes.\n"
        "For each input Chinese item, return ONE JSON object in a JSON array:\n"
        "- If it is kitchen equipment/tools (pot, pan, knife, bowl, steamer, oven, foil, chopsticks, etc.) "
        "or not a food ingredient: {\"zh\": \"<input>\", \"skip\": true}\n"
        "- If it is the EXACT SAME ingredient as an existing key (e.g. 食盐 = salt, 番茄 = tomato, "
        "白砂糖 = white-sugar), NEVER a substitute: {\"zh\": \"<input>\", \"key\": \"<existing-key>\"}\n"
        "- Otherwise create a new entry: "
        "{\"zh\": \"<input>\", \"key\": \"<kebab-case-english-slug>\", \"name\": \"<lowercase English name>\", "
        "\"other_names\": [\"<optional synonyms>\"]}\n"
        "Rules:\n"
        "- NEVER include Chinese characters in key, name, or other_names.\n"
        "- Keep names concise, natural American English (e.g. 'light soy sauce', 'fresh ginger', 'scallion').\n"
        "- Output ONLY a valid JSON array, no commentary."
    )
    lines = "\n".join(f"- {zh} (used {cnt}x)" for zh, cnt in items)
    user = f"Existing keys (reuse when exact same ingredient):\n{existing_sample}\n\nItems to classify:\n{lines}"
    raw = call(system, user, model=model, host=host, api_key=api_key)
    data = json.loads(_strip_json_fences(raw))
    return data if isinstance(data, list) else []


def merge_proposals(seed: dict, proposals: list[dict]) -> tuple[dict, list[str]]:
    """Deterministically merge proposals into seed while guaranteeing zero checker violations."""
    ingredients = copy.deepcopy(seed)
    skipped: list[str] = []

    # Build live ownership index across name, other_names, and names_zh (casefolded)
    owner: dict[str, str] = {}
    for key, item in ingredients.items():
        for n in [item["name"], *item.get("other_names", []), *item.get("names_zh", [])]:
            owner[n.casefold()] = key

    for p in proposals:
        if not isinstance(p, dict):
            continue
        zh = str(p.get("zh", "")).strip()
        if not zh:
            continue
        if p.get("skip"):
            skipped.append(zh)
            continue
        if zh.casefold() in owner:
            continue

        raw_key = str(p.get("key", "")).strip()
        key = slugify(raw_key)
        raw_name = str(p.get("name", "")).strip()
        raw_others = p.get("other_names") or []

        # Case 1: maps directly to an existing key
        if key and key in ingredients:
            if zh not in ingredients[key]["names_zh"]:
                ingredients[key]["names_zh"].append(zh)
                owner[zh.casefold()] = key
            continue

        # Case 2: proposed primary name already belongs to an existing key -> attach zh there
        if raw_name and raw_name.casefold() in owner:
            target = owner[raw_name.casefold()]
            if zh not in ingredients[target]["names_zh"]:
                ingredients[target]["names_zh"].append(zh)
                owner[zh.casefold()] = target
            continue

        # Case 3: new ingredient entry
        if not key or not recipe_format.KEY.match(key):
            continue
        if not raw_name or recipe_format.HAN.search(raw_name):
            continue

        clean_others = []
        for o in raw_others:
            os_ = str(o).strip()
            if not os_ or recipe_format.HAN.search(os_):
                continue
            cf = os_.casefold()
            if cf == raw_name.casefold() or cf in owner or cf in {x.casefold() for x in clean_others}:
                continue
            clean_others.append(os_)

        ingredients[key] = {
            "name": raw_name,
            "other_names": clean_others,
            "names_zh": [zh],
        }
        owner[raw_name.casefold()] = key
        owner[zh.casefold()] = key
        for o in clean_others:
            owner[o.casefold()] = key

    return ingredients, skipped


def write_review_doc(ingredients: dict, counts: Counter, out_path: Path, top_n: int = 100) -> None:
    """Write a Markdown table of the top-N ingredients by corpus frequency for human review."""
    rows = []
    for key, item in ingredients.items():
        freq = sum(counts.get(zh, 0) for zh in item.get("names_zh", []))
        rows.append((freq, key, item))
    rows.sort(key=lambda r: (-r[0], r[1]))

    lines = [
        "# Ingredient Dictionary Review (Top {})".format(min(top_n, len(rows))),
        "",
        f"Total canonical keys: **{len(ingredients)}**. Sorted by corpus frequency.",
        "",
        "| Freq | Key | Preferred English | Other English | Chinese names |",
        "| ---: | --- | --- | --- | --- |",
    ]
    for freq, key, item in rows[:top_n]:
        others = ", ".join(item.get("other_names", []))
        zhs = ", ".join(item.get("names_zh", []))
        lines.append(f"| {freq} | `{key}` | {item['name']} | {others} | {zhs} |")
    lines.append("")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text("\n".join(lines), encoding="utf-8")


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", type=Path, required=True)
    ap.add_argument("--seed", type=Path, default=Path(__file__).resolve().parent / "docs" / "format-1" / "ingredients.json")
    ap.add_argument("--out", type=Path, default=Path(__file__).resolve().parent / "ingredients.json")
    ap.add_argument("--review", type=Path, default=Path(__file__).resolve().parent / "docs" / "ingredients-review.md")
    ap.add_argument("--model", default="qwen4-35b-a3b-iq4")
    ap.add_argument("--host", default="")
    ap.add_argument("--env-file", type=Path, default=Path(__file__).resolve().parent / ".env")
    ap.add_argument("--batch-size", type=int, default=45)
    ap.add_argument("--min-count", type=int, default=1)
    ap.add_argument("--lease-est", default="10m")
    ap.add_argument("--no-lease", action="store_true")
    ap.add_argument("--no-unload", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args(argv)

    counts = extract_raw_ingredients(a.repo)
    base_path = a.out if a.out.exists() else a.seed
    ingredients = json.loads(base_path.read_text(encoding="utf-8"))["ingredients"] if base_path.exists() else {}
    known = known_zh_map(ingredients)

    unknown = [(zh, cnt) for zh, cnt in counts.most_common() if cnt >= a.min_count and zh.casefold() not in known]
    print(f"corpus tokens={len(counts)} known={len(known)} unknown={len(unknown)} (min_count={a.min_count})")

    if unknown and not a.dry_run:
        host, api_key = llm.resolve_config(host=a.host, env_file=a.env_file)
        batches = [unknown[i:i + a.batch_size] for i in range(0, len(unknown), a.batch_size)]
        with llm.GpuLease(
            a.model,
            estimate=a.lease_est,
            note=f"ING-1 {len(unknown)} tokens ({len(batches)} batches)",
            enabled=not a.no_lease,
        ) as active_model:
            try:
                total_skipped = 0
                for idx, batch in enumerate(batches, 1):
                    try:
                        proposals = propose_batch(batch, ingredients, active_model, host, api_key=api_key)
                        ingredients, skipped = merge_proposals(ingredients, proposals)
                        total_skipped += len(skipped)
                        print(f"[{idx}/{len(batches)}] keys={len(ingredients)} skipped_tools={total_skipped}")
                    except Exception as e:
                        print(f"[{idx}/{len(batches)}] WARN batch failed: {e}", file=sys.stderr)
                    # Save incrementally so interrupted runs are resumable
                    a.out.write_text(
                        json.dumps({"format": recipe_format.FORMAT, "ingredients": ingredients}, ensure_ascii=False, indent=2) + "\n",
                        encoding="utf-8",
                    )
            finally:
                if not a.no_unload:
                    try:
                        unloaded = llm.unload_model(active_model, host, api_key=api_key)
                        if unloaded:
                            print(f"unloaded: {', '.join(unloaded)}")
                    except Exception as e:
                        print(f"warning: unload failed: {e}", file=sys.stderr)

    problems = recipe_format.check_ingredients(ingredients)
    if problems:
        print("VALIDATION ERRORS:", file=sys.stderr)
        for p in problems:
            print("  -", p, file=sys.stderr)
        sys.exit(1)

    a.out.write_text(
        json.dumps({"format": recipe_format.FORMAT, "ingredients": ingredients}, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    if a.review:
        write_review_doc(ingredients, counts, a.review)
    print(f"ok: wrote {len(ingredients)} ingredients to {a.out}")


if __name__ == "__main__":
    main()
