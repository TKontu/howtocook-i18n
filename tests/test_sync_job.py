import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DAILY_SCRIPT = ROOT / "scripts" / "daily_sync.sh"
WATCHDOG_YML = ROOT / "docs" / "fork-watchdog.yml"


class TestDailySyncScript(unittest.TestCase):
    def test_bash_syntax_is_valid(self):
        proc = subprocess.run(["bash", "-n", str(DAILY_SCRIPT)], capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0, proc.stderr)

    def test_dry_run_creates_orphan_worktree_and_classifies_dishes(self):
        with tempfile.TemporaryDirectory() as td:
            repo = Path(td) / "content"
            wt = Path(td) / "english-wt"
            repo.mkdir()
            subprocess.run(["git", "-C", str(repo), "init", "-b", "master"], check=True, capture_output=True)
            subprocess.run(["git", "-C", str(repo), "config", "user.email", "t@example.com"], check=True)
            subprocess.run(["git", "-C", str(repo), "config", "user.name", "Test"], check=True)
            dish = repo / "dishes" / "soup" / "a.md"
            dish.parent.mkdir(parents=True)
            dish.write_text("# 汤的做法\n", encoding="utf-8")
            subprocess.run(["git", "-C", str(repo), "add", "."], check=True)
            subprocess.run(["git", "-C", str(repo), "commit", "-m", "init"], check=True, capture_output=True)

            proc = subprocess.run(
                ["bash", str(DAILY_SCRIPT), "--repo", str(repo), "--worktree", str(wt), "--no-fetch", "--dry-run"],
                capture_output=True, text=True,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertIn("plan: new=1", proc.stdout)
            self.assertIn("dry-run complete", proc.stdout)
            self.assertTrue(wt.exists())


class TestWatchdogWorkflow(unittest.TestCase):
    def test_watchdog_has_schedule_7_day_threshold_and_issue_reporting(self):
        text = WATCHDOG_YML.read_text(encoding="utf-8")
        self.assertIn("schedule:", text)
        self.assertIn("workflow_dispatch:", text)
        self.assertIn("-gt 7", text)
        self.assertIn("gh issue create", text)


if __name__ == "__main__":
    unittest.main()
