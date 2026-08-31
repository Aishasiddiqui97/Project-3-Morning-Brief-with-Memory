# Project 3 — Morning Brief with Memory

An automated, scheduled morning briefing system for software repositories featuring a durable persistent memory spine.

---

## 1. Purpose & Core Concepts

This project implements two fundamental systems engineering patterns:

* **Concept 6 — Unattended Schedule:** A loop mechanism that runs autonomously at configured time intervals or specific daily morning hours without requiring human intervention or interactive prompts.
* **Concept 12 — The Spine:** A persistent file (`progress.md`) that serves as the durable memory backbone of the workflow. The system reads its memory spine at startup, recognizes what has already been logged, and only reports genuinely new repository activity.

---

## 2. Architecture & How It Works

```text
       ┌───────────────────────────────┐
       │   Scheduler / Loop Trigger    │
       └──────────────┬────────────────┘
                      │
                      ▼
       ┌───────────────────────────────┐
       │    Read progress.md (Spine)   │  <── Load previously recorded stable IDs
       └──────────────┬────────────────┘
                      │
                      ▼
       ┌───────────────────────────────┐
       │      Inspect Repository       │  <── Collect TODO comments & recent Git commits
       └──────────────┬────────────────┘
                      │
                      ▼
       ┌───────────────────────────────┐
       │   Compare & Deduplicate       │  <── Filter out items already in memory
       └──────────────┬────────────────┘
                      │
                      ▼
       ┌───────────────────────────────┐
       │    Generate Morning Brief     │  <── Print human-readable summary
       └──────────────┬────────────────┘
                      │
                      ▼
       ┌───────────────────────────────┐
       │    Update progress.md         │  <── Append new findings (Preserve history)
       └───────────────────────────────┘
```

---

## 3. Persistent Memory: `progress.md` (The Spine)

The file `progress.md` acts as the single source of truth and chronological record for all discovery runs:

1. **Deterministic Deduplication:** Items are tracked using stable identifiers:
   - **TODOs:** `TODO:<relative_file_path>:<normalized_todo_text>`
   - **Commits:** `COMMIT:<commit_short_hash>`
2. **Non-Destructive Appending:** Every run appends its findings to `progress.md` with timestamps. Previous entries and history are **never overwritten or erased**.
3. **Graceful Initialization:** If `progress.md` does not exist on the first run, the script creates it with a descriptive header and logs the initial findings.

---

## 4. How to Run (Terminal Guide)

> **Note for Terminal / PowerShell users:** Type only the command (do not include markdown code block characters like ` ```bash `).

### A. Single Run (Default)
Executes once, prints the morning brief to the terminal, and updates `progress.md`:
```bash
python morning_brief.py
```

### B. View Memory Spine Status
Inspect total runs, stored items, and IDs recorded in memory:
```bash
python morning_brief.py --status
```

### C. Unattended Loop Mode (Concept 6)
Runs continuously in an automated loop at a set interval (e.g., every 30 seconds):
```bash
python morning_brief.py --loop --interval 30
```
*(Press `Ctrl+C` at any time to cleanly stop the loop).*

### D. Daily Scheduled Morning Mode
Runs unattended in the background and triggers every morning at a specified time (e.g., 08:00 AM):
```bash
python morning_brief.py --schedule --time 08:00
```

### E. Dry Run (No Disk Write)
Generates the morning brief without modifying `progress.md`:
```bash
python morning_brief.py --dry-run
```

### F. Target a Custom Directory / Custom Memory File
```bash
python morning_brief.py --dir /path/to/repo --memory /path/to/custom_memory.md
```

---

## 5. Two-Run Memory Demonstration (Proof of Memory)

To prove that the persistent memory spine works correctly:

### Step 1: Initial Run
Run the brief on your repository:
```bash
python morning_brief.py
```
**Output:** Discovers initial TODOs and Git commits, reports them under `[+] NEW FINDINGS`, and stores them in `progress.md`.

### Step 2: Second Run (Zero Changes)
Run the exact same command again:
```bash
python morning_brief.py
```
**Output:**
```text
==============================================================
                 MORNING BRIEF - 2026-09-01
==============================================================
[*] STATUS: NO NEW REPOSITORY ACTIVITY FOUND
--------------------------------------------------------------
  * All scanned items match existing memory in progress.md.
  * Previously recorded items were skipped.
--------------------------------------------------------------
[-] PERSISTENT MEMORY (THE SPINE):
  * Memory File: progress.md
  * Previously Stored Items: 13
  * Current Run Skipped Items: 13
  * Updated Total in Spine: 13
==============================================================
```
Notice that previous findings are **skipped and not repeated**.

### Step 3: Add a New Finding
Add a new TODO comment to any source file (e.g., `src/auth.py`):
```python
# TODO: Add two-factor authentication support
```
Then run the script again:
```bash
python morning_brief.py
```
**Output:** Only reports the **1 new TODO** under `[+] NEW FINDINGS`, while skipping all previously recorded items.

### Step 4: Inspect `progress.md`
Open `progress.md`. You will see all runs chronologically preserved, demonstrating that the second run built upon the memory of the first run without destroying history.

---

## 6. Error Handling & Edge Cases

The script is built with Python standard libraries and includes robust handling for:
* **Missing Memory File:** Automatically created on the first run.
* **Non-Git Repositories:** Logs a notice and seamlessly proceeds with TODO scanning without crashing.
* **Corrupted or Missing Files:** Gracefully handled with descriptive warnings.
* **File Encodings:** Uses UTF-8 with automatic fallback and replacement characters for unusual encodings.
* **Binary Files:** Safely ignored.
* **Duplicate TODOs within Same File:** Deduplicated to avoid redundant log entries.

---

## 7. Running the Automated Test Suite

To run all unit and end-to-end integration tests:

```bash
python test_morning_brief.py
```

All 5 tests verify:
1. Memory initialization and non-destructive appending.
2. TODO extraction across various comment styles (`#`, `//`, `/* */`).
3. Non-Git repository fallback handling.
4. Multi-run end-to-end lifecycle and duplicate prevention.
