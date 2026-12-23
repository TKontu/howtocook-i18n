import fcntl
import json
import tempfile
import unittest
from pathlib import Path

import sync


class TestClassifyChanges(unittest.TestCase):
    def test_classifies_new_changed_renamed_deleted_retry_and_unchanged(self):
        state_files = {
            "dishes/a.md": {"id": "dish-a", "hash": "h1", "status": "ok"},
            "dishes/b.md": {"id": "dish-b", "hash": "h2", "status": "ok"},
            "dishes/old.md": {"id": "dish-old", "hash": "h3", "status": "ok"},
            "dishes/gone.md": {"id": "dish-gone", "hash": "h4", "status": "ok"},
            "dishes/bad.md": {"id": "dish-bad", "hash": "h5", "status": "stale"},
        }
        current = {
            "dishes/a.md": "h1",        # unchanged
            "dishes/b.md": "h2_new",    # changed
            "dishes/moved.md": "h3",    # renamed from dishes/old.md (same hash h3)
            "dishes/bad.md": "h5",      # retry (was stale)
            "dishes/fresh.md": "h6",    # new
        }
        plan = sync.classify_changes(current, state_files)
        self.assertEqual(plan["unchanged"], ["dishes/a.md"])
        self.assertEqual(plan["changed"], ["dishes/b.md"])
        self.assertEqual(plan["renamed"], [("dishes/old.md", "dishes/moved.md")])
        self.assertEqual(plan["deleted"], ["dishes/gone.md"])
        self.assertEqual(plan["retry"], ["dishes/bad.md"])
        self.assertEqual(plan["new"], ["dishes/fresh.md"])


class TestSafetyRules(unittest.TestCase):
    def test_aborts_on_over_20_deletions(self):
        ok, reason = sync.check_safety(attempted=10, failed=0, deleted_count=21)
        self.assertFalse(ok)
        self.assertIn("21", reason)

    def test_aborts_on_over_10_percent_failure(self):
        ok, reason = sync.check_safety(attempted=10, failed=2, deleted_count=0)
        self.assertFalse(ok)
        self.assertIn("2/10", reason)

    def test_passes_within_thresholds(self):
        ok, reason = sync.check_safety(attempted=10, failed=1, deleted_count=20)
        self.assertTrue(ok)
        self.assertEqual(reason, "")


class TestLockfile(unittest.TestCase):
    def test_acquire_lock_rejects_second_holder(self):
        with tempfile.TemporaryDirectory() as td:
            lock_path = Path(td) / "sync.lock"
            with sync.RunLock(lock_path):
                with self.assertRaises(sync.SyncLockedError):
                    with sync.RunLock(lock_path):
                        pass


class TestStaleIndexPreservation(unittest.TestCase):
    def test_write_index_marks_stale_recipes_from_state(self):
        with tempfile.TemporaryDirectory() as td:
            out = Path(td)
            (out / "recipes").mkdir()
            ing = {"format": 1, "ingredients": {}}
            (out / "ingredients.json").write_text(json.dumps(ing), encoding="utf-8")
            rec = {
                "format": 1, "id": "soup", "name": "Soup", "name_zh": "汤",
                "category": "soup", "description": "d", "difficulty": 1,
                "calories_kcal": 50, "yield": {"portions": 1, "people": 1},
                "ingredients": [], "equipment": [], "steps": [], "notes": [],
                "images": [], "source": {"path": "dishes/soup/汤.md", "commit": "a" * 40},
            }
            (out / "recipes" / "soup.json").write_text(json.dumps(rec), encoding="utf-8")
            state_files = {"dishes/soup/汤.md": {"id": "soup", "hash": "h", "status": "stale"}}
            sync.write_index_with_state(out, "a" * 40, state_files)
            idx = json.loads((out / "index.json").read_text(encoding="utf-8"))
            self.assertEqual(idx["recipes"][0]["status"], "stale")


if __name__ == "__main__":
    unittest.main()
