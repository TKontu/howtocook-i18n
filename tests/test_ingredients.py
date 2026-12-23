import json
import tempfile
import unittest
from collections import Counter
from pathlib import Path

import build_ingredients
import recipe_format


class TestIngredientExtraction(unittest.TestCase):
    def test_extract_raw_ingredients_parses_and_cleans_bullets(self):
        with tempfile.TemporaryDirectory() as td:
            repo = Path(td)
            dish = repo / "dishes" / "soup" / "a.md"
            dish.parent.mkdir(parents=True)
            dish.write_text(
                "# 汤的做法\n\n"
                "## 必备原料和工具\n\n"
                "- 盐\n"
                "- **生抽**（可选）\n"
                "- [西红柿](../../tips/t.md)\n"
                "- 葱、姜、蒜\n"
                "- 盐\n\n"
                "## 计算\n\n"
                "- 盐 3g\n",
                encoding="utf-8",
            )
            counts = build_ingredients.extract_raw_ingredients(repo)
            self.assertEqual(counts["盐"], 2)
            self.assertEqual(counts["生抽"], 1)
            self.assertEqual(counts["西红柿"], 1)
            self.assertEqual(counts["葱"], 1)
            self.assertEqual(counts["姜"], 1)
            self.assertEqual(counts["蒜"], 1)


class TestMergeProposals(unittest.TestCase):
    def test_merge_adds_new_merges_existing_skips_tools_and_prevents_collisions(self):
        seed = {
            "salt": {"name": "salt", "other_names": ["table salt"], "names_zh": ["盐"]},
        }
        proposals = [
            {"zh": "食用盐", "key": "salt"},
            {"zh": "不粘锅", "skip": True},
            {"zh": "白糖", "key": "White Sugar", "name": "white sugar", "other_names": ["sugar", "table salt"]},
            {"zh": "白砂糖", "key": "white-sugar", "name": "white sugar", "other_names": []},
            {"zh": "精盐", "key": "refined-salt", "name": "salt", "other_names": []},
            {"zh": "坏数据", "key": "bad-one", "name": "含中文", "other_names": []},
        ]
        merged, skipped = build_ingredients.merge_proposals(seed, proposals)
        # Tool was skipped
        self.assertIn("不粘锅", skipped)
        # 食用盐 and 精盐 (same primary name 'salt') attached to existing 'salt' key
        self.assertIn("食用盐", merged["salt"]["names_zh"])
        self.assertIn("精盐", merged["salt"]["names_zh"])
        # New key normalized to kebab-case, colliding alias 'table salt' dropped
        self.assertIn("white-sugar", merged)
        self.assertEqual(merged["white-sugar"]["name"], "white sugar")
        self.assertEqual(merged["white-sugar"]["other_names"], ["sugar"])
        self.assertEqual(merged["white-sugar"]["names_zh"], ["白糖", "白砂糖"])
        # Chinese English name rejected
        self.assertNotIn("bad-one", merged)
        # Result passes strict format-1 ingredient checker
        self.assertEqual(recipe_format.check_ingredients(merged), [])


class TestProposeBatch(unittest.TestCase):
    def test_propose_batch_strips_code_fences_and_parses_json(self):
        def fake_chat(system, user, model, host, api_key=""):
            return '```json\n[{"zh": "八角", "key": "star-anise", "name": "star anise", "other_names": []}]\n```'

        res = build_ingredients.propose_batch(
            [("八角", 22)],
            existing={"salt": {"name": "salt", "other_names": [], "names_zh": ["盐"]}},
            model="m",
            host="http://127.0.0.1:9292",
            api_key="k",
            chat_fn=fake_chat,
        )
        self.assertEqual(res, [{"zh": "八角", "key": "star-anise", "name": "star anise", "other_names": []}])


class TestReviewDoc(unittest.TestCase):
    def test_write_review_doc_orders_by_frequency(self):
        ingredients = {
            "salt": {"name": "salt", "other_names": [], "names_zh": ["盐", "食盐"]},
            "egg": {"name": "egg", "other_names": [], "names_zh": ["鸡蛋"]},
        }
        counts = Counter({"盐": 100, "食盐": 20, "鸡蛋": 60})
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "review.md"
            build_ingredients.write_review_doc(ingredients, counts, out, top_n=10)
            text = out.read_text(encoding="utf-8")
            self.assertLess(text.index("`salt`"), text.index("`egg`"))
            self.assertIn("120", text)


if __name__ == "__main__":
    unittest.main()
