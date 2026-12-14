"""Sanity-check db/bc.sqlite and report anything that looks wrong.

Two jobs:
  * catch pipeline regressions (row counts collapsing, joins failing, impossible
    stat values) before a bad database gets used to answer questions;
  * surface genuine disagreements between sources, which are findings rather than
    bugs - where the wiki is stale or has a typo, that is worth knowing.

Exit code 1 if any FAIL check trips. WARN never fails the build.

Usage:
    python scripts/verify.py
"""

from __future__ import annotations

import json
import sqlite3
import sys

from common import DB, PARSED, log, read_json, write_json

PREV = DB / "_last_counts.json"

# Minimum rows we expect. Well below current values, so only a real collapse trips.
FLOORS = {
    "unit": 800,
    "unit_form": 2000,
    "unit_form_trait": 1000,
    "unit_form_ability": 1000,
    "talent": 500,
    "evolution_material": 1000,
    "rating": 700,
    "rating_change": 150,
    "doc": 9000,
    "enemy": 700,
    "enemy_trait": 700,
    "stage": 5000,
    "stage_enemy": 50000,
    "map": 1000,
    "cat_combo": 200,
    "cat_combo_member": 500,
    "unit_group": 700,
}

# Slices of a table that can collapse while the table total still looks
# healthy. Each happened in the v16.0 refresh: XSkull's cumulative list
# switched to "[SS]:" markers and parsed to nothing, Fandom renamed
# "Strategy" to "Strategy 1 (4 Crown)", and Miraheze re-linked talent bullets
# so most lost their effect text. They join the shrink check below too.
SLICES = {
    "rating[cumulative]": ("SELECT COUNT(*) FROM rating WHERE scope = 'cumulative'", 200),
    "rating[banner]": ("SELECT COUNT(*) FROM rating WHERE scope = 'banner'", 400),
    "doc[fandom]": ("SELECT COUNT(*) FROM doc WHERE source = 'fandom'", 4500),
    "doc[miraheze]": ("SELECT COUNT(*) FROM doc WHERE source = 'miraheze'", 3000),
    "doc[xskull]": ("SELECT COUNT(*) FROM doc WHERE source = 'xskull'", 400),
    "talent[with effect]": ("SELECT COUNT(*) FROM talent WHERE effect IS NOT NULL AND effect <> ''", 600),
}

results: list[tuple[str, str, str]] = []


def check(level: str, name: str, ok: bool, detail: str = "") -> None:
    results.append(("PASS" if ok else level, name, detail))


def main() -> None:
    db = DB / "bc.sqlite"
    if not db.exists():
        log("FATAL: no database. Run: python scripts/update.py")
        sys.exit(1)

    con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    q = lambda sql, *a: con.execute(sql, a).fetchall()  # noqa: E731
    one = lambda sql, *a: con.execute(sql, a).fetchone()[0]  # noqa: E731

    counts = {t: one(f"SELECT COUNT(*) FROM {t}") for t in FLOORS}
    for t, floor in FLOORS.items():
        check("FAIL", f"{t} has >= {floor} rows", counts[t] >= floor, f"got {counts[t]:,}")
    for name, (sql, floor) in SLICES.items():
        counts[name] = one(sql)
        check("FAIL", f"{name} has >= {floor} rows", counts[name] >= floor, f"got {counts[name]:,}")

    prev = read_json(PREV, {}) or {}
    for t, n in counts.items():
        if t in prev and n < prev[t] * 0.9:
            check("FAIL", f"{t} did not shrink >10%", False, f"{prev[t]:,} -> {n:,}")

    # --- structural integrity -------------------------------------------
    orphan_forms = one("SELECT COUNT(*) FROM unit_form f "
                       "LEFT JOIN unit u USING(unit_id) WHERE u.unit_id IS NULL")
    check("FAIL", "no unit_form rows without a unit", orphan_forms == 0, f"{orphan_forms} orphans")

    dup = one("SELECT COUNT(*) FROM (SELECT unit_id, form FROM unit_form "
              "GROUP BY unit_id, form HAVING COUNT(*) > 1)")
    check("FAIL", "no duplicate (unit_id, form)", dup == 0, f"{dup} duplicates")

    bad_dps = one("SELECT COUNT(*) FROM unit_form WHERE dps IS NULL OR dps < 0")
    check("FAIL", "no null/negative dps", bad_dps == 0, f"{bad_dps} rows")

    bad_hp = one("SELECT COUNT(*) FROM unit_form WHERE hp <= 0")
    check("FAIL", "no non-positive HP", bad_hp == 0, f"{bad_hp} rows")

    bad_cost = one("SELECT COUNT(*) FROM unit_form WHERE cost < 0")
    check("FAIL", "no negative cost", bad_cost == 0, f"{bad_cost} rows")

    # --- enemies and stages ----------------------------------------------
    orphan_spawn = one("SELECT COUNT(*) FROM stage_enemy se "
                       "LEFT JOIN enemy e USING(enemy_id) WHERE e.enemy_id IS NULL")
    check("FAIL", "every spawn points at a known enemy", orphan_spawn == 0,
          f"{orphan_spawn} rows")

    orphan_stage = one("SELECT COUNT(*) FROM stage_enemy se "
                       "LEFT JOIN stage s USING(stage_id) WHERE s.stage_id IS NULL")
    check("FAIL", "every spawn points at a known stage", orphan_stage == 0,
          f"{orphan_stage} rows")

    bad_mag = one("SELECT COUNT(*) FROM stage_enemy WHERE mag_hp <= 0 OR mag_atk <= 0")
    check("FAIL", "no non-positive stage magnification", bad_mag == 0, f"{bad_mag} rows")

    unnamed_enemy = one("SELECT COUNT(*) FROM enemy WHERE name_en IS NULL")
    check("WARN", "every enemy has an English name", unnamed_enemy == 0,
          f"{unnamed_enemy} without one")

    orphan_member = one("SELECT COUNT(*) FROM cat_combo_member cm "
                        "LEFT JOIN unit u USING(unit_id) WHERE u.unit_id IS NULL")
    check("WARN", "every combo member is a known unit", orphan_member == 0,
          f"{orphan_member} rows")

    # --- ratings join ----------------------------------------------------
    total_r = counts["rating"]
    unres_r = one("SELECT COUNT(*) FROM rating WHERE unit_id IS NULL")
    pct = 100 * (total_r - unres_r) / max(total_r, 1)
    check("FAIL", "ratings resolve to units >= 90%", pct >= 90, f"{pct:.1f}% ({unres_r} unresolved)")

    dangling = one("SELECT COUNT(*) FROM rating r LEFT JOIN unit u USING(unit_id) "
                   "WHERE r.unit_id IS NOT NULL AND u.unit_id IS NULL")
    check("FAIL", "no ratings pointing at unknown units", dangling == 0, f"{dangling} rows")

    # --- groups and icons (tier list maker) ----------------------------------
    no_banner = one("SELECT COUNT(*) FROM unit u WHERE u.rarity IN ('Uber Rare','Legend Rare')"
                    " AND u.wiki_title IS NOT NULL AND u.unit_id NOT IN"
                    " (SELECT unit_id FROM unit_group WHERE kind='banner')")
    check("FAIL", "every wiki-backed Uber/Legend has a banner", no_banner == 0, f"{no_banner} without")
    menu = one("SELECT COUNT(DISTINCT slug) FROM unit_group WHERE kind='category' AND section='menu'")
    check("FAIL", "all 10 non-Uber menu categories populated", menu == 10, f"{menu} of 10")
    no_icon = one("SELECT COUNT(*) FROM unit_form WHERE icon_path IS NULL")
    check("FAIL", "every form has an icon path", no_icon == 0, f"{no_icon} without")

    # --- FTS ---------------------------------------------------------------
    fts_n = one("SELECT COUNT(*) FROM doc_fts")
    check("FAIL", "FTS index matches doc table", fts_n == counts["doc"],
          f"doc={counts['doc']:,} fts={fts_n:,}")
    hits = one("SELECT COUNT(*) FROM doc_fts WHERE doc_fts MATCH 'ultra'")
    check("FAIL", "FTS search returns results", hits > 0, f"{hits} hits for 'ultra'")

    # --- cross-source agreement (findings, not failures) -------------------
    mapping = read_json(PARSED / "mappings.json", {}) or {}
    low = [k for k, v in (mapping.get("mapping") or {}).items() if not v.get("confident")]
    check("WARN", "all trait/ability codes confidently mapped", not low, f"{len(low)} unsure: {low[:5]}")

    items = read_json(PARSED / "items.json", {}) or {}
    bad_items = items.get("low_confidence") or []
    check("WARN", "all evolution item IDs confidently named", not bad_items,
          f"{len(bad_items)} below 98%: {bad_items}")

    ratings = read_json(PARSED / "ratings_resolved.json", {}) or {}
    unres_names = ratings.get("unresolved_names") or []
    check("WARN", "every XSkull name maps to a unit", not unres_names,
          f"{len(unres_names)} need a ruling - see user/unresolved_units.md")

    ultra_no_cost = one(
        "SELECT COUNT(*) FROM unit WHERE has_ultra_form=1 AND unit_id NOT IN "
        "(SELECT unit_id FROM evolution_material WHERE to_form='ultra')"
    )
    check("WARN", "every Ultra Form has a material cost", ultra_no_cost == 0,
          f"{ultra_no_cost} without one")

    # --- report -----------------------------------------------------------
    log("")
    fails = warns = 0
    for level, name, detail in results:
        if level == "PASS":
            log(f"  PASS  {name}" + (f"  ({detail})" if detail else ""))
        elif level == "WARN":
            warns += 1
            log(f"  WARN  {name}  -> {detail}")
        else:
            fails += 1
            log(f"  FAIL  {name}  -> {detail}")

    log("")
    log("  Row counts: " + ", ".join(f"{t}={n:,}" for t, n in counts.items()))
    for k, v in q("SELECT key, value FROM meta ORDER BY key"):
        log(f"  meta: {k} = {v}")

    # A failed build must not become the baseline, or rerunning it would pass
    # the shrink check against its own bad numbers.
    if not fails:
        write_json(PREV, counts)
    log(f"\n[verify] {len(results) - fails - warns} passed, {warns} warnings, {fails} failures")
    if fails:
        log("[verify] FAILED - do not trust this database until the above is fixed")
        sys.exit(1)


if __name__ == "__main__":
    main()
