"""
Unit and Integration Tests for Morning Brief with Memory (The Spine)
"""

import datetime
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from morning_brief import (
    DEFAULT_MEMORY_FILE,
    Finding,
    MemoryManager,
    MorningBriefEngine,
    RepoInspector,
    RunSummary,
    UnattendedScheduler,
    normalize_text,
)


class TestMemorySpine(unittest.TestCase):
    """Tests for persistent memory spine loading and updating."""

    def setUp(self):
        self.temp_dir = tempfile.mkdtemp()
        self.memory_file = Path(self.temp_dir) / "progress.md"

    def tearDown(self):
        shutil.rmtree(self.temp_dir, ignore_errors=True)

    def test_load_from_nonexistent_file(self):
        mgr = MemoryManager(self.memory_file)
        known_ids, run_count = mgr.load_known_ids()
        self.assertEqual(len(known_ids), 0)
        self.assertEqual(run_count, 0)

    def test_update_creates_file_and_appends_without_wiping(self):
        mgr = MemoryManager(self.memory_file)
        
        # Run 1
        finding1 = Finding("TODO", "TODO:src/a.py:Fix auth", "src/a.py:10", "Fix auth")
        finding2 = Finding("COMMIT", "COMMIT:abc1234", "abc1234", "Initial setup")
        summary1 = RunSummary(
            timestamp=datetime.datetime(2026, 9, 1, 10, 0, 0),
            total_scanned_todos=1,
            total_scanned_commits=1,
            new_findings=[finding1, finding2],
            skipped_count=0,
            memory_spine_path=self.memory_file,
            git_available=True
        )
        mgr.update_memory(summary1)

        self.assertTrue(self.memory_file.exists())
        known_ids, run_count = mgr.load_known_ids()
        self.assertEqual(run_count, 1)
        self.assertEqual(len(known_ids), 2)
        self.assertIn("TODO:src/a.py:Fix auth", known_ids)
        self.assertIn("COMMIT:abc1234", known_ids)

        # Run 2: Add finding3, check that run 1 and run 2 exist
        finding3 = Finding("TODO", "TODO:src/b.py:Add retry", "src/b.py:20", "Add retry")
        summary2 = RunSummary(
            timestamp=datetime.datetime(2026, 9, 1, 11, 0, 0),
            total_scanned_todos=2,
            total_scanned_commits=1,
            new_findings=[finding3],
            skipped_count=2,
            memory_spine_path=self.memory_file,
            git_available=True
        )
        mgr.update_memory(summary2)

        known_ids2, run_count2 = mgr.load_known_ids()
        self.assertEqual(run_count2, 2)
        self.assertEqual(len(known_ids2), 3)
        self.assertIn("TODO:src/a.py:Fix auth", known_ids2)
        self.assertIn("COMMIT:abc1234", known_ids2)
        self.assertIn("TODO:src/b.py:Add retry", known_ids2)


class TestRepoInspector(unittest.TestCase):
    """Tests for repository TODO scanning and git inspection."""

    def setUp(self):
        self.temp_dir = tempfile.mkdtemp()
        self.repo_path = Path(self.temp_dir)
        self.memory_file = self.repo_path / "progress.md"

    def tearDown(self):
        shutil.rmtree(self.temp_dir, ignore_errors=True)

    def test_scan_todos_various_formats(self):
        test_file = self.repo_path / "service.py"
        test_file.write_text(
            "# TODO: Fix memory leak in buffer\n"
            "def run():\n"
            "    // FIXME: Handle socket timeout\n"
            "    /* TODO: Implement async worker */\n",
            encoding="utf-8"
        )

        inspector = RepoInspector(self.repo_path, self.memory_file)
        findings, warnings = inspector.scan_todos()

        self.assertEqual(len(warnings), 0)
        self.assertEqual(len(findings), 3)
        descriptions = [f.description for f in findings]
        self.assertIn("Fix memory leak in buffer", descriptions)
        self.assertIn("Handle socket timeout", descriptions)
        self.assertIn("Implement async worker", descriptions)

    def test_non_git_repo_handled_gracefully(self):
        inspector = RepoInspector(self.repo_path, self.memory_file)
        findings, git_avail, warnings = inspector.scan_git_commits()
        self.assertEqual(len(findings), 0)
        self.assertFalse(git_avail)
        self.assertTrue(len(warnings) > 0)


class TestEndToEndWorkflow(unittest.TestCase):
    """Full end-to-end multi-run workflow verification."""

    def setUp(self):
        self.temp_dir = tempfile.mkdtemp()
        self.repo_path = Path(self.temp_dir)
        self.memory_file = self.repo_path / "progress.md"

        # Initialize git repo in temp dir
        subprocess.run(["git", "init"], cwd=self.repo_path, check=True, capture_output=True)
        subprocess.run(["git", "config", "user.name", "TestUser"], cwd=self.repo_path, check=True, capture_output=True)
        subprocess.run(["git", "config", "user.email", "test@test.com"], cwd=self.repo_path, check=True, capture_output=True)

        # Create initial file
        (self.repo_path / "app.py").write_text(
            "# TODO: Implement user login\n# TODO: Add database schema migration\n",
            encoding="utf-8"
        )
        subprocess.run(["git", "add", "app.py"], cwd=self.repo_path, check=True, capture_output=True)
        subprocess.run(["git", "commit", "-m", "Initial commit"], cwd=self.repo_path, check=True, capture_output=True)

    def tearDown(self):
        shutil.rmtree(self.temp_dir, ignore_errors=True)

    def test_two_run_demonstration_with_memory_preservation(self):
        engine = MorningBriefEngine(self.repo_path, self.memory_file)

        # --- RUN 1 ---
        summary1, brief1 = engine.run_once(update_memory=True)
        self.assertEqual(len(summary1.new_findings), 3)  # 2 TODOs + 1 Commit
        self.assertEqual(summary1.skipped_count, 0)
        self.assertTrue(self.memory_file.exists())
        self.assertIn("Implement user login", brief1)

        # --- RUN 2 (No repo changes) ---
        summary2, brief2 = engine.run_once(update_memory=True)
        self.assertEqual(len(summary2.new_findings), 0)
        self.assertEqual(summary2.skipped_count, 3)
        self.assertIn("NO NEW REPOSITORY ACTIVITY FOUND", brief2)
        self.assertIn("Previously Stored Items: 3", brief2)

        # --- RUN 3 (Add 1 new TODO and 1 new commit) ---
        (self.repo_path / "app.py").write_text(
            "# TODO: Implement user login\n"
            "# TODO: Add database schema migration\n"
            "# TODO: Add multi-factor authentication\n",
            encoding="utf-8"
        )
        subprocess.run(["git", "add", "app.py"], cwd=self.repo_path, check=True, capture_output=True)
        subprocess.run(["git", "commit", "-m", "Add MFA TODO"], cwd=self.repo_path, check=True, capture_output=True)

        summary3, brief3 = engine.run_once(update_memory=True)
        self.assertEqual(len(summary3.new_findings), 2)  # 1 new TODO + 1 new commit
        self.assertEqual(summary3.skipped_count, 3)     # 2 previous TODOs + 1 previous commit skipped
        self.assertIn("Add multi-factor authentication", brief3)
        self.assertIn("Add MFA TODO", brief3)

        # Verify progress.md contains all 3 runs
        mgr = MemoryManager(self.memory_file)
        known_ids, run_count = mgr.load_known_ids()
        self.assertEqual(run_count, 3)
        self.assertEqual(len(known_ids), 5)  # 3 TODOs + 2 Commits


if __name__ == "__main__":
    unittest.main()
