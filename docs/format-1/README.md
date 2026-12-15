# Recipe format 1 (draft, with three samples)

This is what the `english` branch will contain. The three recipes here were translated by hand from
upstream `58c1b9a` so importers have something correct to build against. Pictures are not included.
Check an export with `python3 recipe_format.py docs/format-1`.

| Sample | Shows |
| --- | --- |
| `scrambled-eggs-with-tomatoes` | ranges, optional items, rounding up, oil per egg |
| `clear-daikon-soup` | a soup, an alternative ingredient, equipment |
| `korean-bibimbap` | a sauce made in a step, links to other recipes, pieces next to grams, a picture |

## Rules for importers

- **Recipes:** match on `id`. It never changes. In `index.json`, a new `sha256` means re-import, and an
  id that is gone was removed upstream. `status: "stale"` means upstream changed but the new
  translation failed its checks, so this is the last good version.
- **Ingredients:** match on `key`, never on `name`. Names can change. `replaced_by` points from a
  retired key to the one to use.
- **Amounts** are for one portion, and `yield.people` is how many people a portion feeds (`null` if
  upstream does not say). Multiply by the number of portions. Every number occurs in `source_text`.
  - `amount_max`: upper end of a range. `amount` can be 0 when the range starts at 0.
  - `amount: null`: upstream gives no amount that can be read exactly. Show `text`.
  - `per`: the amount is for one unit of that other ingredient (4 ml oil per egg), not per portion.
    Use the other ingredient's total after rounding.
  - `round: "up"`: round the total up to a whole number after multiplying by the portions.
  - `also`: the same quantity in another unit (1 tomato = 180 g). Do not add them together.
- **Units:** `g`, `ml`, `piece`, or a plain word such as `bowl`. Grams or millilitres come first when
  upstream gives both.
- **`alternatives`:** upstream says "or". These are the cook's choice, not the same ingredient.
- **Step links:** `recipes[].id` is `null` when that recipe is not in this export.
- **Timers** are in seconds, and only set when the step states a time.

## Open until Kyokki has tried the import

- Sauces: upstream writes them as part of a step, so they are not separate recipes or ingredient
  groups here. Kyokki's plan has `recipe_section` and `sub_recipe_id` for that.
- Some steps state an amount that differs from the list: the bibimbap sauce uses 10 of the 25 ml
  gochujang. The list is kept as upstream wrote it.
