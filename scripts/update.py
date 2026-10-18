"""Refresh everything and rebuild the database. The only command you need.

    python scripts/update.py              # fetch what changed, reparse, reload, verify
    python scripts/update.py --no-fetch   # reparse and reload from raw/ only
    python scripts/update.py --fetch-only # just refresh raw/

Fetching is incremental: the wikis are compared by revision ID and XSkull's pages
by content hash, so a routine run usually transfers almost nothing.
"""

from __future__ import annotations

import argparse
import subprocess
import sys
import time
from pathlib import Path

from common import DB, ROOT, log, read_json

PY = sys.executable
SCRIPTS = Path(__file__).parent

FETCH = [
    ("fetch_bcinfo.py", []),
    ("fetch_wiki.py", ["miraheze"]),
    ("fetch_wiki.py", ["fandom"]),
    ("fetch_tierlist.py", []),
]
BUILD = [
    ("parse_wiki.py", []),
    ("derive_mappings.py", []),
    ("derive_items.py", []),
    ("parse_bcinfo.py", []),
    ("derive_talents.py", []),
    ("parse_world.py", []),
    ("parse_fandom.py", []),
    ("parse_tierlist.py", []),
    ("resolve_ratings.py", []),
    ("parse_groups.py", []),
    ("load_db.py", []),
]


def run(script: str, args: list[str]) -> None:
    label = f"{script} {' '.join(args)}".strip()
    log(f"\n{'=' * 70}\n>>> {label}\n{'=' * 70}")
    t0 = time.time()
    r = subprocess.run([PY, str(SCRIPTS / script), *args], cwd=str(ROOT))
    if r.returncode != 0:
        log(f"\n[update] {label} FAILED (exit {r.returncode}) - stopping.")
        sys.exit(r.returncode)
    log(f"[update] {label} ok ({time.time() - t0:.1f}s)")


def snapshot() -> dict:
    return read_json(DB / "_last_counts.json", {}) or {}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--no-fetch", action="store_true", help="skip network, rebuild from raw/")
    ap.add_argument("--fetch-only", action="store_true", help="refresh raw/ and stop")
    args = ap.parse_args()

    before = snapshot()
    t0 = time.time()

    if not args.no_fetch:
        for s, a in FETCH:
            run(s, a)
    if args.fetch_only:
        log("\n[update] fetch complete.")
        return

    for s, a in BUILD:
        run(s, a)

    log(f"\n{'=' * 70}\n>>> verify.py\n{'=' * 70}")
    verified = subprocess.run([PY, str(SCRIPTS / "verify.py")], cwd=str(ROOT)).returncode

    after = snapshot()
    log(f"\n{'=' * 70}\n  UPDATE SUMMARY  ({time.time() - t0:.0f}s)\n{'=' * 70}")
    if before:
        for k in sorted(set(before) | set(after)):
            b, a_ = before.get(k, 0), after.get(k, 0)
            if b != a_:
                log(f"  {k:<22} {b:>8,} -> {a_:>8,}  ({a_ - b:+,})")
        if all(before.get(k) == after.get(k) for k in set(before) | set(after)):
            log("  no row counts changed since the last run")
    else:
        for k in sorted(after):
            log(f"  {k:<22} {after[k]:>8,}")

    if verified != 0:
        log("\n  VERIFICATION FAILED - see the FAIL lines above.")
        sys.exit(verified)
    log(f"\n  Database ready: {DB / 'bc.sqlite'}")


if __name__ == "__main__":
    main()
