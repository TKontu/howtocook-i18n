# Plan: an English HowToCook that stays current and can be imported

Planned 2026-12-13. Status: accepted 2026-12-14 in
[decision 0001](decisions/0001-structured-english-output.md).

## Goal

A daily job keeps an English copy of [HowToCook](https://github.com/Anduin2017/HowToCook) in
`TKontu/HowToCook-EN`, as JSON for programs and Markdown for people. The first user is Kyokki, whose
recipe import (`docs/recipes_TODO.md`, RC2) waits for this project's file format.

Not a goal: another website. https://howtocook.aiursoft.com already shows current AI-made English
pages. We found no files to download there, which is why this project is still needed.

## What we measured (upstream `58c1b9a`, 2026-11-17)

| Fact | Consequence |
| --- | --- |
| 374 recipes, all with the same four sections | Structure can be checked by code |
| Mostly 1-15 commits a month touching recipes or tips, but four in May 2026 changed 339-363 files each | A daily run is enough; mass edits must work too |
| 3,047 amount lines, 94% with a plain number and unit | Parse by code, use the model for the rest |
| 1,117 distinct ingredient names, 828 used once | One dictionary is feasible; most names come from the rare tail |
| 22 files translated in 52 s (Qwen3.8-27B, one RTX 3090) | Retranslating everything takes about 15 minutes |
| 8 of 10 changed recipes had only typo or punctuation fixes | Updating kept the English as it was in all 8; retranslating reworded 7 |

The pilot checked structure and speed. Nobody has reviewed translation quality beyond one recipe.

## Output

Branch `english` in the fork, generated only by the pipeline. `master` stays an exact copy of
upstream, so syncing never conflicts and upstream's index and lint scripts never see English files.

```
ingredients.json             every ingredient: permanent key, English names, Chinese names
index.json                   upstream commit, format version, every recipe: id, name, category, hash
recipes/<id>.json            structured recipe
recipes/<id>.md              the same recipe to read
images/<id>/...              its pictures
tips/<id>.md                 Markdown only
state.json                   source path and hash -> id, output hash, model, status
```

`<id>` is made from the first English name, then never changes, even if the recipe is renamed. An
importer reads `index.json`, fetches recipes whose hash changed and drops ids that are gone.

Draft of a recipe file (FMT-1 settles it; fields follow Kyokki's RC1 tables):

```json
{
  "format": 1,
  "id": "cola-chicken-wings",
  "name": "Cola Chicken Wings",
  "name_zh": "可乐鸡翅",
  "category": "meat_dish",
  "difficulty": 3,
  "calories_kcal": 960,
  "yield": {"text": "1 plate", "servings": null},
  "ingredients": [
    {"key": "light-soy-sauce", "name": "light soy sauce", "name_zh": "生抽", "text": "15 g light soy sauce",
     "amount": 15, "amount_max": null, "unit": "g", "per_serving": false,
     "optional": false, "note": null}
  ],
  "steps": [{"order": 1, "text": "...", "timer_min_s": 120, "timer_max_s": 120}],
  "notes": ["..."],
  "images": ["images/cola-chicken-wings/1.jpg"],
  "source": {"path": "dishes/meat_dish/可乐鸡翅.md", "commit": "<sha>"}
}
```

- **Programs match on the ingredient key; names can change.** Each ingredient has a permanent `key`.
  `ingredients.json` gives its preferred English name, other English names ("scallion", "spring
  onion") and the Chinese names that mean the same thing (白糖, 白砂糖). An importer links a key to
  its own product once, for all recipes. Renaming an ingredient never changes its key.
- A key means "the same ingredient". "Can be used instead" is a substitution, which belongs to the
  importing program and is never expressed as a shared key or name.
- If two keys turn out to be one ingredient, the old key stays in the file with `replaced_by`.
- **Amounts are never guessed.** Each number must occur in the source line. A line that cannot be
  parsed keeps its text and has `amount: null`.
- Units stay as upstream wrote them (`g`, `ml`, pieces). Kyokki converts to its own units on import.

## The daily job

Runs on the devbox from cron. GitHub's runners cannot reach the local GPUs, and a self-hosted runner
on a public repo would let strangers' pull requests run code here.

1. **Check.** Fetch upstream and fast-forward `master`. Stop if no recipe or tip changed. No GPU used.
2. **Sort the changes** using `state.json`: new, changed, renamed, deleted. This also picks up
   anything that failed or was missed before.
3. **Translate** under a `gq` lease. New files are translated; changed files get the old Chinese, the
   current English and the new Chinese, and only the affected lines change. Unload the model after.
4. **Build** the JSON and Markdown. Headings, labels and the closing line come from code, not the model.
5. **Check every file:** sections, step count, numbers present in the source, no Chinese left, links
   and images resolve, no link that upstream does not have.
6. **Publish** passing files as one commit naming the upstream commit. A failing file keeps its last
   good English version, is marked `stale` in `index.json` and is listed in a GitHub issue.

Safety rules:
- Only one run at a time. A run that stops halfway publishes nothing, and the next run continues.
- If more than 10% of files fail, or more than 20 recipes would be removed, publish nothing and report.
- Upstream text is untrusted: the model gets no tools, and no upstream script is ever run here.
- Corrections go in `corrections/<id>.json` in this repo and are reapplied on every build. Editing
  the generated branch by hand does not last.
- The gateway key comes from this project's own untracked `.env`. The push credential should be a
  token limited to the fork.
- A small scheduled GitHub Action in the fork opens an issue if `english` is over 7 days behind
  upstream, so a dead cron job is noticed. It needs no GPU.

## Work items, in order

| ID | Result | Needs |
| --- | --- | --- |
| TXT-1 | Labels and closing line are identical in every file | - |
| VAL-1 | Flattened steps and Chinese link text fail validation | - |
| FMT-1 | Format 1 agreed, from three real recipes (stir-fry, soup, one with a sauce) | - |
| LLM-1 | `translate.py` can use llama-swap, with lease and unload | - |
| ING-1 | `ingredients.json` with keys and names, proposed by the model, common ones reviewed by the operator | FMT-1, LLM-1 |
| OUT-1 | Chinese file -> checked JSON and Markdown | TXT-1, VAL-1, FMT-1, ING-1 |
| RUN-1 | First full translation; operator reads 20 recipes before it is published | OUT-1 |
| SYNC-1 | Change detection, update mode, safety rules; replayed over May-November 2026 upstream history | OUT-1 |
| SYNC-2 | Cron job, publishing, failure issue and the 7-day watchdog | RUN-1, SYNC-1 |

FMT-1 is also what Kyokki's RC2 is waiting for, so RC2 can start on the three sample files.

Left out for now: a second critic model, back-translation and a website. Add a critic only if the
20-recipe review shows errors that the checks miss.

## Done when

- Kyokki imports a recipe from `english` without manual changes to the file.
- Replaying May-November 2026, including the mass edits, gives correct additions, updates and removals.
- A real upstream change reaches `english` within a day without anyone touching it.
