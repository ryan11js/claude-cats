"""Clone or refresh battlecatsinfo - our source of truth for every number.

github.com/battlecatsinfo/battlecatsinfo.github.io is MIT licensed and ~15 MB.
Its data/ directory holds the full game database as TSV + JSON: per-form unit
stats, talents and ultra talents, True/Ultra Form material costs, level and XP
curves, enemies, stages, gacha pools and item names.

Its prose is Traditional Chinese - that is fine, it supplies numbers and the
wikis supply English prose. English names come from tcat.tsv / tenemy.tsv.

Usage:
    python scripts/fetch_bcinfo.py
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

from common import RAW, log, read_json, save_source_manifest, write_json

REPO = "https://github.com/battlecatsinfo/battlecatsinfo.github.io.git"
CLONE_DIR = RAW / "bcinfo" / "repo"
DATA_DIR = RAW / "bcinfo" / "data"

# The parsing logic we need to port lives in these files; snapshot them so the
# decoders can be checked against their source without a network round trip.
LOGIC_FILES = [
    "template/js/unit.mjs",
    "template/js/cat_stat_table.mjs",
    "js/unit.js",
]


def find_git() -> str:
    for cand in (
        shutil.which("git"),
        r"C:\Program Files\Git\cmd\git.exe",
        r"C:\Program Files (x86)\Git\cmd\git.exe",
    ):
        if cand and Path(cand).exists():
            return cand
    log("FATAL: git not found. Install with: winget install Git.Git")
    sys.exit(1)


def run_git(git: str, *args: str, cwd: Path | None = None) -> str:
    r = subprocess.run(
        [git, *args],
        cwd=str(cwd) if cwd else None,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if r.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)} failed:\n{r.stderr.strip()}")
    return r.stdout.strip()


def main() -> None:
    git = find_git()
    CLONE_DIR.parent.mkdir(parents=True, exist_ok=True)

    if (CLONE_DIR / ".git").exists():
        log("[bcinfo] repo present, pulling...")
        run_git(git, "fetch", "--depth", "1", "origin", "master", cwd=CLONE_DIR)
        run_git(git, "reset", "--hard", "origin/master", cwd=CLONE_DIR)
    else:
        log(f"[bcinfo] cloning {REPO} ...")
        if CLONE_DIR.exists():
            shutil.rmtree(CLONE_DIR, ignore_errors=True)
        # Shallow single-branch clone: we want the current data, not 8 years of history.
        run_git(git, "clone", "--depth", "1", "--branch", "master", REPO, str(CLONE_DIR))

    commit = run_git(git, "log", "-1", "--format=%H %cI %s", cwd=CLONE_DIR)
    log(f"[bcinfo] at {commit}")

    src = CLONE_DIR / "data"
    if not src.is_dir():
        log("FATAL: expected data/ directory in the clone; repo layout may have changed.")
        sys.exit(1)

    # Snapshot data/ into raw/bcinfo/data so parsers never read from a git
    # working tree that a later pull could move under them.
    if DATA_DIR.exists():
        shutil.rmtree(DATA_DIR)
    shutil.copytree(src, DATA_DIR)

    logic_dir = RAW / "bcinfo" / "logic"
    logic_dir.mkdir(parents=True, exist_ok=True)
    for rel in LOGIC_FILES:
        p = CLONE_DIR / rel
        if p.exists():
            shutil.copy2(p, logic_dir / p.name)

    files = sorted(f for f in os.listdir(DATA_DIR) if (DATA_DIR / f).is_file())
    total = sum((DATA_DIR / f).stat().st_size for f in files)
    log(f"[bcinfo] snapshotted {len(files)} data files ({total / 1e6:.1f} MB)")

    config = read_json(DATA_DIR / "config.json", default={}) or {}
    log(f"[bcinfo] game version: {config}")

    entry = {
        "commit": commit.split()[0],
        "committed_at": commit.split()[1] if len(commit.split()) > 1 else None,
        "config": config,
        "files": len(files),
        "bytes": total,
    }
    save_source_manifest("bcinfo", entry)
    write_json(RAW / "bcinfo" / "_snapshot.json", entry)
    log("[bcinfo] done")


if __name__ == "__main__":
    main()
