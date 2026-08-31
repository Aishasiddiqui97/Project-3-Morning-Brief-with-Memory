#!/usr/bin/env python3
"""
Morning Brief with Memory (The Spine)
======================================
Concept 6: Unattended Schedule
Concept 12: The Spine

A persistent, scheduled morning briefing tool that inspects a repository for
open TODO comments and recent Git commits, generates a concise summary, and
maintains a durable memory spine in `progress.md` so subsequent runs never
repeat already-recorded findings.
"""

from __future__ import annotations

import argparse
import datetime
import logging
import os
import re
import signal
import subprocess
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Set, Tuple

# ---------------------------------------------------------------------------
# Constants and Defaults
# ---------------------------------------------------------------------------

DEFAULT_MEMORY_FILE = "progress.md"
DEFAULT_TODO_EXTENSIONS = {
    ".py", ".js", ".ts", ".jsx", ".tsx", ".java", ".c", ".cpp", ".h",
    ".hpp", ".cs", ".go", ".rs", ".rb", ".php", ".swift", ".kt", ".scala",
    ".sh", ".bash", ".zsh", ".bat", ".ps1", ".html", ".css", ".scss",
    ".yaml", ".yml", ".json", ".toml", ".sql", ".txt", ".md"
}

IGNORED_DIRS = {
    ".git", ".hg", ".svn", "__pycache__", ".pytest_cache", ".mypy_cache",
    ".venv", "venv", "env", "node_modules", "dist", "build", ".idea",
    ".vscode", ".tox", ".eggs", "*.egg-info"
}

TODO_PATTERN = re.compile(
    r'(?:#|//|/\*|\*|<!--|--|;)\s*(?:TODO|FIXME|BUG|HACK)(?:\s*\(.*?\))?\s*[:\-]?\s*(.+)',
    re.IGNORECASE
)

MEMORY_ID_TAG_PATTERN = re.compile(r'<!--\s*id:\s*(.+?)\s*-->')
MEMORY_FALLBACK_TODO_PATTERN = re.compile(r'-\s*\[TODO\]\s*`([^`:]+)(?::\d+)?`\s*:\s*(.+?)(?:\s*<!--.*-->)?$', re.IGNORECASE)
MEMORY_FALLBACK_COMMIT_PATTERN = re.compile(r'-\s*\[COMMIT\]\s*`([^`]+)`\s*:\s*(.+?)(?:\s*<!--.*-->)?$', re.IGNORECASE)

# ---------------------------------------------------------------------------
# Data Models
# ---------------------------------------------------------------------------

@dataclass
class Finding:
    """Represents a discovered item (TODO or Commit) with a stable identifier."""
    item_type: str  # 'TODO' or 'COMMIT'
    stable_id: str
    location: str   # e.g., 'src/auth.py:42' or commit short hash 'a1b2c3d'
    description: str
    extra: Dict[str, str] = field(default_factory=dict)

    def to_markdown(self) -> str:
        """Formats finding for markdown representation with embedded stable ID."""
        return (
            f"- [{self.item_type}] `{self.location}`: {self.description} "
            f"<!-- id: {self.stable_id} -->"
        )


@dataclass
class RunSummary:
    """Encapsulates the results of a single execution of the brief."""
    timestamp: datetime.datetime
    total_scanned_todos: int
    total_scanned_commits: int
    new_findings: List[Finding]
    skipped_count: int
    memory_spine_path: Path
    git_available: bool
    warnings: List[str] = field(default_factory=list)


# ---------------------------------------------------------------------------
# Memory Manager (The Spine)
# ---------------------------------------------------------------------------

class MemoryManager:
    """
    Manages the persistent memory spine in `progress.md`.
    
    Responsibilities:
    - Reads existing progress.md and extracts all previously recorded identifiers.
    - Appends new runs without overwriting past history.
    - Preserves historical records indefinitely.
    """

    def __init__(self, memory_file_path: Path):
        self.memory_file_path = memory_file_path

    def load_known_ids(self) -> Tuple[Set[str], int]:
        """
        Parses progress.md to retrieve all previously recorded finding IDs.
        
        Returns:
            Tuple of (Set of stable ID strings, Total count of past runs found)
        """
        known_ids: Set[str] = set()
        run_count = 0

        if not self.memory_file_path.exists():
            return known_ids, run_count

        try:
            content = self.memory_file_path.read_text(encoding="utf-8", errors="replace")
        except Exception as err:
            logging.warning(f"Could not read memory file {self.memory_file_path}: {err}")
            return known_ids, run_count

        for line in content.splitlines():
            line_str = line.strip()
            
            # Count run headers
            if line_str.startswith("## Run:"):
                run_count += 1

            # Primary: Extract explicit ID tags
            match = MEMORY_ID_TAG_PATTERN.search(line_str)
            if match:
                known_ids.add(match.group(1).strip())
                continue

            # Fallback 1: Markdown TODO format
            todo_match = MEMORY_FALLBACK_TODO_PATTERN.search(line_str)
            if todo_match:
                rel_path = todo_match.group(1).strip()
                text = todo_match.group(2).strip()
                normalized_id = f"TODO:{rel_path}:{normalize_text(text)}"
                known_ids.add(normalized_id)
                continue

            # Fallback 2: Markdown COMMIT format
            commit_match = MEMORY_FALLBACK_COMMIT_PATTERN.search(line_str)
            if commit_match:
                commit_hash = commit_match.group(1).strip().lower()
                known_ids.add(f"COMMIT:{commit_hash}")

        return known_ids, run_count

    def update_memory(self, summary: RunSummary) -> None:
        """
        Appends the current run's results to progress.md while preserving history.
        """
        timestamp_str = summary.timestamp.strftime("%Y-%m-%d %H:%M:%S")
        date_str = summary.timestamp.strftime("%Y-%m-%d")

        # Prepare initial header if file doesn't exist yet
        is_new_file = not self.memory_file_path.exists()
        header_text = ""
        if is_new_file:
            header_text = (
                "# Morning Brief Progress Memory (The Spine)\n\n"
                "This file serves as the persistent memory spine for the Morning Brief workflow.\n"
                "It maintains a durable chronological history of discovered repository activity\n"
                "(TODO items and Git commits) so subsequent runs recognize previously handled items.\n\n"
                "---\n\n"
            )

        # Build entry for this run
        lines: List[str] = []
        lines.append(f"## Run: {timestamp_str}\n")
        lines.append(f"### Summary")
        lines.append(f"- **Date:** {date_str}")
        lines.append(f"- **New Findings:** {len(summary.new_findings)}")
        lines.append(f"- **Previously Recorded (Skipped):** {summary.skipped_count}")
        lines.append(f"- **Total Scanned in Repo:** {summary.total_scanned_todos} TODOs, {summary.total_scanned_commits} Commits\n")

        if summary.warnings:
            lines.append("### Notices & Warnings")
            for w in summary.warnings:
                lines.append(f"- *Notice:* {w}")
            lines.append("")

        if summary.new_findings:
            lines.append("### New Findings Discovered")
            for finding in summary.new_findings:
                lines.append(finding.to_markdown())
            lines.append("")
        else:
            lines.append("### Status")
            lines.append("No new repository activity found. All scanned items were previously recorded.\n")

        lines.append("---\n")

        entry_text = "\n".join(lines)

        # Append atomically or create
        try:
            self.memory_file_path.parent.mkdir(parents=True, exist_ok=True)
            mode = "a" if not is_new_file else "w"
            with open(self.memory_file_path, mode, encoding="utf-8") as f:
                if is_new_file:
                    f.write(header_text)
                f.write(entry_text)
        except Exception as err:
            logging.error(f"Failed to write to memory spine at {self.memory_file_path}: {err}")
            raise


# ---------------------------------------------------------------------------
# Repository Inspector
# ---------------------------------------------------------------------------

class RepoInspector:
    """
    Inspects the repository directory for TODO comments and recent Git commits.
    """

    def __init__(
        self,
        repo_dir: Path,
        memory_file_path: Path,
        extensions: Optional[Set[str]] = None,
        commit_days: int = 1
    ):
        self.repo_dir = repo_dir.resolve()
        self.memory_file_path = memory_file_path.resolve()
        self.extensions = extensions or DEFAULT_TODO_EXTENSIONS
        self.commit_days = commit_days

    def scan_todos(self) -> Tuple[List[Finding], List[str]]:
        """
        Scans repository source files for TODO / FIXME comments.
        
        Returns:
            Tuple of (List of Finding objects, List of warning messages)
        """
        findings: List[Finding] = []
        warnings: List[str] = []

        if not self.repo_dir.exists():
            warnings.append(f"Target repository directory does not exist: {self.repo_dir}")
            return findings, warnings

        for root, dirs, files in os.walk(self.repo_dir):
            # Modify dirs in-place to avoid scanning ignored directories
            dirs[:] = [d for d in dirs if d not in IGNORED_DIRS and not d.startswith('.')]

            for file_name in files:
                file_path = Path(root) / file_name

                # Skip the progress.md file itself
                if file_path.resolve() == self.memory_file_path:
                    continue

                # Check file extension
                if file_path.suffix.lower() not in self.extensions and not file_name.endswith(('.md', '.txt')):
                    continue

                try:
                    rel_path = file_path.relative_to(self.repo_dir).as_posix()
                except ValueError:
                    rel_path = file_path.as_posix()

                # Read file safely with utf-8 and replacement for unusual encodings
                try:
                    with open(file_path, "r", encoding="utf-8", errors="replace") as f:
                        for line_num, line in enumerate(f, start=1):
                            match = TODO_PATTERN.search(line)
                            if match:
                                raw_text = match.group(1).strip()
                                # Clean up trailing comment tokens like */ or -->
                                clean_text = re.sub(r'(\*/|-->|\*/)$', '', raw_text).strip()
                                if not clean_text:
                                    continue

                                norm_text = normalize_text(clean_text)
                                stable_id = f"TODO:{rel_path}:{norm_text}"

                                findings.append(Finding(
                                    item_type="TODO",
                                    stable_id=stable_id,
                                    location=f"{rel_path}:{line_num}",
                                    description=clean_text,
                                    extra={"file": rel_path, "line": str(line_num)}
                                ))
                except (PermissionError, OSError) as err:
                    warnings.append(f"Could not read file '{rel_path}': {err}")

        return findings, warnings

    def scan_git_commits(self) -> Tuple[List[Finding], bool, List[str]]:
        """
        Inspects Git commits from the past N days.
        
        Returns:
            Tuple of (List of Finding objects, git_available boolean, List of warning messages)
        """
        findings: List[Finding] = []
        warnings: List[str] = []

        # Check if git is available and if this is a git repo
        try:
            check_proc = subprocess.run(
                ["git", "rev-parse", "--is-inside-work-tree"],
                cwd=self.repo_dir,
                capture_output=True,
                text=True,
                check=False
            )
            if check_proc.returncode != 0:
                warnings.append("Directory is not a Git repository. Git commit inspection skipped.")
                return findings, False, warnings
        except FileNotFoundError:
            warnings.append("Git executable not found on system PATH. Git commit inspection skipped.")
            return findings, False, warnings
        except Exception as err:
            warnings.append(f"Failed to check git repository status: {err}")
            return findings, False, warnings

        # Retrieve commits from recent days
        since_arg = f"--since={self.commit_days} days ago"
        cmd = [
            "git", "log",
            since_arg,
            "--pretty=format:%h%x09%s%x09%an%x09%ad",
            "--date=short"
        ]

        try:
            proc = subprocess.run(
                cmd,
                cwd=self.repo_dir,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                check=False
            )
            if proc.returncode != 0:
                # If git log returned non-zero (e.g. brand new repository with zero commits)
                return findings, True, warnings

            output = proc.stdout.strip()
            if not output:
                return findings, True, warnings

            for line in output.splitlines():
                parts = line.split("\t")
                if len(parts) >= 2:
                    short_hash = parts[0].strip()
                    subject = parts[1].strip()
                    author = parts[2].strip() if len(parts) > 2 else "Unknown"
                    date_str = parts[3].strip() if len(parts) > 3 else ""

                    stable_id = f"COMMIT:{short_hash.lower()}"
                    desc = f"{subject} (by {author})" if author != "Unknown" else subject

                    findings.append(Finding(
                        item_type="COMMIT",
                        stable_id=stable_id,
                        location=short_hash,
                        description=desc,
                        extra={"hash": short_hash, "author": author, "date": date_str}
                    ))

        except Exception as err:
            warnings.append(f"Error reading git commits: {err}")

        return findings, True, warnings


# ---------------------------------------------------------------------------
# Utility Functions
# ---------------------------------------------------------------------------

def normalize_text(text: str) -> str:
    """
    Normalizes TODO text to ensure stable comparison across whitespace variations.
    """
    cleaned = re.sub(r'^[:\-\s]+', '', text)
    cleaned = re.sub(r'\s+', ' ', cleaned).strip()
    return cleaned


def format_morning_brief(summary: RunSummary, known_count_before_run: int) -> str:
    """
    Generates a human-readable, well-formatted morning brief summary.
    """
    now_str = summary.timestamp.strftime("%Y-%m-%d %H:%M:%S")
    date_str = summary.timestamp.strftime("%Y-%m-%d")
    sep = "=" * 62
    subsep = "-" * 62

    lines = [
        sep,
        f"                 MORNING BRIEF - {date_str}",
        f"                 Execution Time: {now_str}",
        sep,
    ]

    new_count = len(summary.new_findings)
    todo_new = sum(1 for f in summary.new_findings if f.item_type == "TODO")
    commit_new = sum(1 for f in summary.new_findings if f.item_type == "COMMIT")

    if new_count > 0:
        lines.append(f"[*] STATUS: {new_count} NEW FINDING(S) DISCOVERED")
        lines.append(f"    (TODOs: {todo_new}, Commits: {commit_new})")
        lines.append(subsep)
        lines.append("[+] NEW FINDINGS:")
        for f in summary.new_findings:
            lines.append(f"  * [{f.item_type}] {f.location} - {f.description}")
    else:
        lines.append("[*] STATUS: NO NEW REPOSITORY ACTIVITY FOUND")
        lines.append(subsep)
        lines.append("  * All scanned items match existing memory in progress.md.")
        lines.append("  * Previously recorded items were skipped.")

    lines.append(subsep)
    lines.append("[-] PERSISTENT MEMORY (THE SPINE):")
    lines.append(f"  * Memory File: {summary.memory_spine_path.name}")
    lines.append(f"  * Previously Stored Items: {known_count_before_run}")
    lines.append(f"  * Current Run Skipped Items: {summary.skipped_count}")
    lines.append(f"  * Updated Total in Spine: {known_count_before_run + new_count}")

    if summary.warnings:
        lines.append(subsep)
        lines.append("[!] NOTICES:")
        for w in summary.warnings:
            lines.append(f"  * {w}")

    lines.append(sep)
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Morning Brief Workflow Engine
# ---------------------------------------------------------------------------

class MorningBriefEngine:
    """
    Orchestrates the entire Morning Brief execution:
    1. Read memory spine (progress.md)
    2. Inspect repository for TODOs & Commits
    3. Filter out already-known findings using stable identifiers
    4. Generate formatted Morning Brief
    5. Update memory spine with new findings
    """

    def __init__(self, repo_dir: Path, memory_file_path: Path, commit_days: int = 1):
        self.repo_dir = repo_dir
        self.memory_file_path = memory_file_path
        self.commit_days = commit_days
        self.memory_manager = MemoryManager(memory_file_path)
        self.inspector = RepoInspector(repo_dir, memory_file_path, commit_days=commit_days)

    def run_once(self, update_memory: bool = True) -> Tuple[RunSummary, str]:
        """
        Executes a single run of the morning brief.
        
        Returns:
            Tuple of (RunSummary, Formatted brief string)
        """
        now = datetime.datetime.now()
        all_warnings: List[str] = []

        # Step 1: Read memory spine
        known_ids, past_runs = self.memory_manager.load_known_ids()
        known_count_before = len(known_ids)

        # Step 2: Inspect repository
        todo_findings, todo_warnings = self.inspector.scan_todos()
        commit_findings, git_available, git_warnings = self.inspector.scan_git_commits()

        all_warnings.extend(todo_warnings)
        all_warnings.extend(git_warnings)

        all_findings = todo_findings + commit_findings

        # Step 3: Compare with memory spine & filter duplicates
        new_findings: List[Finding] = []
        skipped_count = 0
        seen_in_current_run: Set[str] = set()

        for finding in all_findings:
            if finding.stable_id in known_ids:
                skipped_count += 1
            elif finding.stable_id in seen_in_current_run:
                # Intra-run duplicate (e.g. identical TODO in same file)
                skipped_count += 1
            else:
                new_findings.append(finding)
                seen_in_current_run.add(finding.stable_id)

        # Step 4: Construct RunSummary
        summary = RunSummary(
            timestamp=now,
            total_scanned_todos=len(todo_findings),
            total_scanned_commits=len(commit_findings),
            new_findings=new_findings,
            skipped_count=skipped_count,
            memory_spine_path=self.memory_file_path,
            git_available=git_available,
            warnings=all_warnings
        )

        # Step 5: Update memory spine if requested
        if update_memory:
            self.memory_manager.update_memory(summary)

        # Step 6: Generate brief string
        brief_text = format_morning_brief(summary, known_count_before)
        return summary, brief_text


# ---------------------------------------------------------------------------
# Unattended Scheduler Loop
# ---------------------------------------------------------------------------

class UnattendedScheduler:
    """
    Provides unattended execution modes:
    - Interval-based loop (runs every N seconds/minutes)
    - Fixed daily scheduled time (runs every morning at HH:MM)
    """

    def __init__(self, engine: MorningBriefEngine):
        self.engine = engine
        self._stop_requested = False
        signal.signal(signal.SIGINT, self._handle_signal)
        signal.signal(signal.SIGTERM, self._handle_signal)

    def _handle_signal(self, signum, frame):
        print("\n[Scheduler] Stop signal received. Shutting down cleanly...")
        self._stop_requested = True

    def run_interval_loop(self, interval_seconds: int, max_runs: Optional[int] = None) -> None:
        """
        Runs the morning brief repeatedly with a fixed sleep interval.
        """
        print(f"[Scheduler] Starting unattended loop (Interval: {interval_seconds}s). Press Ctrl+C to stop.\n")
        run_number = 0

        while not self._stop_requested:
            run_number += 1
            print(f">>> [Run #{run_number}] Executing Morning Brief at {datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S')}...")
            
            try:
                summary, brief = self.engine.run_once(update_memory=True)
                print(brief)
            except Exception as err:
                print(f"[ERROR] Morning Brief encountered an error: {err}", file=sys.stderr)

            if max_runs and run_number >= max_runs:
                print(f"[Scheduler] Completed requested {max_runs} run(s). Exiting loop.")
                break

            print(f"[Scheduler] Sleeping for {interval_seconds} seconds until next run...\n")
            
            # Sleep with 1-second ticks so Ctrl+C responds immediately
            for _ in range(interval_seconds):
                if self._stop_requested:
                    break
                time.sleep(1)

        print("[Scheduler] Unattended loop terminated.")

    def run_daily_schedule(self, target_time_str: str) -> None:
        """
        Runs the morning brief once per day at a configured HH:MM time.
        """
        try:
            target_hour, target_minute = map(int, target_time_str.split(":"))
        except ValueError:
            print(f"[ERROR] Invalid time format '{target_time_str}'. Expected HH:MM (e.g. 08:00).")
            return

        print(f"[Scheduler] Configured daily scheduled morning brief for {target_time_str} every day.")
        print("[Scheduler] Unattended mode active. Press Ctrl+C to exit.\n")

        last_executed_date: Optional[datetime.date] = None

        while not self._stop_requested:
            now = datetime.datetime.now()
            today = now.date()

            # Check if it's time to run today
            if now.hour == target_hour and now.minute == target_minute and last_executed_date != today:
                print(f">>> [Daily Trigger] Running scheduled Morning Brief for {today}...")
                try:
                    summary, brief = self.engine.run_once(update_memory=True)
                    print(brief)
                    last_executed_date = today
                except Exception as err:
                    print(f"[ERROR] Morning Brief error during daily run: {err}", file=sys.stderr)

            time.sleep(15)  # Check every 15 seconds

        print("[Scheduler] Daily schedule stopped.")


# ---------------------------------------------------------------------------
# CLI Entry Point
# ---------------------------------------------------------------------------

def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Morning Brief with Memory (The Spine) - Unattended Repository Briefing System",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  # Standard single run:
  python morning_brief.py

  # Unattended continuous loop (every 60 seconds):
  python morning_brief.py --loop --interval 60

  # Scheduled daily morning brief at 08:00 AM:
  python morning_brief.py --schedule --time 08:00

  # Inspect a specific directory with custom memory file:
  python morning_brief.py --dir /path/to/repo --memory /path/to/progress.md
"""
    )
    parser.add_argument(
        "-d", "--dir",
        type=str,
        default=".",
        help="Path to repository root directory to inspect (default: current directory)."
    )
    parser.add_argument(
        "-m", "--memory",
        type=str,
        default=DEFAULT_MEMORY_FILE,
        help="Path to persistent memory spine markdown file (default: progress.md)."
    )
    parser.add_argument(
        "--days",
        type=int,
        default=1,
        help="Number of past days to inspect for Git commits (default: 1)."
    )
    parser.add_argument(
        "--loop",
        action="store_true",
        help="Run in continuous unattended loop mode."
    )
    parser.add_argument(
        "--interval",
        type=int,
        default=60,
        help="Interval in seconds between runs when using --loop (default: 60)."
    )
    parser.add_argument(
        "--schedule",
        action="store_true",
        help="Run in daily scheduled mode at a specific time."
    )
    parser.add_argument(
        "--time",
        type=str,
        default="08:00",
        help="Time of day (HH:MM) to trigger the brief when using --schedule (default: 08:00)."
    )
    parser.add_argument(
        "--max-runs",
        type=int,
        default=None,
        help="Maximum iterations for loop mode (useful for testing and automation)."
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Generate brief and inspect repo without updating progress.md."
    )
    parser.add_argument(
        "--status",
        action="store_true",
        help="Display current memory spine statistics without running a new scan."
    )

    return parser.parse_args()


def main() -> int:
    args = parse_args()

    repo_dir = Path(args.dir).resolve()
    memory_path = Path(args.memory)
    if not memory_path.is_absolute():
        memory_path = (repo_dir / memory_path).resolve()

    engine = MorningBriefEngine(
        repo_dir=repo_dir,
        memory_file_path=memory_path,
        commit_days=args.days
    )

    # Status check mode
    if args.status:
        mgr = MemoryManager(memory_path)
        known_ids, run_count = mgr.load_known_ids()
        print(f"\n[Memory Spine Status]")
        print(f"  File: {memory_path}")
        print(f"  Exists: {memory_path.exists()}")
        print(f"  Total Past Runs Recorded: {run_count}")
        print(f"  Total Unique Items Stored in Memory: {len(known_ids)}")
        if known_ids:
            print("\n  Stored IDs Sample:")
            for item in sorted(list(known_ids))[:10]:
                print(f"    * {item}")
            if len(known_ids) > 10:
                print(f"    ... and {len(known_ids) - 10} more.")
        print()
        return 0

    scheduler = UnattendedScheduler(engine)

    # Mode 1: Daily scheduled mode
    if args.schedule:
        scheduler.run_daily_schedule(args.time)
        return 0

    # Mode 2: Unattended Interval Loop mode
    if args.loop:
        scheduler.run_interval_loop(interval_seconds=args.interval, max_runs=args.max_runs)
        return 0

    # Mode 3: Single execution mode (Default)
    summary, brief = engine.run_once(update_memory=not args.dry_run)
    print(brief)
    return 0


if __name__ == "__main__":
    sys.exit(main())
