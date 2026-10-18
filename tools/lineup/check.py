"""Evaluate lineups in the terminal: live combos, near misses, coverage, warnings.

    python tools/lineup/check.py 4_crown_sol             # every lineup in the set
    python tools/lineup/check.py 4_crown_sol --near      # also list near-miss combos
    python tools/lineup/check.py --units 21,37,312,431 --restriction 4crown

`--units` takes up to ten unit ids, page 1 first; each is placed in its highest
non-Ultra form. Append :ultra, :true, :evolved or :normal to pick a form, and
+t to turn talents on (e.g. 25:true+t).
"""

from __future__ import annotations

import argparse
import sys

import engine


def parse_units(spec: str, units: dict[int, dict]) -> dict:
    slots = []
    for tok in [t for t in spec.split(",") if t.strip()]:
        talents = tok.endswith("+t")
        tok = tok[:-2] if talents else tok
        uid, _, form = tok.partition(":")
        u = units[int(uid)]
        if not form:
            forms = [f["form"] for f in u["forms"] if f["form"] != "ultra"]
            form = forms[-1] if forms else u["forms"][0]["form"]
        slots.append({"unit_id": int(uid), "form": form, "talents": talents})
    return {"name": "command line", "slots": slots}


def report(lu: dict, restriction: str, cat: dict, units: dict[int, dict], near: bool) -> None:
    combos = {c["id"]: c for c in cat["combos"]}
    ev = engine.evaluate(lu, restriction, units, cat["combos"])
    print(f"\n== {lu.get('name')}")
    for row, label in ((range(0, 5), "page 1"), (range(5, 10), "page 2")):
        names = []
        for i in row:
            s = ev["slots"][i]
            if s and "error" not in s:
                names.append(f"{s['name']} [{s['unit_id']}] {s['cost_ch2']}c" + ("" if s["deployable"] else " (combo only)"))
        print(f"  {label}: " + (", ".join(names) or "empty"))
    for e in ev["effects"]:
        names = ", ".join(combos[c]["name"] for c in e["combos"])
        print(f"  + {e['effect']} +{e['applied']:g}  ({names})")
    if not ev["effects"]:
        print("  no combos active")
    cov = ev["coverage"]
    print("  targets:", ", ".join(t for t, v in cov["traits"].items() if v) or "none")
    print("  immune:", ", ".join(f"{k} x{len(v)}" for k, v in cov["immunities"].items() if v) or "none")
    for w in ev["warnings"]:
        if "cannot be deployed under" not in w:
            print("  !", w)
    if near:
        for c in ev["near"]:
            gaps = ([f"add {units[m['unit_id']]['name']}" for m in c["missing"] if m["unit_id"] in units]
                    + [f"raise {units[m['unit_id']]['name']} to {engine.tl.FORMS[m['form_idx']]}" for m in c["upgrade"]]
                    + [f"move {units[m['unit_id']]['name']} to page 1" for m in c["move"]])
            print(f"  ~ {c['name']} ({c['effect']} {c['level']}): " + "; ".join(gaps))


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("slug", nargs="?", help="a folder under lineups/")
    ap.add_argument("--units", help="comma-separated unit ids instead of a saved set")
    ap.add_argument("--restriction", choices=sorted(engine.RESTRICTIONS), default=None)
    ap.add_argument("--near", action="store_true", help="list combos one or two changes away")
    args = ap.parse_args()
    if sys.stdout.encoding and sys.stdout.encoding.lower() != "utf-8":
        sys.stdout.reconfigure(encoding="utf-8")

    cat = engine.load_catalog()
    units = {u["id"]: u for u in cat["units"]}
    if args.units:
        report(parse_units(args.units, units), args.restriction or "none", cat, units, args.near)
        return
    if not args.slug:
        ap.error("name a lineup set or pass --units")
    data = engine.load_set(args.slug)
    restriction = args.restriction or data.get("restriction", "none")
    print(f"{data.get('title')}  ({engine.RESTRICTIONS[restriction]['label']})")
    for lu in data["lineups"]:
        report(lu, restriction, cat, units, args.near)


if __name__ == "__main__":
    main()
