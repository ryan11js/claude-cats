"""Plan a lineup for one stage in the terminal. See planner.py for how.

    python tools/lineup/plan.py "Rickety Coaster"
    python tools/lineup/plan.py "Rickety Coaster" --crown 1 --ubers 4
    python tools/lineup/plan.py 35003 --save stage_plans
"""

from __future__ import annotations

import argparse
import sys

import engine
import planner


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("stage", help="stage name (or part of it) or stage id")
    ap.add_argument("--crown", type=int, help="crown difficulty; defaults to the highest the map has")
    ap.add_argument("--ubers", type=int, default=0, help="Uber carry: most Ubers/Legends to deploy (0-10)")
    ap.add_argument("--save", metavar="SET", help="append the plan to lineups/<SET>/lineups.json")
    a = ap.parse_args()

    hits = planner.find_stages(a.stage, 10)
    if not hits:
        sys.exit(f"No stage matches {a.stage!r}")
    exact = [h for h in hits if (h["name"] or "").lower() == a.stage.lower()] or hits
    if len(exact) > 1 and not a.stage.isdigit():
        print("Several stages match; using the first. Others:")
        for h in exact[1:]:
            print(f"  {h['stage_id']:>6}  {h['name']}  ({h['map']})")
    st = exact[0]
    res = planner.plan(st["stage_id"], a.crown, a.ubers)
    s = res["stage"]

    print(f"\n{s['name']}  -  {s['map']}  (stage {s['stage_id']})")
    print(f"crown {s['crown']}/{s['crowns']} at {s['crown_mag']}%, restriction {res['restriction']}, "
          f"Uber carry {res['uber_cap']}, base HP {s['base_hp']:,}")
    print("\nThreats (magnified):")
    for e in res["enemies"][:10]:
        tag = " BOSS" if e.get("boss") else ""
        print(f"  {e['weight']:>4.0%}  {e['name']:<24} HP {e['hp']:>10,}  DPS {e['dps']:>7,}  range {e['range']:>4}"
              f"  {'/'.join(e['traits']) or '-':<18} {', '.join(e['abilities'][:4])}{tag}")
    print("  by trait: " + ", ".join(f"{t} {w:.0%}" for t, w in s["trait_weight"].items()))
    if s["hazards"]:
        print("  hazards:  " + ", ".join(f"{h} {w:.0%}" for h, w in s["hazards"].items()))

    units = {u["id"]: u for u in engine.load_catalog()["units"]}
    print("\nLineup:")
    for i, sl in enumerate(res["lineup"]["slots"]):
        if i == 5:
            print("  -- page 2 --")
        if not sl:
            print(f"  {i + 1:>2}. (empty)")
            continue
        u = units[sl["unit_id"]]
        name = engine._form(u, sl["form"]).get("name") or u["name"]
        print(f"  {i + 1:>2}. {name:<28} [{sl['unit_id']}] {sl['form']}{' +T' if sl['talents'] else ''}  {sl['note']}")
    print("\nCombos: " + (", ".join(res["active_combos"]) or "none"))
    for n in res["combos"]:
        print("  " + n)
    for w in res["warnings"]:
        if "cannot be deployed" not in w:
            print("  ! " + w)
    if s.get("guide"):
        print(f"\nFandom ({s['guide']['section']}): {s['guide']['text'][:500]}...")

    if a.save:
        try:
            data = engine.load_set(a.save)
        except FileNotFoundError:
            data = engine.new_set(a.save.replace("_", " ").title(), res["restriction"])
            data["lineups"] = []
        data["lineups"].append(res["lineup"])
        print(f"\nSaved to {engine.save_set(a.save, data)}")


if __name__ == "__main__":
    main()
