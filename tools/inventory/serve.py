"""Local checklist for recording which units you actually own.

Units come from XSkull's cumulative tier list (/current-tier-list), grouped by
tier so the ones worth thinking about are at the top. For each unit you set:

    Owned . True Form . Ultra Form . Talents . Ultra Talents . Boosted

Checkboxes only appear where they are possible - a unit with no Ultra Form has no
Ultra Form box - which is read from the database rather than shown blindly.

Answers are written to user/inventory.yaml and reloaded on the next run, so
adding a new banner later only means ticking the new arrivals.

    python tools/inventory/serve.py           # opens a browser
    python tools/inventory/serve.py --no-open
    python tools/inventory/serve.py --cli     # terminal fallback
"""

from __future__ import annotations

import argparse
import json
import sqlite3
import sys
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))

from common import DB, USER, log  # noqa: E402

INVENTORY = USER / "inventory.yaml"
HTML = Path(__file__).parent / "index.html"

FIELDS = ["owned", "true_form", "ultra_form", "talents", "ultra_talents", "boosted"]

# Levels implied by the flags, per the user's convention. Highest applicable wins,
# and an explicitly typed level always overrides. Stored with level_source so
# downstream queries know whether a number was stated or inferred.
IMPLIED_LEVEL = [("ultra_form", 60), ("boosted", 50), ("owned", 30)]


def implied_level(vals: dict) -> int | None:
    for field, lvl in IMPLIED_LEVEL:
        if vals.get(field):
            return lvl
    return None


def load_units() -> list[dict]:
    db = DB / "bc.sqlite"
    if not db.exists():
        print(f"No database at {db}. Run: python scripts/update.py", file=sys.stderr)
        sys.exit(1)
    con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    rows = con.execute(
        """
        -- Label with the name XSkull uses, since that is what you recognise from
        -- the tier list. unit.name_en is the *first form* name ("Squire Luno"),
        -- which is often not what anyone calls the unit ("Lunos").
        SELECT r.unit_id,
               r.display_name AS name,
               u.name_en AS canonical_name,
               MIN(r.tier_rank) AS tier_rank,
               u.rarity,
               u.has_true_form, u.has_ultra_form, u.has_talents, u.has_ultra_talent,
               u.max_base_level, u.max_plus_level,
               (SELECT tier FROM rating r2
                 WHERE r2.unit_id = r.unit_id AND r2.scope='cumulative'
                 ORDER BY r2.tier_rank LIMIT 1) AS best_tier
        FROM rating r
        LEFT JOIN unit u ON u.unit_id = r.unit_id
        WHERE r.scope = 'cumulative' AND r.unit_id IS NOT NULL AND r.variant = 'base'
        GROUP BY r.unit_id
        ORDER BY tier_rank, name
        """
    ).fetchall()
    return [dict(r) for r in rows]


def load_inventory() -> dict:
    if not INVENTORY.exists():
        return {}
    data = yaml.safe_load(INVENTORY.read_text(encoding="utf-8")) or {}
    state = {}
    for k, v in (data.get("units") or {}).items():
        v = dict(v or {})
        # An implied level is recomputed from the flags every save, so drop it on
        # load - otherwise it would come back looking like one you typed and
        # would stop tracking the checkboxes.
        if v.pop("level_source", None) != "explicit":
            v.pop("level", None)
        state[int(k)] = v
    return state


def save_inventory(state: dict, units: list[dict]) -> int:
    by_id = {u["unit_id"]: u for u in units}
    out: dict[int, dict] = {}
    for uid, raw in sorted(state.items()):
        vals = {k: bool(v) for k, v in raw.items() if k in FIELDS and v}
        if not vals:
            continue
        rec = {"name": by_id.get(uid, {}).get("name", "?")}
        rec.update(vals)
        explicit = raw.get("level")
        if isinstance(explicit, int) and explicit > 0:
            rec["level"] = explicit
            rec["level_source"] = "explicit"
        else:
            lvl = implied_level(vals)
            if lvl:
                rec["level"] = lvl
                rec["level_source"] = "implied"
        out[uid] = rec

    INVENTORY.parent.mkdir(parents=True, exist_ok=True)
    header = (
        "# What you own. Written by tools/inventory/serve.py; safe to hand-edit.\n"
        "# Flags: owned, true_form, ultra_form, talents, ultra_talents, boosted.\n"
        "# Units you do not own are simply absent.\n"
        "#\n"
        "# level_source: implied  = derived from the flags, using the convention\n"
        "#                          owned -> 30, boosted -> 50, ultra_form -> 60\n"
        "#                          (highest applicable wins)\n"
        "# level_source: explicit = a level typed in by hand; always wins.\n"
    )
    INVENTORY.write_text(
        header + yaml.safe_dump({"units": out}, sort_keys=True, allow_unicode=True),
        encoding="utf-8",
    )
    return len(out)


class Handler(BaseHTTPRequestHandler):
    units: list[dict] = []
    state: dict = {}

    def log_message(self, *a):  # keep the console clean
        pass

    def _send(self, code, body: bytes, ctype="application/json"):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path.startswith("/data"):
            payload = {
                "units": self.units,
                "state": {str(k): v for k, v in self.state.items()},
                "fields": FIELDS,
            }
            self._send(200, json.dumps(payload).encode("utf-8"))
        elif self.path in ("/", "/index.html"):
            self._send(200, HTML.read_bytes(), "text/html; charset=utf-8")
        else:
            self._send(404, b"{}")

    def do_POST(self):
        n = int(self.headers.get("Content-Length", 0))
        body = json.loads(self.rfile.read(n) or b"{}")
        Handler.state = {int(k): v for k, v in (body.get("state") or {}).items()}
        saved = save_inventory(Handler.state, self.units)
        self._send(200, json.dumps({"ok": True, "owned": saved,
                                    "path": str(INVENTORY)}).encode("utf-8"))


def run_cli(units, state):
    print("Enter: y = owned, n/blank = not owned, q = save and quit.")
    print("After 'y' you'll be asked about the forms that unit actually has.\n")
    for u in units:
        cur = state.get(u["unit_id"], {})
        mark = "*" if cur.get("owned") else " "
        ans = input(f"[{mark}] {u['best_tier'] or '?':>3}  {u['name']}: ").strip().lower()
        if ans == "q":
            break
        if ans not in ("y", "yes"):
            if ans in ("n", "no"):
                state.pop(u["unit_id"], None)
            continue
        rec = {"owned": True}
        for field, flag in (
            ("true_form", "has_true_form"), ("ultra_form", "has_ultra_form"),
            ("talents", "has_talents"), ("ultra_talents", "has_ultra_talent"),
        ):
            if u.get(flag):
                rec[field] = input(f"      {field.replace('_', ' ')}? [y/N] ").strip().lower() in ("y", "yes")
        rec["boosted"] = input("      boosted? [y/N] ").strip().lower() in ("y", "yes")
        state[u["unit_id"]] = rec
    n = save_inventory(state, units)
    print(f"\nSaved {n} units to {INVENTORY}")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--port", type=int, default=8731)
    ap.add_argument("--no-open", action="store_true")
    ap.add_argument("--cli", action="store_true")
    args = ap.parse_args()

    units = load_units()
    state = load_inventory()
    log(f"[inventory] {len(units)} units from the cumulative tier list")
    log(f"[inventory] {len(state)} already recorded in {INVENTORY}")

    if args.cli:
        run_cli(units, state)
        return

    Handler.units, Handler.state = units, state
    srv = HTTPServer(("127.0.0.1", args.port), Handler)
    url = f"http://127.0.0.1:{args.port}/"
    log(f"[inventory] open {url}   (Ctrl+C when finished - your work saves as you click)")
    if not args.no_open:
        threading.Timer(0.5, lambda: webbrowser.open(url)).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        log(f"\n[inventory] stopped. Inventory is in {INVENTORY}")


if __name__ == "__main__":
    main()
