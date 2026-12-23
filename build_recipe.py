#!/usr/bin/env python3
"""Convert Chinese HowToCook recipes into checked Format-1 JSON + deterministic Markdown.

Usage:
  python3 build_recipe.py --repo /work/howtocook-en --out /tmp/howtocook-out --limit 5
"""
import argparse
import copy
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

import build_ingredients
import llm
import recipe_format

H1_RE = re.compile(r"^#\s+(.+?)\s*$", re.M)
DIFFICULTY_RE = re.compile(r"^预估烹饪难度：\s*(★+)", re.M)
CALORIES_RE = re.compile(r"^预估卡路里：\s*(\d+)\s*大卡", re.M)
IMG_RE = re.compile(r"!\[([^\]]*)\]\(([^)]+)\)")
CLOSING_EN = (
    "If you follow this guide and find any problems or steps that could be improved, "
    "please open an Issue or Pull Request."
)


def git_head_commit(repo: Path) -> str:
    proc = subprocess.run(
        ["git", "-C", str(repo), "rev-parse", "HEAD"],
        capture_output=True, text=True, check=False,
    )
    if proc.returncode == 0 and proc.stdout.strip():
        return proc.stdout.strip()
    return "0" * 40


def parse_source_meta(raw: str, rel_path: str, commit: str) -> dict:
    """Deterministically extract fixed metadata from the Chinese recipe markdown."""
    m_h1 = H1_RE.search(raw)
    name_zh = m_h1.group(1).strip() if m_h1 else Path(rel_path).stem
    if name_zh.endswith("的做法"):
        name_zh = name_zh[:-3].strip()

    parts = Path(rel_path).parts
    category = parts[1] if len(parts) >= 3 and parts[0] == "dishes" else "other"

    m_diff = DIFFICULTY_RE.search(raw)
    difficulty = len(m_diff.group(1)) if m_diff else None

    m_cal = CALORIES_RE.search(raw)
    calories_kcal = int(m_cal.group(1)) if m_cal else None

    images_src = []
    for alt, target in IMG_RE.findall(raw):
        images_src.append({"alt_zh": alt.strip(), "target": target.strip()})

    return {
        "name_zh": name_zh,
        "category": category,
        "difficulty": difficulty,
        "calories_kcal": calories_kcal,
        "images_src": images_src,
        "source": {"path": rel_path, "commit": commit},
    }


def _strip_json_obj(text: str) -> str:
    s = text.strip()
    if s.startswith("```"):
        lines = s.splitlines()
        if lines and lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]
        s = "\n".join(lines).strip()
    start = s.find("{")
    end = s.rfind("}")
    if start != -1 and end != -1 and end > start:
        return s[start:end + 1]
    return s


def _relevant_ingredients(raw: str, ingredients: dict, max_extra: int = 40) -> list[str]:
    """Select dictionary entries whose Chinese names appear in `raw`, plus common pantry staples."""
    matched = []
    rest = []
    for key, item in ingredients.items():
        zhs = item.get("names_zh", [])
        if any(zh and zh in raw for zh in zhs):
            matched.append(f"{key} => {item['name']} ({'/'.join(zhs[:4])})")
        elif len(rest) < max_extra:
            rest.append(f"{key} => {item['name']} ({'/'.join(zhs[:2])})")
    return matched + rest


def _build_system_prompt() -> str:
    return (
        "You convert a Chinese HowToCook recipe into structured English JSON (Format 1).\n"
        "Return ONLY one valid JSON object with these keys:\n"
        "  name: string (English dish name, e.g. 'Clear Daikon Soup', NO 'How to Make' prefix)\n"
        "  description: string (natural English summary from the recipe intro)\n"
        "  yield: {\"portions\": 1, \"people\": integer or null}\n"
        "  ingredients: array of objects:\n"
        "    {\"key\": \"<kebab-case key from dictionary>\", \"name\": \"<exact English name from dictionary>\", "
        "\"name_zh\": \"<Chinese name>\", \"text\": \"<readable English amount+item>\", "
        "\"source_text\": \"<EXACT verbatim Chinese line from ## 计算 or ## 必备原料和工具>\", "
        "\"amount\": number or null, \"amount_max\": number or null, \"unit\": \"g\"|\"ml\"|\"piece\"|string|null, "
        "\"per\": \"<other ingredient key in this recipe>\" or null, \"round\": \"up\" or null, "
        "\"optional\": boolean, \"note\": string or null, "
        "\"also\": [{\"amount\": number, \"unit\": string}], "
        "\"alternatives\": [{\"key\": str, \"name\": str, \"name_zh\": str, \"amount\": number|null, \"amount_max\": number|null, \"unit\": str|null}]}\n"
        "  equipment: array of English strings (tools/appliances)\n"
        "  steps: array of {\"number\": 1..N, \"text\": string, \"details\": [string], "
        "\"timer_min_s\": int|null, \"timer_max_s\": int|null, "
        "\"recipes\": [{\"id\": null, \"name\": string, \"source_path\": string}]}\n"
        "  notes: array of English strings (from ## 附加内容, excluding the Issue/PR footer)\n"
        "  images: array of {\"path\": string, \"alt\": string}\n"
        "STRICT RULES:\n"
        "1. NEVER guess numbers: EVERY number in amount, amount_max, and also[].amount MUST literally appear in source_text "
        "(fractions like 1/4 may be 0.25). If source_text has no exact number (e.g. 适量), set amount: null.\n"
        "2. Prefer g/ml as primary unit when both g/ml and piece/bowl appear; put the other unit in also[].\n"
        "3. ZERO Chinese characters in any English field (name, description, text, unit, note, equipment, steps[].text/details, notes, images[].alt).\n"
        "4. Preserve every numbered step in exact order 1, 2, 3...; set timer_min_s/timer_max_s in seconds ONLY when a step states a time.\n"
        "5. Use keys from the provided ingredient dictionary whenever a matching ingredient exists.\n"
        "6. Output ONLY valid JSON, no markdown fences or commentary."
    )


def _normalize_ingredient_line(line: dict, ingredients: dict, zh_map: dict[str, str], allow_register: bool) -> dict:
    """Resolve key against ingredients.json and force canonical English name."""
    out = dict(line)
    key = build_ingredients.slugify(str(out.get("key", "")))
    name_zh = str(out.get("name_zh", "")).strip()

    if key not in ingredients and name_zh:
        mapped = zh_map.get(name_zh.casefold())
        if mapped:
            key = mapped

    if key not in ingredients and allow_register and key and recipe_format.KEY.match(key):
        cand_name = str(out.get("name", "")).strip()
        if cand_name and not recipe_format.HAN.search(cand_name):
            merged, _ = build_ingredients.merge_proposals(
                ingredients,
                [{"zh": name_zh or key, "key": key, "name": cand_name, "other_names": []}],
            )
            ingredients.clear()
            ingredients.update(merged)
            zh_map.clear()
            zh_map.update(build_ingredients.known_zh_map(ingredients))
            # If merge attached it under another existing key by name match, find it
            if key not in ingredients and name_zh:
                key = zh_map.get(name_zh.casefold(), key)

    out["key"] = key
    if key in ingredients:
        out["name"] = ingredients[key]["name"]
    return out


def postprocess_recipe(
    draft: dict,
    meta: dict,
    ingredients: dict,
    recipe_id: str | None = None,
    known_ids: set[str] | None = None,
    allow_register_ingredients: bool = True,
) -> dict:
    """Apply deterministic fields, canonical ingredient names, and schema defaults."""
    known_ids = known_ids or set()
    zh_map = build_ingredients.known_zh_map(ingredients)

    name = str(draft.get("name", "")).strip()
    if name.lower().startswith("how to make "):
        name = name[12:].strip()

    rid = recipe_id or build_ingredients.slugify(name) or build_ingredients.slugify(Path(meta["source"]["path"]).stem) or "recipe"

    raw_ings = draft.get("ingredients") or []
    clean_ings = []
    for item in raw_ings:
        if not isinstance(item, dict):
            continue
        ing = _normalize_ingredient_line(item, ingredients, zh_map, allow_register_ingredients)
        ing["name_zh"] = str(ing.get("name_zh") or "").strip()
        ing["text"] = str(ing.get("text") or ing.get("name") or "").strip()
        ing["source_text"] = str(ing.get("source_text") or ing["name_zh"] or "").strip()
        ing.setdefault("amount", None)
        ing.setdefault("amount_max", None)
        ing.setdefault("unit", None)
        ing.setdefault("per", None)
        ing.setdefault("round", None)
        ing["optional"] = bool(ing.get("optional", False))
        ing.setdefault("note", None)
        ing["also"] = [
            {"amount": a.get("amount"), "unit": a.get("unit")}
            for a in (ing.get("also") or [])
            if isinstance(a, dict) and a.get("amount") is not None and a.get("unit")
        ]
        clean_alts = []
        for alt in (ing.get("alternatives") or []):
            if not isinstance(alt, dict):
                continue
            a_norm = _normalize_ingredient_line(alt, ingredients, zh_map, allow_register_ingredients)
            clean_alts.append({
                "key": a_norm["key"],
                "name": a_norm.get("name", ""),
                "name_zh": a_norm.get("name_zh", ""),
                "amount": a_norm.get("amount"),
                "amount_max": a_norm.get("amount_max"),
                "unit": a_norm.get("unit"),
            })
        ing["alternatives"] = clean_alts
        clean_ings.append(ing)

    used_keys = {i["key"] for i in clean_ings}
    for ing in clean_ings:
        if ing.get("per") and ing["per"] not in used_keys:
            ing["per"] = None

    clean_steps = []
    for idx, st in enumerate(draft.get("steps") or [], 1):
        if not isinstance(st, dict):
            continue
        refs = []
        for ref in (st.get("recipes") or []):
            if not isinstance(ref, dict):
                continue
            ref_id = ref.get("id")
            if ref_id is not None and ref_id not in known_ids:
                ref_id = None
            refs.append({
                "id": ref_id,
                "name": str(ref.get("name", "")).strip(),
                "source_path": str(ref.get("source_path", "")).strip(),
            })
        clean_steps.append({
            "number": idx,
            "text": str(st.get("text", "")).strip(),
            "details": [str(d).strip() for d in (st.get("details") or []) if str(d).strip()],
            "timer_min_s": st.get("timer_min_s"),
            "timer_max_s": st.get("timer_max_s"),
            "recipes": refs,
        })

    # Map source images to ASCII-safe images/<rid>/1.<ext>, 2.<ext>, ...
    draft_imgs = draft.get("images") or []
    clean_imgs = []
    for i, src_img in enumerate(meta.get("images_src") or [], 1):
        ext = Path(src_img["target"]).suffix.lower() or ".png"
        if not re.match(r"^\.[a-z0-9]{1,5}$", ext):
            ext = ".png"
        alt = ""
        if i - 1 < len(draft_imgs) and isinstance(draft_imgs[i - 1], dict):
            alt = str(draft_imgs[i - 1].get("alt", "")).strip()
        if not alt or recipe_format.HAN.search(alt):
            alt = name
        clean_imgs.append({"path": f"images/{rid}/{i}{ext}", "alt": alt})

    yld = draft.get("yield") if isinstance(draft.get("yield"), dict) else {}
    portions = yld.get("portions") if isinstance(yld.get("portions"), (int, float)) else 1
    people = yld.get("people") if isinstance(yld.get("people"), int) else None

    return {
        "format": recipe_format.FORMAT,
        "id": rid,
        "name": name,
        "name_zh": meta["name_zh"],
        "category": meta["category"],
        "description": str(draft.get("description", "")).strip(),
        "difficulty": meta["difficulty"],
        "calories_kcal": meta["calories_kcal"],
        "yield": {"portions": portions, "people": people},
        "ingredients": clean_ings,
        "equipment": [str(e).strip() for e in (draft.get("equipment") or []) if str(e).strip()],
        "steps": clean_steps,
        "notes": [str(n).strip() for n in (draft.get("notes") or []) if str(n).strip()],
        "images": clean_imgs,
        "source": dict(meta["source"]),
    }


def _deep_merge(base: dict, patch: dict) -> dict:
    out = copy.deepcopy(base)
    for k, v in patch.items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _deep_merge(out[k], v)
        else:
            out[k] = copy.deepcopy(v)
    return out


def apply_corrections(recipe: dict, corrections_dir: Path | None) -> dict:
    """Reapply manual corrections/<id>.json overlay if it exists."""
    if not corrections_dir:
        return recipe
    cfile = corrections_dir / f"{recipe['id']}.json"
    if not cfile.exists():
        return recipe
    patch = json.loads(cfile.read_text(encoding="utf-8"))
    return _deep_merge(recipe, patch) if isinstance(patch, dict) else recipe


def convert_recipe(
    raw_zh: str,
    rel_path: str,
    commit: str,
    ingredients: dict,
    model: str,
    host: str,
    api_key: str = "",
    recipe_id: str | None = None,
    known_ids: set[str] | None = None,
    corrections_dir: Path | None = None,
    old_zh: str | None = None,
    existing_recipe: dict | None = None,
    max_retries: int = 1,
    chat_fn=None,
) -> tuple[dict, list[str]]:
    """Convert one Chinese recipe to checked Format-1 JSON with bounded validation retry."""
    call = chat_fn or llm.call_chat
    meta = parse_source_meta(raw_zh, rel_path, commit)
    system = _build_system_prompt()
    rel_dict = "\n".join(_relevant_ingredients(raw_zh, ingredients))

    if old_zh and existing_recipe:
        user_prompt = (
            "UPDATE MODE: The Chinese recipe changed slightly. Keep existing English wording "
            "unchanged wherever the Chinese meaning did not change; update only affected fields.\n\n"
            f"Ingredient dictionary (key => name):\n{rel_dict}\n\n"
            f"Previous Chinese:\n{old_zh}\n\n"
            f"Current English JSON:\n{json.dumps(existing_recipe, ensure_ascii=False)}\n\n"
            f"New Chinese:\n{raw_zh}"
        )
    else:
        user_prompt = (
            f"Ingredient dictionary (key => name):\n{rel_dict}\n\n"
            f"Chinese recipe ({rel_path}):\n{raw_zh}"
        )

    last_recipe: dict = {}
    problems: list[str] = ["no output"]
    prompt = user_prompt

    for attempt in range(max_retries + 1):
        raw_out = call(system, prompt, model=model, host=host, api_key=api_key)
        try:
            draft = json.loads(_strip_json_obj(raw_out))
        except json.JSONDecodeError as e:
            problems = [f"invalid JSON from model: {e}"]
            prompt = f"{user_prompt}\n\nPrevious output was invalid JSON ({e}). Return ONLY valid JSON."
            continue

        recipe = postprocess_recipe(
            draft,
            meta,
            ingredients,
            recipe_id=recipe_id or (existing_recipe["id"] if existing_recipe else None),
            known_ids=known_ids,
        )
        recipe = apply_corrections(recipe, corrections_dir)
        problems = recipe_format.check_recipe(recipe, ingredients, known_ids or set())
        last_recipe = recipe
        if not problems:
            return recipe, []

        prompt = (
            f"{user_prompt}\n\n"
            f"Your previous JSON failed validation with these errors:\n"
            + "\n".join(f"- {p}" for p in problems)
            + "\nFix ALL of these errors and return ONLY the corrected JSON object."
        )

    return last_recipe, problems


def render_markdown(recipe: dict) -> str:
    """Deterministically render a Format-1 recipe JSON into canonical English Markdown."""
    lines = [f"# How to Make {recipe['name']}", ""]
    if recipe.get("description"):
        lines += [recipe["description"], ""]
    if recipe.get("difficulty"):
        lines += [f"Estimated difficulty: {'★' * int(recipe['difficulty'])}", ""]
    if recipe.get("calories_kcal") is not None:
        lines += [f"Estimated calories: {recipe['calories_kcal']} kcal", ""]

    lines += ["## Required Ingredients and Tools", ""]
    for item in recipe.get("ingredients", []):
        lines.append(f"- {item['name']}")
    for eq in recipe.get("equipment", []):
        lines.append(f"- {eq}")
    lines.append("")

    lines += ["## Portions", ""]
    yld = recipe.get("yield") or {}
    if yld.get("people"):
        lines += [f"Per portion (serves {yld['people']}):", ""]
    for item in recipe.get("ingredients", []):
        lines.append(f"- {item['text']}")
    lines.append("")

    lines += ["## Steps", ""]
    for st in recipe.get("steps", []):
        lines.append(f"{st['number']}. {st['text']}")
        for d in st.get("details", []):
            lines.append(f"   - {d}")
    lines.append("")

    lines += ["## Additional Notes", ""]
    for note in recipe.get("notes", []):
        lines.append(f"- {note}")
    if recipe.get("notes"):
        lines.append("")
    for img in recipe.get("images", []):
        lines.append(f"![{img['alt']}](../{img['path']})")
    if recipe.get("images"):
        lines.append("")
    lines += [CLOSING_EN, ""]
    return "\n".join(lines)


def copy_recipe_images(src_md: Path, meta: dict, recipe_id: str, out_root: Path) -> None:
    """Copy non-LFS-pointer local images referenced by `src_md` into `out_root/images/<id>/1.<ext>`."""
    for i, src_img in enumerate(meta.get("images_src") or [], 1):
        target = src_img["target"]
        if target.startswith(("http://", "https://")):
            continue
        src_path = (src_md.parent / target).resolve()
        if not src_path.is_file():
            continue
        # Skip Git LFS pointer stubs
        head = src_path.read_bytes()[:40]
        if head.startswith(b"version https://git-lfs.github.com/"):
            continue
        ext = src_path.suffix.lower() or ".png"
        if not re.match(r"^\.[a-z0-9]{1,5}$", ext):
            ext = ".png"
        dest = out_root / "images" / recipe_id / f"{i}{ext}"
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src_path, dest)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--ingredients", type=Path, default=Path(__file__).resolve().parent / "ingredients.json")
    ap.add_argument("--corrections", type=Path, default=Path(__file__).resolve().parent / "corrections")
    ap.add_argument("--model", default="qwen4-35b-a3b-iq4")
    ap.add_argument("--host", default="")
    ap.add_argument("--env-file", type=Path, default=Path(__file__).resolve().parent / ".env")
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--lease-est", default="10m")
    ap.add_argument("--no-lease", action="store_true")
    ap.add_argument("--no-unload", action="store_true")
    a = ap.parse_args(argv)

    commit = git_head_commit(a.repo)
    ingredients = json.loads(a.ingredients.read_text(encoding="utf-8"))["ingredients"]
    files = sorted(
        f for f in a.repo.glob("dishes/**/*.md")
        if "template" not in f.parts and not f.name.endswith(".en.md")
    )
    if a.limit:
        files = files[:a.limit]

    host, api_key = llm.resolve_config(host=a.host, env_file=a.env_file)
    (a.out / "recipes").mkdir(parents=True, exist_ok=True)

    ok_count = fail_count = 0
    with llm.GpuLease(
        a.model,
        estimate=a.lease_est,
        note=f"OUT-1 export {len(files)} recipes",
        enabled=not a.no_lease,
    ) as active_model:
        try:
            for idx, src in enumerate(files, 1):
                rel = str(src.relative_to(a.repo))
                raw = src.read_text(encoding="utf-8")
                meta = parse_source_meta(raw, rel, commit)
                recipe, problems = convert_recipe(
                    raw, rel, commit, ingredients, active_model, host,
                    api_key=api_key, corrections_dir=a.corrections,
                )
                if not problems:
                    rid = recipe["id"]
                    (a.out / "recipes" / f"{rid}.json").write_text(
                        json.dumps(recipe, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
                    )
                    (a.out / "recipes" / f"{rid}.md").write_text(
                        render_markdown(recipe), encoding="utf-8"
                    )
                    copy_recipe_images(src, meta, rid, a.out)
                    ok_count += 1
                    print(f"[{idx}/{len(files)}] OK   {rel} -> {rid}")
                else:
                    fail_count += 1
                    print(f"[{idx}/{len(files)}] FAIL {rel}: {problems}", file=sys.stderr)
        finally:
            if not a.no_unload:
                try:
                    unloaded = llm.unload_model(active_model, host, api_key=api_key)
                    if unloaded:
                        print(f"unloaded: {', '.join(unloaded)}")
                except Exception as e:
                    print(f"warning: unload failed: {e}", file=sys.stderr)

    (a.out / "ingredients.json").write_text(
        json.dumps({"format": recipe_format.FORMAT, "ingredients": ingredients}, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    if ok_count:
        recipe_format.write_index(a.out)
        check_problems = recipe_format.check(a.out)
        if check_problems:
            print("EXPORT CHECK FAILED:", check_problems, file=sys.stderr)
            sys.exit(1)
    print(f"done: ok={ok_count} fail={fail_count} out={a.out}")


if __name__ == "__main__":
    main()
