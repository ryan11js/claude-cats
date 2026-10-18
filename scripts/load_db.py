"""Build db/bc.sqlite from everything in parsed/.

Numbers come from battlecatsinfo, prose from the two wikis, names for talents and
items from the derived mapping files. The DB is built into a temporary file and
only swapped into place at the end, so a failed run never leaves a half-loaded
database behind.

Usage:
    python scripts/load_db.py
"""

from __future__ import annotations

import json
import os
import re
import sqlite3
from pathlib import Path

import yaml

from common import DB, PARSED, USER, load_all_manifests, log, read_json

SCHEMA = Path(__file__).parent / "schema.sql"
FORM_IDX = {"normal": 0, "evolved": 1, "true": 2, "ultra": 3}

METRICS = [
    ("dps", "30 * sum(attack_power) / attack_frequency_frames",
     "Damage per second at level 1. Ported from battlecatsinfo unit.mjs.",
     "game-accurate"),
    ("dps_at_max", "dps * level_multiplier(max_base + max_plus)",
     "DPS at the unit's maximum level, the state XSkull rates units in.",
     "game-accurate"),
    ("level_multiplier", "0.8 + sum over 10-level bands of min(lv-n,10)*curve/100",
     "Stat multiplier at max level. Ported from battlecatsinfo getLevelMulti.",
     "game-accurate"),
    ("bulk", "hp_at_max / knockbacks",
     "XSkull's definition: total HP divided by total knockback count.",
     "game-accurate"),
    ("dps_per_1k_cost", "dps_at_max / cost * 1000",
     "Damage output bought per 1000 money. FIRST DRAFT - needs your review.",
     "heuristic-needs-review"),
    ("dps_x_range", "dps_at_max * range",
     "Proxy for area denial: damage weighted by how far out it applies. "
     "FIRST DRAFT - needs your review.",
     "heuristic-needs-review"),
    ("bulk_per_1k_cost", "bulk / cost * 1000",
     "Survivability bought per 1000 money. FIRST DRAFT - needs your review.",
     "heuristic-needs-review"),
    ("cost_per_second", "cost / recharge_seconds",
     "Money drain to keep this unit permanently on the field. "
     "FIRST DRAFT - needs your review.",
     "heuristic-needs-review"),
    ("burst", "attack_at_max",
     "Damage landed in one full attack cycle at max level.",
     "game-accurate"),
    ("dpv", "dps_at_max / recharge_seconds",
     "Damage per second per second of recharge - rewards fast-cycling units. "
     "FIRST DRAFT - needs your review.",
     "heuristic-needs-review"),
]


PLACEHOLDER_NAME = re.compile(r"^\d+[-_ ]\d+$")      # "733_1", "196-4"
UNTRANSLATED = re.compile(r"[぀-ヿ㐀-鿿]")  # kana / CJK


def usable_name(name: str | None) -> bool:
    name = (name or "").strip()
    return bool(name) and not PLACEHOLDER_NAME.match(name) and not UNTRANSLATED.search(name)


def form_names(u: dict, w: dict) -> dict[str, str | None]:
    """English name per form: battlecatsinfo's, else Miraheze's Cat Info names.

    bcinfo leaves about 280 names blank or as placeholders, mostly collab and
    new units. The wiki's list is only trusted when it has one name per form, so
    a missing middle name cannot shift the rest onto the wrong form.
    """
    forms = u.get("forms") or {}
    wiki_names = w.get("form_names_info") or []
    aligned = len(wiki_names) == len(forms)
    out = {}
    for form, f in forms.items():
        name = f.get("name_en")
        idx = FORM_IDX.get(form, 9)
        if not usable_name(name) and aligned and usable_name(wiki_names[idx]):
            name = wiki_names[idx]
        out[form] = name or None
    return out


def safe_div(a, b):
    try:
        return round(a / b, 4) if a is not None and b else None
    except (TypeError, ZeroDivisionError):
        return None


def main() -> None:
    units = json.loads((PARSED / "units.json").read_text(encoding="utf-8"))
    wiki = json.loads((PARSED / "wiki_units.json").read_text(encoding="utf-8"))
    talents_file = read_json(PARSED / "talents.json", {}) or {}
    talent_names = talents_file.get("talents", {})
    talent_effects = talents_file.get("effects", {})
    manifest = load_all_manifests()

    DB.mkdir(parents=True, exist_ok=True)
    final = DB / "bc.sqlite"
    tmp = DB / "bc.sqlite.building"
    if tmp.exists():
        tmp.unlink()

    con = sqlite3.connect(tmp)
    con.executescript(SCHEMA.read_text(encoding="utf-8"))
    cur = con.cursor()

    cur.executemany("INSERT INTO metric_doc VALUES (?,?,?,?)", METRICS)

    # --- units and forms -------------------------------------------------
    wiki_by_id = {int(k): v for k, v in wiki.items()}
    n_forms = 0
    for uid_s, u in units.items():
        uid = int(uid_s)
        w = wiki_by_id.get(uid, {})
        tals = u.get("talents") or []
        names = form_names(u, w)
        cur.execute(
            "INSERT INTO unit VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                uid,
                u.get("name_en") if usable_name(u.get("name_en")) else (names.get("normal") or u.get("name_en")),
                u.get("name_fandom"),
                w.get("wiki_title"),
                w.get("url"),
                u.get("rarity"),
                u.get("rarity_idx"),
                u.get("form_count"),
                u.get("max_base_level"),
                u.get("max_plus_level"),
                u.get("max_total_level"),
                u.get("orb_count"),
                1 if u.get("is_limited") else 0,
                u.get("version_added"),
                u.get("xp_to_max_base"),
                1 if "true" in u.get("forms", {}) else 0,
                1 if "ultra" in u.get("forms", {}) else 0,
                1 if tals else 0,
                1 if any(t["kind"] == "ultra_talent" for t in tals) else 0,
            ),
        )

        for form, f in u.get("forms", {}).items():
            n_forms += 1
            hp_max = f.get("hp_at_max") or f.get("hp")
            dps_max = f.get("dps_at_max") or f.get("dps")
            kb = f.get("knockbacks") or 0
            cost = f.get("cost") or 0
            bulk = safe_div(hp_max, kb)
            ld = f.get("long_distance") or {}
            row = {
                "unit_id": uid,
                "form": form,
                "form_idx": FORM_IDX.get(form, 9),
                "form_name": names.get(form),
                "icon_path": f.get("icon_path"),
                "hp": f.get("hp"),
                "attack_power": f.get("attack_power"),
                "attack_hits": len(f.get("attack_power_hits") or []),
                "attack_frequency_f": f.get("attack_frequency_f"),
                "attack_frequency_s": f.get("attack_frequency_s"),
                "foreswing_f": f.get("foreswing_f"),
                "backswing_f": f.get("backswing_f"),
                "range": f.get("range"),
                "speed": f.get("speed"),
                "knockbacks": kb,
                "cost": cost,
                "recharge_f": f.get("recharge_f"),
                "recharge_s": f.get("recharge_s"),
                "attack_type": f.get("attack_type"),
                "ld_start": ld.get("start"),
                "ld_range": ld.get("range"),
                "level_multiplier": f.get("level_multiplier_at_max"),
                "hp_at_max": hp_max,
                "attack_at_max": f.get("attack_power_at_max"),
                "dps": f.get("dps"),
                "dps_at_max": dps_max,
                "dps_per_1k_cost": safe_div(dps_max * 1000 if dps_max else None, cost),
                "dps_x_range": (
                    round(dps_max * f["range"], 2) if dps_max and f.get("range") else None
                ),
                "bulk": bulk,
                "bulk_per_1k_cost": safe_div(bulk * 1000 if bulk else None, cost),
                "cost_per_second": safe_div(cost, f.get("recharge_s")),
                "burst": f.get("attack_power_at_max"),
                "dpv": safe_div(dps_max, f.get("recharge_s")),
            }
            cur.execute(
                f"INSERT INTO unit_form ({','.join(row)}) "
                f"VALUES ({','.join(':' + k for k in row)})",
                row,
            )
            for t in f.get("traits") or []:
                cur.execute("INSERT OR IGNORE INTO unit_form_trait VALUES (?,?,?)", (uid, form, t))
            for a in f.get("abilities") or []:
                cur.execute(
                    "INSERT OR IGNORE INTO unit_form_ability VALUES (?,?,?,?)",
                    (uid, form, a, json.dumps(f.get("ability_params") or {})),
                )
            for im in f.get("immunities") or []:
                cur.execute(
                    "INSERT OR IGNORE INTO unit_form_immunity VALUES (?,?,?)", (uid, form, im)
                )

        for t in tals:
            info = talent_names.get(str(t["type_id"]), {})
            eff = talent_effects.get(f"{uid}:{t['slot']}", {})
            curve = t.get("np_cost_curve") or []
            cur.execute(
                "INSERT OR REPLACE INTO talent (unit_id, slot, type_id, name,"
                " name_source, kind, max_level, np_cost_total, np_cost_first,"
                " np_cost_curve, effect, wiki_label, params)"
                " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    uid, t["slot"], t["type_id"],
                    info.get("name") or t.get("name_en") or t.get("name_zh"),
                    info.get("source"),
                    t["kind"], t["max_level"], t["np_cost_total"],
                    curve[0] if curve else None,
                    json.dumps(curve),
                    eff.get("effect"),
                    eff.get("wiki_label"),
                    json.dumps(t.get("params") or []),
                ),
            )

        for to_form in ("true", "ultra"):
            ev = (u.get("evolution") or {}).get(to_form) or {}
            if not ev.get("xp") and not ev.get("materials"):
                continue
            cur.execute("INSERT OR REPLACE INTO evolution VALUES (?,?,?)",
                        (uid, to_form, ev.get("xp")))
            for m in ev.get("materials") or []:
                cur.execute(
                    "INSERT OR REPLACE INTO evolution_material VALUES (?,?,?,?,?)",
                    (uid, to_form, m["item_id"], m["name"], m["qty"]),
                )

    log(f"[db] {len(units)} units, {n_forms} forms")

    # --- enemies, maps, stages, combos ------------------------------------
    world = read_json(PARSED / "world.json", {}) or {}

    for e in (world.get("enemies") or {}).values():
        ld = e.get("long_distance") or {}
        cur.execute(
            "INSERT OR REPLACE INTO enemy (enemy_id, name_en, name_tw, hp, attack_power,"
            " attack_hits, attack_frequency_f, attack_frequency_s, foreswing_f,"
            " backswing_f, range, speed, knockbacks, attack_type, money,"
            " is_starred_alien, ld_start, ld_range, dps)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                e["enemy_id"], e.get("name_en"), e.get("name_tw"), e.get("hp"),
                e.get("attack_power"), len(e.get("attack_power_hits") or []),
                e.get("attack_frequency_f"), e.get("attack_frequency_s"),
                e.get("foreswing_f"), e.get("backswing_f"), e.get("range"),
                e.get("speed"), e.get("knockbacks"), e.get("attack_type"),
                e.get("money"), 1 if e.get("is_starred_alien") else 0,
                ld.get("start"), ld.get("range"), e.get("dps"),
            ),
        )
        for t in e.get("traits") or []:
            cur.execute("INSERT OR IGNORE INTO enemy_trait VALUES (?,?)", (e["enemy_id"], t))
        for a in e.get("abilities") or []:
            cur.execute("INSERT OR IGNORE INTO enemy_ability VALUES (?,?)", (e["enemy_id"], a))
        for im in e.get("immunities") or []:
            cur.execute("INSERT OR IGNORE INTO enemy_immunity VALUES (?,?)", (e["enemy_id"], im))

    for m in (world.get("maps") or {}).values():
        cur.execute(
            "INSERT OR REPLACE INTO map VALUES (?,?,?,?)",
            (m["map_id"], m.get("name_en"), m.get("name_tw"), json.dumps(m.get("stars") or [])),
        )

    for s in (world.get("stages") or {}).values():
        cur.execute(
            "INSERT OR REPLACE INTO stage (stage_id, map_id, stage_index, name_en,"
            " name_tw, xp, energy, base_hp, length, difficulty, max_enemies)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (
                s["stage_id"], s.get("map_id"), s.get("stage_index"), s.get("name_en"),
                s.get("name_tw"), s.get("xp"), s.get("energy"), s.get("base_hp"),
                s.get("length"), s.get("difficulty"), s.get("max_enemies"),
            ),
        )

    cur.executemany(
        "INSERT OR REPLACE INTO stage_enemy VALUES (?,?,?,?,?)",
        [
            (r["stage_id"], r["enemy_id"], r["line_index"], r.get("mag_hp"), r.get("mag_atk"))
            for r in (world.get("stage_enemies") or [])
        ],
    )

    for c in world.get("combos") or []:
        cur.execute(
            "INSERT OR REPLACE INTO cat_combo VALUES (?,?,?,?,?,?,?,?,?)",
            (
                c["combo_id"], c.get("name_en"), c.get("name_tw"), c.get("effect_en"),
                c.get("effect_tw"), c.get("level_en"), c.get("level_idx"),
                c.get("value"), c.get("size"),
            ),
        )
        for mem in c.get("members") or []:
            cur.execute(
                "INSERT OR IGNORE INTO cat_combo_member VALUES (?,?,?)",
                (c["combo_id"], mem["unit_id"], mem["form_idx"]),
            )

    log(
        f"[db] {len(world.get('enemies') or {})} enemies, "
        f"{len(world.get('stages') or {})} stages, "
        f"{len(world.get('stage_enemies') or [])} spawns, "
        f"{len(world.get('combos') or [])} combos, "
        f"{len(world.get('maps') or {})} maps"
    )

    # --- XSkull ratings ---------------------------------------------------
    ratings = read_json(PARSED / "ratings_resolved.json", {}) or {}
    n_rat = n_chg = 0
    page_pos: dict[str, int] = {}
    for r in ratings.get("ratings") or []:
        # Ratings arrive in page order, so a running index per page is its position.
        slug = r.get("banner_slug") or ""
        page_order = page_pos.get(slug, 0)
        page_pos[slug] = page_order + 1
        try:
            cur.execute(
                "INSERT OR IGNORE INTO rating "
                "(unit_id, display_name, variant, variant_label, scope, banner_slug,"
                " tier, tier_rank, resolved_by, source_url, page_order)"
                " VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                (
                    r.get("unit_id"), r["display_name"], r["variant"], r.get("variant_label"),
                    r.get("scope") or "banner", r.get("banner_slug"), r["tier"], r["tier_rank"],
                    r.get("resolved_by"),
                    f"https://www.battlecatstierlist.com{r.get('banner_slug') or ''}",
                    page_order,
                ),
            )
            n_rat += cur.rowcount
        except sqlite3.IntegrityError:
            pass
    for c in ratings.get("changes") or []:
        direction = None
        if c.get("from_rank") and c.get("to_rank"):
            direction = "up" if c["to_rank"] < c["from_rank"] else "down"
        cur.execute(
            "INSERT INTO rating_change "
            "(unit_id, display_name, variant, changed_on, from_tier, to_tier,"
            " from_rank, to_rank, direction, reasoning) VALUES (?,?,?,?,?,?,?,?,?,?)",
            (
                c.get("unit_id"), c["display_name"], c.get("variant"), c["changed_on"],
                c.get("from_tier"), c.get("to_tier"), c.get("from_rank"), c.get("to_rank"),
                direction, c.get("reasoning"),
            ),
        )
        n_chg += 1
    log(f"[db] {n_rat} ratings, {n_chg} rating changes")

    # --- how each unit is obtained ------------------------------------------
    groups = read_json(PARSED / "unit_groups.json", []) or []
    cur.executemany(
        "INSERT OR REPLACE INTO unit_group VALUES (?,?,?,?,?,?,?)",
        [
            (g["unit_id"], g["kind"], g["slug"], g["name"], g.get("section"), g.get("sort"),
             g["source"])
            for g in groups
            if str(g["unit_id"]) in units
        ],
    )
    log(f"[db] {len(groups)} unit group memberships")

    # --- prose corpus ----------------------------------------------------
    doc_id = 0
    for uid_s, w in wiki.items():
        uid = int(uid_s)
        for section, body in (w.get("prose") or {}).items():
            if not body or len(body) < 20:
                continue
            doc_id += 1
            cur.execute(
                "INSERT INTO doc VALUES (?,?,?,?,?,?,?,?)",
                (doc_id, "miraheze", uid, w.get("wiki_title"), section,
                 w.get("url"), "CC BY-SA 4.0", body),
            )
    n_wiki_docs = doc_id

    # XSkull's per-unit overviews and his methodology pages.
    for card in ratings.get("cards") or []:
        if not (card.get("description") or "").strip():
            continue
        doc_id += 1
        cur.execute(
            "INSERT INTO doc VALUES (?,?,?,?,?,?,?,?)",
            (doc_id, "xskull", card.get("unit_id"), card["display_name"], "unit_overview",
             f"https://www.battlecatstierlist.com{card.get('slug') or ''}",
             "(c) XSkull - stored locally, not for redistribution", card["description"]),
        )
    n_cards = doc_id - n_wiki_docs

    for d in read_json(PARSED / "tierlist_docs.json", []) or []:
        if not (d.get("body") or "").strip():
            continue
        doc_id += 1
        cur.execute(
            "INSERT INTO doc VALUES (?,?,?,?,?,?,?,?)",
            (doc_id, "xskull", None, d["title"], d["section"], d["url"],
             "(c) XSkull - stored locally, not for redistribution", d["body"]),
        )
    n_xskull = doc_id - n_wiki_docs
    log(f"[db] {n_wiki_docs} Miraheze prose sections, {n_cards} XSkull unit overviews, "
        f"{n_xskull - n_cards} XSkull pages")

    # Fandom stage guides - the 4-crown SoL/UL strategy content Miraheze lacks.
    for g in read_json(PARSED / "fandom_guides.json", []) or []:
        doc_id += 1
        cur.execute(
            "INSERT INTO doc VALUES (?,?,?,?,?,?,?,?)",
            (doc_id, "fandom", None, g["title"], g["section"], g.get("url"),
             "CC BY-SA", g["body"]),
        )
    log(f"[db] {doc_id - n_wiki_docs - n_xskull} Fandom stage guides")

    cur.execute(
        "INSERT INTO doc_fts(rowid, title, section, body) "
        "SELECT doc_id, title, section, body FROM doc"
    )

    # --- the user's inventory --------------------------------------------
    inv_path = USER / "inventory.yaml"
    n_owned = 0
    if inv_path.exists():
        inv = yaml.safe_load(inv_path.read_text(encoding="utf-8")) or {}
        known = {int(k) for k in units}
        missing = []
        for uid, rec in (inv.get("units") or {}).items():
            uid = int(uid)
            rec = rec or {}
            if uid not in known:
                missing.append(uid)
                continue
            cur.execute(
                "INSERT OR REPLACE INTO user_unit (unit_id, owned, true_form, ultra_form,"
                " talents, ultra_talents, boosted, level, level_source)"
                " VALUES (?,?,?,?,?,?,?,?,?)",
                (
                    uid,
                    1 if rec.get("owned") else 0,
                    1 if rec.get("true_form") else 0,
                    1 if rec.get("ultra_form") else 0,
                    1 if rec.get("talents") else 0,
                    1 if rec.get("ultra_talents") else 0,
                    1 if rec.get("boosted") else 0,
                    rec.get("level"),
                    rec.get("level_source"),
                ),
            )
            n_owned += 1 if rec.get("owned") else 0
        if missing:
            log(f"[db] WARNING: inventory lists {len(missing)} unknown unit ids: {missing[:8]}")
    log(f"[db] {n_owned} owned units from {inv_path.name}")

    cfg = (manifest.get("bcinfo") or {}).get("config") or {}
    meta = {
        "built_at": __import__("datetime").datetime.now().isoformat(timespec="seconds"),
        "game_version_jp": cfg.get("japan"),
        "game_version_tw": cfg.get("taiwan"),
        "bcinfo_db_ver": str(cfg.get("db_ver")),
        "bcinfo_commit": (manifest.get("bcinfo") or {}).get("commit"),
        "tierlist_game_version": (manifest.get("tierlist") or {}).get("_game_version"),
        "miraheze_articles": str(len(manifest.get("miraheze") or {})),
        "fandom_articles": str(len(manifest.get("fandom") or {})),
        "units": str(len(units)),
        "unit_forms": str(n_forms),
    }
    cur.executemany("INSERT OR REPLACE INTO meta VALUES (?,?)",
                    [(k, str(v)) for k, v in meta.items()])

    con.commit()
    cur.execute("ANALYZE")
    con.commit()
    con.close()

    if final.exists():
        final.unlink()
    os.replace(tmp, final)
    size = final.stat().st_size / 1e6
    log(f"[db] wrote {final} ({size:.1f} MB)")
    for k, v in meta.items():
        log(f"      {k} = {v}")


if __name__ == "__main__":
    main()
