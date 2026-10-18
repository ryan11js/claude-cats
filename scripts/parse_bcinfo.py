"""Turn battlecatsinfo's TSV/JSON into the canonical unit dataset.

Every formula here is ported from battlecatsinfo's own JavaScript (snapshotted in
raw/bcinfo/logic/) rather than reinvented, so our numbers match what the site and
the game show:

  level multiplier   start 0.8, then per 10-level band add min(level-n,10)*c/100
                     (unit.mjs getLevelMulti)
  xp to reach level  xp_multipliers[level//10] * xp_curve[level%10]
                     (unit.mjs getXpCost)
  dps                30 * sum(attack_power) / attack_frequency   (30 fps)
                     (unit.mjs get dps)
  talents            stride 14 from index 1; [i]=type [i+1]=maxLv
                     [i+11]-1=cost curve [i+13]==1 means Ultra Talent
                     (unit.mjs forEachTalent)

Names for traits/abilities/immunities come from parsed/mappings.json and item
names from parsed/items.json - both derived by cross-checking against the wiki
rather than hand-guessed.

Output: parsed/units.json
"""

from __future__ import annotations

import json
from typing import Any

from common import PARSED, RAW, log, write_json

DATA = RAW / "bcinfo" / "data"
FORM_ORDER = ["normal", "evolved", "true", "ultra"]
FPS = 30

RARITY_EN = ["Normal", "Special", "Rare", "Super Rare", "Uber Rare", "Legend Rare"]


def read_tsv_rows(name: str) -> tuple[list[str], list[list[str]]]:
    lines = (DATA / name).read_text(encoding="utf-8").splitlines()
    header = lines[0].split("\t")
    rows = []
    for ln in lines[1:]:
        cells = ln.split("\t")
        if len(cells) < len(header):
            cells += [""] * (len(header) - len(cells))
        rows.append(cells)
    return header, rows


def load_scheme() -> dict:
    return json.loads((DATA / "units_scheme.json").read_text(encoding="utf-8"))


def build_zh_en_lexicon(scheme: dict, mapping: dict) -> dict[str, str]:
    """Chinese -> English, learned from ability IDs we already resolved.

    scheme.abilities.short_names gives ability_id -> Chinese; our derived mapping
    gives ability_id -> English. Joining them yields a lexicon that also covers
    most talent names, since talents reuse the same vocabulary.
    """
    short = scheme.get("abilities", {}).get("short_names", {})
    lex: dict[str, str] = {}
    for feat, info in mapping.items():
        if not feat.startswith("ability:"):
            continue
        aid = feat.split(":", 1)[1]
        zh = short.get(aid)
        if zh:
            lex[zh] = info["name"].split(":", 1)[1]
    return lex


def parse_ability_field(raw: str) -> dict[int, list[int]]:
    out: dict[int, list[int]] = {}
    for rec in (raw or "").split("|"):
        rec = rec.strip()
        if not rec:
            continue
        sep = "@" if "@" in rec else ("&" if "&" in rec else None)
        if sep is None:
            if rec.isdigit():
                out[int(rec)] = []
            continue
        head, _, tail = rec.partition(sep)
        if not head.strip().isdigit():
            continue
        params = [int(x) for x in tail.split("!") if x.strip().lstrip("-").isdigit()]
        out[int(head)] = params
    return out


def parse_int_list(raw: str) -> list[int]:
    out = []
    for x in (raw or "").split("|"):
        x = x.strip()
        if x.lstrip("-").isdigit():
            out.append(int(x))
        elif x == "":
            out.append(0)
    return out


def level_multiplier(curve: list[int], level: int) -> float:
    """unit.mjs getLevelMulti - 0.8 base, then per-10-level growth bands."""
    multi, n = 0.8, 0
    for c in curve:
        if level <= n:
            break
        multi += min(level - n, 10) * (c / 100)
        n += 10
    return multi


def xp_to_level(xp_curve: list[int], xp_multipliers: list[float], level: int) -> int:
    """Total XP to go from level 1 to `level` (unit.mjs getXpCost, summed)."""
    total = 0
    for lv in range(1, level):
        idx = lv // 10
        mul = xp_multipliers[idx] if idx < len(xp_multipliers) else xp_multipliers[-1]
        total += int(mul * xp_curve[lv % 10])
    return total


def decode_talents(raw: str, scheme: dict, lex: dict[str, str]) -> list[dict]:
    """unit.mjs forEachTalent: stride 14 from index 1."""
    t = parse_int_list(raw)
    if not t:
        return []
    names = scheme.get("talents", {}).get("names", [])
    costs = scheme.get("talents", {}).get("costs", [])
    out: list[dict] = []
    i = 1
    slot = 0
    while i < 113 and i < len(t):
        if not t[i]:
            break
        ttype = t[i]
        max_lv = (t[i + 1] if i + 1 < len(t) else 0) or 1
        cost_idx = (t[i + 11] if i + 11 < len(t) else 0) - 1
        is_ultra = (t[i + 13] if i + 13 < len(t) else 0) == 1
        zh = names[ttype] if 0 <= ttype < len(names) and names[ttype] else None
        cost_curve = costs[cost_idx] if 0 <= cost_idx < len(costs) else []
        out.append(
            {
                "slot": slot,
                "type_id": ttype,
                "name_zh": zh,
                "name_en": lex.get(zh) if zh else None,
                "kind": "ultra_talent" if is_ultra else "talent",
                "max_level": max_lv,
                "np_cost_curve": cost_curve,
                "np_cost_total": sum(cost_curve[:max_lv]) if cost_curve else None,
                "target_trait_code": t[i + 12] if i + 12 < len(t) else None,
                "params": t[i + 2 : i + 10],
            }
        )
        slot += 1
        i += 14
    return out


def decode_requirements(raw: str, items: dict) -> dict:
    """'1000000!0|6!38' -> {'xp': 1000000, 'materials': [{item_id, name, qty}]}"""
    xp = 0
    mats: list[dict] = []
    for part in (raw or "").split("|"):
        if "!" not in part:
            continue
        q, _, i = part.partition("!")
        try:
            qty, item_id = int(q), int(i)
        except ValueError:
            continue
        if item_id == 0:
            xp = qty
            continue
        info = items.get(str(item_id))
        mats.append(
            {
                "item_id": item_id,
                "name": info["name"] if info else f"item_{item_id}",
                "qty": qty,
                "confident": bool(info and info["agreement"] >= 0.98),
            }
        )
    return {"xp": xp, "materials": mats}


def main() -> None:
    scheme = load_scheme()
    mappings = json.loads((PARSED / "mappings.json").read_text(encoding="utf-8"))["mapping"]
    items = json.loads((PARSED / "items.json").read_text(encoding="utf-8"))["items"]
    lex = build_zh_en_lexicon(scheme, mappings)
    log(f"[bcinfo] Chinese->English lexicon: {len(lex)} entries")

    trait_name = {
        int(k.split(":")[1]): v["name"].split(":", 1)[1]
        for k, v in mappings.items()
        if k.startswith("trait:")
    }
    immune_name = {
        int(k.split(":")[1]): v["name"].split(":", 1)[1]
        for k, v in mappings.items()
        if k.startswith("immune:")
    }
    ability_name = {
        int(k.split(":")[1]): v["name"].split(":", 1)[1]
        for k, v in mappings.items()
        if k.startswith("ability:")
    }

    cat_hdr, cat_rows = read_tsv_rows("cat.tsv")
    ccol = {n: i for i, n in enumerate(cat_hdr)}
    stat_hdr, stat_rows = read_tsv_rows("catstat.tsv")
    scol = {n: i for i, n in enumerate(stat_hdr)}
    tcat_lines = (DATA / "tcat.tsv").read_text(encoding="utf-8").splitlines()

    # catstat rows are grouped per unit, in form order
    forms_by_unit: dict[int, list[list[str]]] = {}
    for r in stat_rows:
        try:
            uid = int(r[scol["id"]])
        except ValueError:
            continue
        forms_by_unit.setdefault(uid, []).append(r)

    xp_multipliers = scheme.get("xp_multipliers", [1])
    levelcurves = scheme.get("levelcurves", [])
    xp_curves = scheme.get("xp_curves", {})

    units: dict[str, Any] = {}
    for uid, row in enumerate(cat_rows):
        def cell(name: str) -> str:
            return (row[ccol[name]] or "").strip() if name in ccol else ""

        en_names: list[str] = []
        if uid + 1 < len(tcat_lines):
            parts = tcat_lines[uid + 1].split("\t")
            if len(parts) > 2:
                en_names = [p.strip() for p in parts[2].split("|")]

        try:
            rarity_idx = int(cell("rarity") or 0)
        except ValueError:
            rarity_idx = 0

        lv_curve_raw = cell("level_curve")
        lv_curve_idx = int(lv_curve_raw) if lv_curve_raw.isdigit() else 0
        lv_curve = levelcurves[lv_curve_idx] if lv_curve_idx < len(levelcurves) else levelcurves[0]

        xp_raw = cell("xp_curve")
        if "|" in xp_raw:
            xp_curve = parse_int_list(xp_raw)
        else:
            xp_curve = xp_curves.get(xp_raw, xp_curves.get("1", []))
        if isinstance(xp_curve, dict):
            xp_curve = []

        max_base = int(cell("max_base_level") or 0)
        max_plus = int(cell("max_plus_level") or 0)

        # Ancient Eggs show egg sprites for their early forms, keyed by egg id
        # rather than unit id. Same rule as battlecatsinfo's `get icon()` in
        # logic/unit.mjs: /img/s/{egg}/{form} where an egg id exists, else /img/u/.
        egg_ids = [int(x) for x in cell("egg_id").split(",") if x.strip().isdigit()]

        u: dict[str, Any] = {
            "unit_id": uid,
            "rarity_idx": rarity_idx,
            "rarity": RARITY_EN[rarity_idx] if rarity_idx < len(RARITY_EN) else str(rarity_idx),
            "form_count": int(cell("form_count") or 0),
            "names_en": en_names,
            "name_en": en_names[0] if en_names else None,
            "name_fandom": cell("name_fandom") or None,
            "max_base_level": max_base,
            "max_plus_level": max_plus,
            "max_total_level": max_base + max_plus,
            "orb_count": int(cell("orb_count") or 0),
            "version_added": cell("version") or None,
            "is_limited": None,  # filled below
            "evolution": {
                "true": decode_requirements(cell("evol_require"), items),
                "ultra": decode_requirements(cell("evol4_require"), items),
            },
            "talents": decode_talents(cell("talents"), scheme, lex),
            "level_curve": lv_curve,
            "xp_curve": xp_curve,
            "forms": {},
        }
        if xp_curve and max_base:
            u["xp_to_max_base"] = xp_to_level(xp_curve, xp_multipliers, max_base)

        for idx, r in enumerate(forms_by_unit.get(uid, [])[: len(FORM_ORDER)]):
            def s(name: str) -> str:
                return (r[scol[name]] or "").strip()

            def n(name: str, default: int = 0) -> int:
                v = s(name)
                try:
                    return int(v)
                except ValueError:
                    return default

            atk_hits = [n("attack_power_1"), n("attack_power_2"), n("attack_power_3")]
            atk_hits = [a for a in atk_hits if a]
            atk_total = sum(atk_hits)
            freq = n("attack_frequency") or 1
            trait_mask, imu_mask = n("trait"), n("immunity")
            abilities = parse_ability_field(s("ability"))
            ld1_raw, ld2_raw = s("long_distance_1"), s("long_distance_2")
            ld1 = int(ld1_raw) if ld1_raw.lstrip("-").isdigit() else None
            ld2 = int(ld2_raw) if ld2_raw.lstrip("-").isdigit() else None

            ability_list = [ability_name.get(a, f"ability_{a}") for a in sorted(abilities)]
            if ld1 is not None:
                ability_list.append(
                    "Omni Strike" if min(ld1, ld1 + (ld2 or 0)) < 0 else "Long Distance"
                )
            if len(atk_hits) > 1:
                ability_list.append("Multi-Hit")

            hp, cost = n("health_point"), n("price")
            cd_frames = n("cd")
            form = {
                "form": FORM_ORDER[idx],
                "name_en": en_names[idx] if idx < len(en_names) else None,
                "icon_path": (
                    f"s/{egg_ids[idx]}/{idx}" if idx < len(egg_ids) else f"u/{uid}/{idx}"
                ),
                "hp": hp,
                "attack_power_hits": atk_hits,
                "attack_power": atk_total,
                "attack_frequency_f": freq,
                "attack_frequency_s": round(freq / FPS, 3),
                "foreswing_f": n("preswing_1"),
                "backswing_f": n("backswing"),
                "time_between_attacks_f": n("time_between_attacks"),
                "range": n("range"),
                "speed": n("speed"),
                "knockbacks": n("knockbacks"),
                "cost": cost,
                "recharge_f": cd_frames,
                "recharge_s": round(cd_frames / FPS, 3),
                "attack_type": "Area" if n("attack_type") == 1 else "Single",
                "traits": [trait_name[b] for b in range(24) if trait_mask >> b & 1 and b in trait_name],
                "trait_mask": trait_mask,
                "immunities": [
                    immune_name[b] for b in range(12) if imu_mask >> b & 1 and b in immune_name
                ],
                "abilities": ability_list,
                "ability_params": {str(k): v for k, v in abilities.items()},
                "long_distance": None if ld1 is None else {"start": ld1, "range": ld2},
                # dps = 30 * total attack / attack frequency (unit.mjs)
                "dps": round(FPS * atk_total / freq, 2) if freq else 0.0,
            }
            lvl = max_base + max_plus
            if lvl:
                m = level_multiplier(lv_curve, lvl)
                form["level_multiplier_at_max"] = round(m, 4)
                form["hp_at_max"] = int(hp * m)
                form["attack_power_at_max"] = int(atk_total * m)
                form["dps_at_max"] = round(FPS * (atk_total * m) / freq, 2) if freq else 0.0
            u["forms"][FORM_ORDER[idx]] = form

        units[str(uid)] = u

    limited = set(scheme.get("limited_cats", []))
    for uid_s, u in units.items():
        u["is_limited"] = int(uid_s) in limited

    write_json(PARSED / "units.json", units)

    n_forms = sum(len(u["forms"]) for u in units.values())
    n_ultra = sum(1 for u in units.values() if "ultra" in u["forms"])
    n_tal = sum(1 for u in units.values() if u["talents"])
    n_ut = sum(1 for u in units.values() if any(t["kind"] == "ultra_talent" for t in u["talents"]))
    untranslated = {
        t["name_zh"]
        for u in units.values()
        for t in u["talents"]
        if t["name_zh"] and not t["name_en"]
    }
    log(f"[bcinfo] {len(units)} units, {n_forms} forms")
    log(f"[bcinfo] {n_ultra} units have an Ultra Form")
    log(f"[bcinfo] {n_tal} have Talents; {n_ut} have Ultra Talents")
    log(f"[bcinfo] talent names still untranslated: {len(untranslated)}")
    if untranslated:
        log(f"          {sorted(untranslated)[:20]}")
    log(f"[bcinfo] wrote {PARSED / 'units.json'}")


if __name__ == "__main__":
    main()
