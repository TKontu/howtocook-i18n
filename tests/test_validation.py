import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import translate
import validate

ZH = ("# 测试的做法\n\n![图](./图.jpg)\n\n## 必备原料和工具\n\n## 计算\n\n"
      "## 操作\n\n1. 切\n2. 炒\n\n## 附加内容\n")
EN = ("# How to Make Test\n\n![photo](./图.jpg)\n\n## Required Ingredients and Tools\n\n"
      "## Portions\n\n## Steps\n\n1. Cut\n2. Fry\n\n## Additional Notes\n")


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


if __name__ == "__main__":
    unittest.main()
