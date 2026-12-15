import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import recipe_format as F

SOUP = "clear-daikon-soup"


class RecipeFormatTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / "export"
        shutil.copytree(ROOT / "docs" / "format-1", self.root)

    def edit(self, rel, change):
        path = self.root / rel
        data = json.loads(path.read_text(encoding="utf-8"))
        change(data)
        path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")

    def problems_after(self, change, rel=f"recipes/{SOUP}.json"):
        self.edit(rel, change)
        F.write_index(self.root)
        return "\n".join(F.check(self.root))

    def test_samples_pass(self):
        self.assertEqual(F.check(self.root), [])

    def test_amount_not_in_source(self):
        def change(r): r["ingredients"][0]["amount"] = 250
        self.assertIn("amount 250 is not in the source line", self.problems_after(change))

    def test_alternative_amount_not_in_source(self):
        def change(r): r["ingredients"][5]["alternatives"][0]["amount"] = 7
        self.assertIn("amount 7 is not in the source line", self.problems_after(change))

    def test_fraction_in_source_is_accepted(self):
        self.assertIn(F.Fraction("0.25"), F.numbers("胡萝卜 1/4 根"))

    def test_unknown_ingredient(self):
        def change(r): r["ingredients"][0]["key"] = "radish"
        self.assertIn("unknown ingredient radish", self.problems_after(change))

    def test_name_differs_from_dictionary(self):
        def change(r): r["ingredients"][0]["name"] = "white radish"
        self.assertIn("name differs", self.problems_after(change))

    def test_chinese_in_english_field(self):
        def change(r): r["steps"][0]["text"] = "Peel the 萝卜."
        self.assertIn("Chinese text in steps[0].text", self.problems_after(change))

    def test_step_gap(self):
        def change(r): del r["steps"][2]
        self.assertIn("steps are not numbered", self.problems_after(change))

    def test_unknown_recipe_reference(self):
        def change(r): r["steps"][0]["recipes"] = [{"id": "nope", "name": "Nope"}]
        self.assertIn("unknown recipe nope", self.problems_after(change))

    def test_name_shared_by_two_ingredients(self):
        def change(d): d["ingredients"]["salt"]["other_names"].append("MSG")
        self.assertIn("'MSG' belongs to", self.problems_after(change, "ingredients.json"))

    def test_changed_file_fails_the_index_hash(self):
        self.edit(f"recipes/{SOUP}.json", lambda r: r.update(difficulty=2))
        self.assertIn(f"{SOUP}: index hash differs", F.check(self.root))


if __name__ == "__main__":
    unittest.main()
