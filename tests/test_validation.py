import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import translate
import validate

CLOSING_ZH = "如果您遵循本指南的制作流程而发现有问题或可以改进的流程，请提出 Issue 或 Pull request 。"
CLOSING_EN = ("If you follow this guide and find any problems or steps that could be improved, "
              "please open an Issue or Pull Request.")
ZH = ("# 测试的做法\n\n![图](./图.jpg)\n\n预估烹饪难度：★★\n\n预估卡路里：100 大卡\n\n## 必备原料和工具\n\n## 计算\n\n"
      "## 操作\n\n1. 切\n2. 炒\n\n## 附加内容\n\n" + CLOSING_ZH + "\n")
EN = ("# How to Make Test\n\n![photo](./图.jpg)\n\nEstimated difficulty: ★★\n\n"
      "Estimated calories: 100 kcal\n\n## Required Ingredients and Tools\n\n"
      "## Portions\n\n## Steps\n\n1. Cut\n2. Fry\n\n## Additional Notes\n\n" + CLOSING_EN + "\n")


class ValidationTest(unittest.TestCase):
    def check(self, en):
        with tempfile.TemporaryDirectory() as d:
            dishes = Path(d) / "dishes"
            dishes.mkdir()
            (dishes / "a.md").write_text(ZH, encoding="utf-8")
            (dishes / "a.en.md").write_text(en, encoding="utf-8")
            return validate.check(dishes / "a.en.md")

    def test_good_translation_passes(self):
        self.assertEqual(translate.validate(EN, ZH), [])
        self.assertEqual(self.check(EN), [])

    def test_residual_chinese_is_reported(self):
        bad = EN.replace("Cut", "切")
        self.assertIn("residual Chinese text", translate.validate(bad, ZH))
        self.assertIn("residual-zh", self.check(bad))

    def test_boilerplate_headers_become_canonical(self):
        root = Path(__file__).resolve().parents[1]
        boilerplate, _ = translate.load_glossary(root / "glossary.json")
        out = translate.normalize(ZH, boilerplate)
        self.assertEqual(translate.H2.findall(out), translate.CANON_H2)

    def assertBothReport(self, en, long, short):
        self.assertIn(long, translate.validate(en, ZH))
        self.assertIn(short, self.check(en))

    def test_flattened_steps_are_reported(self):
        self.assertBothReport(EN.replace("1. Cut\n2. Fry", "- Cut\n- Fry"),
                              "numbered step count changed", "step-count")

    def test_chinese_link_label_and_alt_text_are_reported(self):
        for extra in ("\n[中文](./a.md)\n", "\n[中文](https://example.com)\n"):
            self.assertBothReport(EN + extra, "residual Chinese text", "residual-zh")
        self.assertBothReport(EN.replace("![photo]", "![图]"),
                              "residual Chinese text", "residual-zh")

    def test_chinese_targets_are_allowed(self):
        self.assertEqual(translate.validate(EN + "\n[link](./a.md)\n[x](./图.jpg)\n", ZH), [])

    def test_model_wording_becomes_canonical(self):
        root = Path(__file__).resolve().parents[1]
        boilerplate, _ = translate.load_glossary(root / "glossary.json")
        drifted = (EN.replace("Estimated difficulty: ", "Estimated cooking difficulty: ")
                   .replace("Estimated calories:", "Estimated Calories:")
                   .replace(CLOSING_EN, "If you follow this guide's process and find issues or "
                                        "improvements, please submit an Issue or Pull request."))
        self.assertEqual(translate.normalize(drifted, boilerplate), EN)

    def test_missing_or_reworded_fixed_text_is_reported(self):
        for fixed in ("Estimated difficulty: ", "Estimated calories: ", CLOSING_EN):
            self.assertBothReport(EN.replace(fixed, "Something else "),
                                  "fixed text missing or reworded", "fixed-text")

    def test_changed_stars_or_calories_are_reported(self):
        for a, b in (("★★", "★★★"), ("100 kcal", "110 kcal")):
            self.assertBothReport(EN.replace(a, b),
                                  "fixed text missing or reworded", "fixed-text")


if __name__ == "__main__":
    unittest.main()
