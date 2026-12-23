import json
import tempfile
import unittest
from pathlib import Path

import build_recipe
import recipe_format
import translate


SAMPLE_ZH = """# 白萝卜丝清汤的做法

白萝卜丝清汤是一道清爽快手的家常素汤。

预估烹饪难度：★

预估卡路里：65 大卡

## 必备原料和工具

- 白萝卜
- 饮用水
- 食盐
- 擦丝器

## 计算

每份（2人份）：

- 白萝卜 200g
- 饮用水 800ml
- 食盐 3g

## 操作

1. 白萝卜去皮擦丝。
2. 冷水下锅，大火煮开。
3. 转中小火煮 5 分钟即可。

## 附加内容

冷水下锅更清甜。

如果您遵循本指南的制作流程而发现有问题或可以改进的流程，请提出 Issue 或 Pull request 。
"""

INGREDIENTS = {
    "daikon": {"name": "daikon", "other_names": [], "names_zh": ["白萝卜"]},
    "water": {"name": "water", "other_names": [], "names_zh": ["水", "饮用水"]},
    "salt": {"name": "salt", "other_names": [], "names_zh": ["盐", "食盐"]},
}


class TestDeterministicParsing(unittest.TestCase):
    def test_parse_source_meta_extracts_title_category_stars_calories(self):
        meta = build_recipe.parse_source_meta(
            SAMPLE_ZH,
            rel_path="dishes/soup/白萝卜丝清汤.md",
            commit="a" * 40,
        )
        self.assertEqual(meta["name_zh"], "白萝卜丝清汤")
        self.assertEqual(meta["category"], "soup")
        self.assertEqual(meta["difficulty"], 1)
        self.assertEqual(meta["calories_kcal"], 65)
        self.assertEqual(meta["source"], {"path": "dishes/soup/白萝卜丝清汤.md", "commit": "a" * 40})


class TestConvertAndValidate(unittest.TestCase):
    def test_convert_recipe_retries_once_on_validation_error_and_canonicalizes_names(self):
        calls = []

        def fake_chat(system, user, model, host, api_key=""):
            calls.append(user)
            if len(calls) == 1:
                # First attempt has hallucinated amount 999 not in source_text -> fails check_recipe
                return json.dumps({
                    "name": "Clear Daikon Soup",
                    "description": "A light vegetable soup.",
                    "yield": {"portions": 1, "people": 2},
                    "ingredients": [
                        {
                            "key": "daikon",
                            "name": "wrong-name",
                            "name_zh": "白萝卜",
                            "text": "200 g daikon",
                            "source_text": "白萝卜 200g",
                            "amount": 999,
                            "amount_max": None,
                            "unit": "g",
                            "per": None,
                            "round": None,
                            "optional": False,
                            "note": None,
                            "also": [],
                            "alternatives": [],
                        }
                    ],
                    "equipment": ["grater"],
                    "steps": [
                        {"number": 1, "text": "Grate daikon.", "details": [], "timer_min_s": None, "timer_max_s": None, "recipes": []},
                    ],
                    "notes": ["Start in cold water."],
                    "images": [],
                })
            # Second attempt fixes amount to 200
            return json.dumps({
                "name": "Clear Daikon Soup",
                "description": "A light vegetable soup.",
                "yield": {"portions": 1, "people": 2},
                "ingredients": [
                    {
                        "key": "daikon",
                        "name": "wrong-name-auto-fixed",
                        "name_zh": "白萝卜",
                        "text": "200 g daikon",
                        "source_text": "白萝卜 200g",
                        "amount": 200,
                        "amount_max": None,
                        "unit": "g",
                        "per": None,
                        "round": None,
                        "optional": False,
                        "note": None,
                        "also": [],
                        "alternatives": [],
                    }
                ],
                "equipment": ["grater"],
                "steps": [
                    {"number": 1, "text": "Grate daikon.", "details": [], "timer_min_s": None, "timer_max_s": None, "recipes": []},
                    {"number": 2, "text": "Boil in cold water.", "details": [], "timer_min_s": None, "timer_max_s": None, "recipes": []},
                    {"number": 3, "text": "Simmer for 5 minutes.", "details": [], "timer_min_s": 300, "timer_max_s": 300, "recipes": []},
                ],
                "notes": ["Start in cold water."],
                "images": [],
            })

        recipe, problems = build_recipe.convert_recipe(
            SAMPLE_ZH,
            rel_path="dishes/soup/白萝卜丝清汤.md",
            commit="a" * 40,
            ingredients=dict(INGREDIENTS),
            model="m",
            host="http://127.0.0.1:9292",
            chat_fn=fake_chat,
        )
        self.assertEqual(len(calls), 2)
        self.assertEqual(problems, [])
        self.assertEqual(recipe["id"], "clear-daikon-soup")
        # Canonical name forced from ingredients.json
        self.assertEqual(recipe["ingredients"][0]["name"], "daikon")
        self.assertEqual(recipe["difficulty"], 1)
        self.assertEqual(recipe["calories_kcal"], 65)

    def test_postprocess_coerces_null_source_text_and_text_to_strings(self):
        meta = build_recipe.parse_source_meta(SAMPLE_ZH, "dishes/soup/白萝卜丝清汤.md", "a" * 40)
        draft = {
            "name": "Clear Daikon Soup",
            "description": "Soup.",
            "ingredients": [{
                "key": "daikon", "name": "daikon", "name_zh": "白萝卜",
                "text": None, "source_text": None, "amount": None,
            }],
            "steps": [{"number": 1, "text": "Cook."}],
        }
        recipe = build_recipe.postprocess_recipe(draft, meta, dict(INGREDIENTS))
        self.assertEqual(recipe["ingredients"][0]["source_text"], "白萝卜")
        self.assertEqual(recipe["ingredients"][0]["text"], "daikon")
        self.assertEqual(recipe_format.check_recipe(recipe, INGREDIENTS, set()), [])

    def test_postprocess_numbers_chinese_image_filenames_as_ascii(self):
        zh_with_img = SAMPLE_ZH + "\n![成品图](./成品图.jpg)\n"
        meta = build_recipe.parse_source_meta(zh_with_img, "dishes/soup/白萝卜丝清汤.md", "a" * 40)
        draft = {
            "name": "Clear Daikon Soup",
            "description": "Soup.",
            "ingredients": [],
            "steps": [{"number": 1, "text": "Cook."}],
            "images": [{"path": "ignored", "alt": "Finished soup"}],
        }
        recipe = build_recipe.postprocess_recipe(draft, meta, dict(INGREDIENTS))
        self.assertEqual(recipe["images"], [{"path": "images/clear-daikon-soup/1.jpg", "alt": "Finished soup"}])
        self.assertEqual(recipe_format.check_recipe(recipe, INGREDIENTS, set()), [])

    def test_corrections_overlay_is_reapplied(self):
        recipe = {
            "format": 1,
            "id": "clear-daikon-soup",
            "name": "Clear Daikon Soup",
            "name_zh": "白萝卜丝清汤",
            "category": "soup",
            "description": "Old description",
            "difficulty": 1,
            "calories_kcal": 65,
            "yield": {"portions": 1, "people": 2},
            "ingredients": [],
            "equipment": [],
            "steps": [{"number": 1, "text": "Cook.", "details": [], "timer_min_s": None, "timer_max_s": None, "recipes": []}],
            "notes": [],
            "images": [],
            "source": {"path": "dishes/soup/白萝卜丝清汤.md", "commit": "a" * 40},
        }
        with tempfile.TemporaryDirectory() as td:
            corr_dir = Path(td)
            (corr_dir / "clear-daikon-soup.json").write_text(
                json.dumps({"description": "Corrected description", "yield": {"people": 3}}),
                encoding="utf-8",
            )
            patched = build_recipe.apply_corrections(recipe, corr_dir)
            self.assertEqual(patched["description"], "Corrected description")
            self.assertEqual(patched["yield"], {"portions": 1, "people": 3})


class TestRenderMarkdown(unittest.TestCase):
    def test_render_markdown_has_canonical_headers_and_passes_validate(self):
        recipe = json.loads(
            (Path(__file__).resolve().parent.parent / "docs" / "format-1" / "recipes" / "clear-daikon-soup.json")
            .read_text(encoding="utf-8")
        )
        md = build_recipe.render_markdown(recipe)
        self.assertIn("# How to Make Clear Daikon Soup", md)
        self.assertIn("Estimated difficulty: ★", md)
        self.assertIn("Estimated calories: 65 kcal", md)
        self.assertEqual(translate.H2.findall(md), translate.CANON_H2)
        self.assertFalse(translate.HAN.search(translate.visible_text(md)))
        self.assertIn("1. Peel the daikon", md)
        self.assertIn("6. Before turning off the heat", md)
        self.assertIn("please open an Issue or Pull Request.", md)


if __name__ == "__main__":
    unittest.main()
