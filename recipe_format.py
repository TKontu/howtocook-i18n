#!/usr/bin/env python3
"""Check an export in recipe format 1 (docs/format-1/README.md), or write its index.

  python3 recipe_format.py docs/format-1                 # check
  python3 recipe_format.py docs/format-1 --write-index   # rebuild index.json, then check
"""
import argparse, hashlib, json, re, sys
from fractions import Fraction
from pathlib import Path

FORMAT = 1
HAN = re.compile(r'[㐀-䶿一-鿿]')
KEY = re.compile(r'^[a-z0-9]+(-[a-z0-9]+)*$')
CHINESE_FIELDS = {"name_zh", "names_zh", "source_text", "source", "source_path"}
RECIPE_FIELDS = {"format", "id", "name", "name_zh", "category", "description", "difficulty",
                 "calories_kcal", "yield", "ingredients", "equipment", "steps", "notes",
                 "images", "source"}


def load(path):
    return json.loads(path.read_text(encoding="utf-8"))


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def numbers(text):
    """Numbers written in a source line; 1/4 also counts as 0.25."""
    found = {Fraction(n) for n in re.findall(r'\d+(?:\.\d+)?', text)}
    return found | {Fraction(int(a), int(b)) for a, b in re.findall(r'(\d+)/(\d+)', text) if int(b)}


def chinese(value, field=""):
    """Paths of English fields that contain Chinese."""
    if field.rsplit(".", 1)[-1] in CHINESE_FIELDS:
        return []
    if isinstance(value, dict):
        return [p for k, v in value.items() for p in chinese(v, f"{field}.{k}")]
    if isinstance(value, list):
        return [p for i, v in enumerate(value) for p in chinese(v, f"{field}[{i}]")]
    return [field] if isinstance(value, str) and HAN.search(value) else []


def check_amounts(line, source_text):
    known = numbers(source_text)
    out = []
    for part in [line, *line.get("also", [])]:
        for field in ("amount", "amount_max"):
            n = part.get(field)
            if n is not None and Fraction(str(n)) not in known:
                out.append(f"{field} {n} is not in the source line")
    return out


def check_recipe(recipe, ingredients, ids):
    out = [f"missing field {f}" for f in sorted(RECIPE_FIELDS - recipe.keys())]
    if out:
        return out
    if recipe["format"] != FORMAT:
        out.append(f"format is not {FORMAT}")
    if not KEY.match(recipe["id"]):
        out.append("bad id")
    out += [f"Chinese text in {p.lstrip('.')}" for p in chinese(recipe)]
    used = {i["key"] for i in recipe["ingredients"]}
    for item in recipe["ingredients"]:
        for line in [item, *item.get("alternatives", [])]:
            known = ingredients.get(line["key"])
            if not known:
                out.append(f"unknown ingredient {line['key']}")
            elif line["name"] != known["name"]:
                out.append(f"{line['key']}: name differs from ingredients.json")
            out += [f"{line['key']}: {p}" for p in check_amounts(line, item["source_text"])]
        if item.get("per") and item["per"] not in used:
            out.append(f"{item['key']}: per {item['per']} is not an ingredient here")
    if [s["number"] for s in recipe["steps"]] != list(range(1, len(recipe["steps"]) + 1)):
        out.append("steps are not numbered 1, 2, 3...")
    for step in recipe["steps"]:
        for ref in step.get("recipes", []):
            if ref["id"] is not None and ref["id"] not in ids:
                out.append(f"step {step['number']}: unknown recipe {ref['id']}")
    return out


def check_ingredients(ingredients):
    out, owner = [], {}
    for key, item in ingredients.items():
        if not KEY.match(key):
            out.append(f"bad ingredient key {key}")
        for name in [item["name"], *item["other_names"], *item["names_zh"]]:
            if owner.setdefault(name.casefold(), key) != key:
                out.append(f"name {name!r} belongs to {owner[name.casefold()]} and {key}")
        target = item.get("replaced_by")
        if target and target not in ingredients:
            out.append(f"{key}: replaced_by {target} does not exist")
    return out


def write_index(root):
    recipes = []
    for path in sorted((root / "recipes").glob("*.json")):
        r = load(path)
        recipes.append({"id": r["id"], "name": r["name"], "category": r["category"],
                        "status": "ok", "sha256": digest(path)})
    commits = {load(p)["source"]["commit"] for p in (root / "recipes").glob("*.json")}
    if len(commits) != 1:
        raise SystemExit(f"recipes come from {len(commits)} upstream commits, expected 1")
    index = {"format": FORMAT, "upstream_commit": commits.pop(),
             "ingredients_sha256": digest(root / "ingredients.json"), "recipes": recipes}
    (root / "index.json").write_text(json.dumps(index, ensure_ascii=False, indent=2) + "\n",
                                     encoding="utf-8")


def check(root):
    index, data = load(root / "index.json"), load(root / "ingredients.json")
    ingredients = data["ingredients"]
    listed = {r["id"]: r for r in index["recipes"]}
    files = {p.stem: p for p in (root / "recipes").glob("*.json")}
    out = check_ingredients(ingredients)
    if index["ingredients_sha256"] != digest(root / "ingredients.json"):
        out.append("index: ingredients.json hash differs")
    out += [f"index and recipes/ differ: {i}" for i in sorted(listed.keys() ^ files.keys())]
    for rid in sorted(listed.keys() & files.keys()):
        recipe = load(files[rid])
        if recipe.get("id") != rid:
            out.append(f"{rid}: id differs from the file name")
        if listed[rid]["sha256"] != digest(files[rid]):
            out.append(f"{rid}: index hash differs")
        out += [f"{rid}: {p}" for p in check_recipe(recipe, ingredients, listed.keys())]
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("root", type=Path)
    ap.add_argument("--write-index", action="store_true")
    a = ap.parse_args()
    if a.write_index:
        write_index(a.root)
    problems = check(a.root)
    print("\n".join(problems) or "ok")
    sys.exit(bool(problems))


if __name__ == "__main__":
    main()
