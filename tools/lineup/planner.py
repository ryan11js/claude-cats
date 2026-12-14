"""Stage planner: read a stage's enemies, then build a lineup to beat them.

    python tools/lineup/plan.py "Rickety Coaster"            # 4-crown if it has one
    python tools/lineup/plan.py "Rickety Coaster" --crown 1 --ubers 3

The same `plan()` backs the Plan tab in the lineup builder.

How a plan is made
------------------
1. **The stage.** Every spawn line's enemy, at that line's magnification times
   the crown's (`map.stars`: The Legend Begins is 100/150/200/300). An enemy's
   threat is sqrt(HP x DPS) there, so a big hitter that dies instantly and a
   wall that does no damage both rank below a boss that does both.
2. **Your units.** The ownership rule is the user's (see combos.owned): every
   permanently obtainable non-Uber, plus the Ubers and Legends the inventory
   says you own. Non-Ubers are taken in their highest form with talents at
   Lv50, the convention of the 4-crown tier lists; Ubers in the form, talents
   and level the inventory records. Stats include the 2.5x treasure bonus.
3. **Matchups.** Against each enemy a unit gets its trait multiplier (Massive 4x,
   Insane 6x, Strong 1.8x, with treasures, per Miraheze's Special Abilities
   page), Metal is only hurt by critical hits, and a unit the enemy outranges
   is counted at 60%. Damage is read as the share of that enemy's HP removed per
   second, stacked by how many copies the recharge lets you field.
4. **Picking.** Meatshields first (cheap, fast recharge, effective HP against
   this stage's traits), then units chosen one at a time by how much they add
   to what is already picked: every enemy's coverage saturates, so a second
   anti-Red unit is worth less than the first anti-Angel one. Crowd control and
   immunity to what this stage does add on top. The Uber carry setting caps
   how many Ubers and Legends may be picked as deployers.
5. **Combos.** Every combo combos.py rates TRY_COMBOS_FROM or better, whose
   members you own, is tried best first: a combo whose members are already
   picked is free; one that needs new members swaps out the weakest picks only
   if its value beats what they contributed. Research is valued on this
   lineup's own recharges, since a flat cut helps a 6 s unit far more than a
   100 s one.
6. engine.evaluate() checks the result, so combos and warnings match the builder.

Everything heuristic is a named constant below.
"""

from __future__ import annotations

import json
import math
import re
import sqlite3
import sys
from collections import defaultdict

import combos as cmb
import engine

sys.path.insert(0, str(engine.ROOT / "scripts"))
from parse_bcinfo import level_multiplier  # noqa: E402

TREASURE = 2.5
NONUBER_LEVEL = 50
UBER_DEFAULT_LEVEL = 30
TRAIT_MULT = {"Insane Damage": 6.0, "Massive Damage": 4.0, "Strong Against": 1.8}
TAKEN_MULT = {"Insanely Tough": 1 / 7, "Resistant": 0.2, "Strong Against": 0.4}
CC_WEIGHT = {"Freeze": 1.0, "Slow": 0.8, "Weaken": 0.6, "Knockback": 0.5, "Curse": 0.3}
ENEMY_HAZARD = {"Wave Attack": "Waves", "Mini-Wave": "Waves", "Surge Attacks": "Surge",
                "Mini-Surge": "Surge", "Freeze": "Freeze", "Slow": "Slow", "Weaken": "Weaken",
                "Knockback": "Knockback", "Curse": "Curse", "Explosion": "Explosions"}
OUTRANGED = 0.6          # damage and CC kept when the enemy outranges the unit
KILL_WINDOW = 12         # seconds: coverage saturates as 1 - exp(-share_per_s * window)
MAX_COPIES = 3           # copies of one unit on the field at once, from its recharge
COPY_WINDOW = 40         # seconds over which copies are counted (maxed recharge 13s -> 3)
CC_BONUS = 0.35          # weight of crowd control coverage against damage
IMMUNITY_BONUS = 0.25    # weight of being immune to what this stage does
MEATSHIELDS = 2          # how many slots are reserved for meatshields
MEAT_MAX_COST = 600      # Chapter 2 price ceiling for a meatshield
MEAT_MAX_RECHARGE = 6.5   # seconds on a maxed account (15 s raw before research and treasure)
TIER_NUDGE = 0.03        # per tier from B on your 4-crown lists: a tiebreaker, not a driver
COMBO_SCALE = 0.04       # one point of combo value is worth 4% of the lineup's score
TRY_COMBOS_FROM = "B"    # combos rated this or better on the combo tier list are tried
COMBO_MARGIN = 0.02      # a combo that evicts a fighter must net at least +2%: a wash is not worth a slot
TIER_ORDER = ["SSS", "SS", "S", "A", "B", "C", "D", "E", "F"]


def _connect() -> sqlite3.Connection:
    return engine._connect()


def find_stages(q: str, limit: int = 25) -> list[dict]:
    con = _connect()
    q = q.strip()
    if q.isdigit():
        rows = con.execute("SELECT s.stage_id, s.name_en, m.name_en AS map, m.stars FROM stage s "
                           "LEFT JOIN map m USING(map_id) WHERE s.stage_id = ?", (int(q),)).fetchall()
    else:
        rows = con.execute(
            "SELECT s.stage_id, s.name_en, m.name_en AS map, m.stars FROM stage s LEFT JOIN map m USING(map_id) "
            "WHERE s.name_en LIKE ? OR m.name_en LIKE ? "
            "ORDER BY (s.name_en = ?) DESC, (s.name_en LIKE ?) DESC, s.stage_id LIMIT ?",
            (f"%{q}%", f"%{q}%", q, f"{q}%", limit)).fetchall()
    out = [{"stage_id": r["stage_id"], "name": r["name_en"], "map": r["map"],
            "crowns": len(json.loads(r["stars"] or "[]") or [1])} for r in rows]
    con.close()
    return out


# --- the stage ----------------------------------------------------------------

def stage_profile(stage_id: int, crown: int | None = None) -> dict:
    con = _connect()
    s = con.execute("SELECT s.*, m.name_en AS map_name, m.stars FROM stage s LEFT JOIN map m USING(map_id) "
                    "WHERE s.stage_id = ?", (stage_id,)).fetchone()
    if s is None:
        raise ValueError(f"no stage {stage_id}")
    stars = [int(x) for x in json.loads(s["stars"] or "[]")] or [100]
    crown = min(max(crown or len(stars), 1), len(stars))
    crown_mag = stars[crown - 1] / 100
    # A 4th crown is the 4-crown rule: Rare and Special deploy only.
    restriction = "4crown" if crown == 4 else "none"

    traits = defaultdict(set)
    for r in con.execute("SELECT enemy_id, trait FROM enemy_trait"):
        traits[r[0]].add(r[1])
    abil = defaultdict(set)
    for r in con.execute("SELECT enemy_id, ability FROM enemy_ability"):
        abil[r[0]].add(r[1])

    best: dict[int, dict] = {}
    for r in con.execute(
            "SELECT se.enemy_id, se.mag_hp, se.mag_atk, e.name_en, e.hp, e.dps, e.range, e.ld_start, e.ld_range,"
            " e.attack_type, e.speed FROM stage_enemy se JOIN enemy e USING(enemy_id) WHERE se.stage_id = ?",
            (stage_id,)):
        hp = (r["hp"] or 0) * (r["mag_hp"] or 100) / 100 * crown_mag
        dps = (r["dps"] or 0) * (r["mag_atk"] or 100) / 100 * crown_mag
        reach = max(r["range"] or 0, (r["ld_start"] or 0) + (r["ld_range"] or 0))
        e = {"enemy_id": r["enemy_id"], "name": r["name_en"] or f"enemy {r['enemy_id']}", "hp": round(hp),
             "dps": round(dps), "range": r["range"] or 0, "reach": reach, "area": r["attack_type"],
             "speed": r["speed"], "traits": sorted(traits[r["enemy_id"]]),
             "abilities": sorted(abil[r["enemy_id"]]), "mag_hp": r["mag_hp"], "mag_atk": r["mag_atk"]}
        e["threat"] = math.sqrt(max(hp, 1) * max(dps, 1))
        if r["enemy_id"] not in best or e["threat"] > best[r["enemy_id"]]["threat"]:
            best[r["enemy_id"]] = e
    enemies = sorted(best.values(), key=lambda e: -e["threat"])
    total = sum(e["threat"] for e in enemies) or 1
    for e in enemies:
        e["weight"] = e["threat"] / total
    if enemies:
        max(enemies, key=lambda e: e["hp"])["boss"] = True

    trait_w = defaultdict(float)
    hazard_w = defaultdict(float)
    for e in enemies:
        for t in e["traits"]:
            trait_w[t] += e["weight"]
        for a in e["abilities"]:
            if a in ENEMY_HAZARD:
                hazard_w[ENEMY_HAZARD[a]] += e["weight"]

    guide = con.execute("SELECT section, body FROM doc WHERE source = 'fandom' AND title = ? "
                        "ORDER BY length(body) DESC LIMIT 1", (s["name_en"],)).fetchone()
    con.close()
    return {
        "stage_id": stage_id, "name": s["name_en"], "map": s["map_name"], "map_id": s["map_id"],
        "crown": crown, "crowns": len(stars), "crown_mag": stars[crown - 1], "restriction": restriction,
        "base_hp": s["base_hp"], "length": s["length"], "enemies": enemies,
        "trait_weight": dict(sorted(trait_w.items(), key=lambda kv: -kv[1])),
        "hazards": dict(sorted(hazard_w.items(), key=lambda kv: -kv[1])),
        "guide": {"section": guide["section"], "text": guide["body"][:1200]} if guide else None,
    }


# --- your units -----------------------------------------------------------------

def _unit_data() -> dict:
    """Base stats, level curves, crit chance and talent stat buffs from the DB."""
    con = _connect()
    units = json.loads((engine.ROOT / "parsed" / "units.json").read_text(encoding="utf-8"))
    base = {}
    for r in con.execute("SELECT unit_id, form, hp, attack_power, dps, range, ld_start, ld_range, cost,"
                         " recharge_s, speed, knockbacks FROM unit_form"):
        base[(r["unit_id"], r["form"])] = dict(r)
    crit = {}
    for r in con.execute("SELECT unit_id, form, params FROM unit_form_ability WHERE ability = 'Critical'"):
        try:
            crit[(r["unit_id"], r["form"])] = json.loads(r["params"]).get("4", [0])[0]
        except (ValueError, AttributeError, IndexError, TypeError):
            pass
    buffs = defaultdict(dict)
    for r in con.execute("SELECT unit_id, name, effect FROM talent WHERE kind = 'talent'"):
        m = re.search(r"up to (\d+)%", r["effect"] or "") or re.search(r"Adds an? (\d+)%", r["effect"] or "")
        if m and r["name"] in ("Defense Buff", "Attack Buff", "Critical"):
            buffs[r["unit_id"]][r["name"]] = int(m.group(1))
    con.close()
    curves = {int(k): v.get("level_curve") or [] for k, v in units.items()}
    return {"base": base, "crit": crit, "buffs": buffs, "curves": curves}


def _loadout(u: dict) -> tuple[str, bool, int] | None:
    """(form, talents, level) you field this unit in, or None if not yours."""
    if not cmb.owned(u):
        return None
    forms = [f["form"] for f in u["forms"]]
    if u["rarity"] in ("Uber Rare", "Legend Rare"):
        inv = u.get("inv") or {}
        if inv.get("ultra_form") and "ultra" in forms:
            form = "ultra"
        elif inv.get("true_form") and "true" in forms:
            form = "true"
        else:
            form = "evolved" if "evolved" in forms else forms[-1]
        level = (engine._inventory().get(u["id"]) or {}).get("level") or UBER_DEFAULT_LEVEL
        return form, bool(inv.get("talents")) and bool(u.get("talents")), int(level)
    non_ultra = [f for f in forms if f != "ultra"]
    return (non_ultra or forms)[-1], bool(u.get("talents")), NONUBER_LEVEL


def candidates(catalog: dict, profile: dict, uber_cap: int) -> list[dict]:
    data = _unit_data()
    allowed = set(engine.RESTRICTIONS[profile["restriction"]]["rarities"])
    out = []
    for u in catalog["units"]:
        if u["rarity"] not in allowed:
            continue
        is_uber = u["rarity"] in ("Uber Rare", "Legend Rare")
        if is_uber and uber_cap <= 0:
            continue
        lo = _loadout(u)
        if lo is None:
            continue
        form, talents, level = lo
        b = data["base"].get((u["id"], form))
        if not b or not b["hp"]:
            continue
        m = level_multiplier(data["curves"].get(u["id"], []), level) * TREASURE
        bf = data["buffs"].get(u["id"], {}) if talents else {}
        kit = engine.unit_kit(u, form, talents)
        crit = data["crit"].get((u["id"], form), 0) + bf.get("Critical", 0)
        cost = engine.slot_cost(u, form, talents) * engine.CH2
        out.append({
            "unit": u, "unit_id": u["id"], "name": engine._form(u, form).get("name") or u["name"],
            "form": form, "talents": talents, "level": level, "uber": is_uber,
            "hp": b["hp"] * m * (1 + bf.get("Defense Buff", 0) / 100),
            "dps": (b["dps"] or 0) * m * (1 + bf.get("Attack Buff", 0) / 100),
            "range": b["range"] or 0, "reach": max(b["range"] or 0, (b["ld_start"] or 0) + (b["ld_range"] or 0)),
            "cost": cost, "recharge": _recharge(b["recharge_s"]), "kb": b["knockbacks"] or 1,
            "traits": kit["traits"], "abilities": kit["abilities"], "immunities": kit["immunities"],
            "crit": crit / 100, "tier": _my_tier(u, profile["restriction"]),
        })
    return out


def _my_tier(u: dict, restriction: str) -> str | None:
    mine = [v for k, v in (u.get("my_tiers") or {}).items() if k.startswith("4_crown")]
    if restriction != "4crown" or not mine:
        return None
    return min(mine, key=lambda t: TIER_ORDER.index(t) if t in TIER_ORDER else 99)


# --- matchups -------------------------------------------------------------------

def matchup(c: dict, e: dict) -> dict:
    hits = bool(c["traits"] & set(e["traits"]))
    mult = max([TRAIT_MULT[a] for a in c["abilities"] if a in TRAIT_MULT], default=1.0) if hits else 1.0
    if "Metal" in e["traits"]:
        # Metal takes 1 damage from anything but a critical hit (2x, ignoring Metal).
        mult = 2 * c["crit"] if c["crit"] else 0.0
    safe = c["range"] > e["reach"]
    reach_factor = 1.0 if safe else OUTRANGED
    copies = min(MAX_COPIES, max(1.0, COPY_WINDOW / c["recharge"]))
    share = c["dps"] * mult * reach_factor * copies / max(e["hp"], 1)
    taken = min([TAKEN_MULT[a] for a in c["abilities"] if a in TAKEN_MULT], default=1.0) if hits else 1.0
    cc = max([CC_WEIGHT[a] for a in c["abilities"] if a in CC_WEIGHT], default=0.0) if hits else 0.0
    return {"share": share, "ehp": c["hp"] / taken, "cc": cc * reach_factor, "safe": safe, "mult": mult, "hits": hits}


def _score(picks: list[dict], profile: dict, mats: dict) -> float:
    total = 0.0
    picks = [p for p in picks if id(p) in mats]   # combo-only members do not fight
    for e in profile["enemies"]:
        share = sum(mats[id(p)][e["enemy_id"]]["share"] for p in picks)
        cc = sum(mats[id(p)][e["enemy_id"]]["cc"] for p in picks)
        total += e["weight"] * ((1 - math.exp(-share * KILL_WINDOW)) + CC_BONUS * min(1.0, cc))
    for imm, w in profile["hazards"].items():
        n = sum(1 for p in picks if imm in p["immunities"])
        total += IMMUNITY_BONUS * w * min(1.0, n / 3)
    return total


def _tier_factor(c: dict) -> float:
    if not c["tier"]:
        return 1.0
    return 1 + TIER_NUDGE * (TIER_ORDER.index("B") - TIER_ORDER.index(c["tier"]))


def _meat_score(c: dict, profile: dict, mats: dict) -> float:
    ehp = sum(e["weight"] * mats[id(c)][e["enemy_id"]]["ehp"] for e in profile["enemies"]) or c["hp"]
    return ehp / max(c["cost"], 50) / max(c["recharge"], 2) * _tier_factor(c)


# --- the plan ---------------------------------------------------------------------

def plan(stage_id: int, crown: int | None = None, uber_cap: int = 0, catalog: dict | None = None) -> dict:
    catalog = catalog or engine.load_catalog()
    units = {u["id"]: u for u in catalog["units"]}
    profile = stage_profile(stage_id, crown)
    if profile["restriction"] == "4crown":
        uber_cap = 0   # Ubers cannot deploy; they can still be combo-only members
    cands = candidates(catalog, profile, uber_cap)
    mats = {id(c): {e["enemy_id"]: matchup(c, e) for e in profile["enemies"]} for c in cands}

    picks: list[dict] = []
    roles: dict[int, str] = {}
    meat_pool = [c for c in cands if c["cost"] <= MEAT_MAX_COST and c["recharge"] <= MEAT_MAX_RECHARGE]
    for c in sorted(meat_pool, key=lambda c: -_meat_score(c, profile, mats))[:MEATSHIELDS]:
        picks.append(c)
        roles[c["unit_id"]] = "meatshield"

    def gain(c):
        return (_score(picks + [c], profile, mats) - _score(picks, profile, mats)) * _tier_factor(c)

    while len(picks) < engine.SLOTS:
        taken = {p["unit_id"] for p in picks}
        ubers = sum(p["uber"] for p in picks)
        pool = [c for c in cands if c["unit_id"] not in taken and (not c["uber"] or ubers < uber_cap)]
        if not pool:
            break
        best = max(pool, key=gain)
        if gain(best) <= 1e-6 and len(picks) >= MEATSHIELDS + 3:
            break
        picks.append(best)
        roles.setdefault(best["unit_id"], "attacker")

    # Combos. Each is judged by scoring the lineup with and without it: the
    # members it brings fight too (Riceball, Hyper Mr.), the units it evicts stop
    # fighting, and the combo's own value (combos.py) is added on top.
    lineup_abilities = set().union(*(p["abilities"] for p in picks)) if picks else set()
    scored = cmb.score_all(catalog)
    by_id = {c["id"]: c for c in catalog["combos"]}
    by_cand = {c["unit_id"]: c for c in cands}
    page1: list[int] = []
    combo_notes = []
    floor = TIER_ORDER.index(TRY_COMBOS_FROM)
    tried = (r for r in scored if TIER_ORDER.index(r["tier"]) <= floor and r["available"])
    for r in sorted(tried, key=lambda r: -r["score"]):
        combo = by_id[r["id"]]
        if combo["effect"] == "Research Power":
            E = _research_value(combo, picks)
        else:
            E, _ = cmb.effect_value(combo, lineup_abilities)
        if E <= 0:
            continue
        members = list(dict.fromkeys(m["unit_id"] for m in combo["members"]))
        if len(set(page1) | set(members)) > 5:
            combo_notes.append(f"Skipped {combo['name']}: page 1 is full")
            continue
        have = {p["unit_id"] for p in picks}
        need = [uid for uid in members if uid not in have]
        n_drop = max(0, len(picks) + len(need) - engine.SLOTS)
        removable = [p for p in picks if roles[p["unit_id"]] != "meatshield" and p["unit_id"] not in page1
                     and p["unit_id"] not in members]
        before = _score(picks, profile, mats) or 1e-6
        contrib = {id(p): before - _score([q for q in picks if q is not p], profile, mats) for p in removable}
        # Your tier placement protects a unit from eviction: an SSS is the last to go.
        drop = sorted(removable, key=lambda p: contrib[id(p)] * _tier_factor(p) ** 4)[:n_drop]
        if len(drop) < n_drop:
            continue
        # The Uber carry setting caps Ubers that fight. An Uber member past the cap
        # still sits on page 1 for the combo, but is not counted as fighting.
        fighting_ubers = sum(1 for p in picks if p not in drop and p["uber"] and not p.get("combo_only"))
        new_members = []
        for uid in need:
            c = by_cand.get(uid)
            if c and c["uber"]:
                if fighting_ubers < uber_cap:
                    fighting_ubers += 1
                else:
                    c = None
            new_members.append(c or _combo_only(units[uid]))
        trial = [p for p in picks if p not in drop] + new_members
        delta = (_score(trial, profile, mats) - before) / before
        value = E * COMBO_SCALE
        verdict = f"combo worth +{value:.0%}, lineup {delta:+.0%}"
        if value + delta <= (COMBO_MARGIN if drop else 0):
            combo_notes.append(f"Skipped {combo['name']} ({combo['effect']} {combo['level']}): {verdict}")
            continue
        picks = trial
        for p in drop:
            roles.pop(p["unit_id"], None)
        for c in new_members:
            roles[c["unit_id"]] = "combo"
        page1 += [uid for uid in members if uid not in page1]
        dropped = f"; drops {', '.join(p['name'] for p in drop)}" if drop else ""
        combo_notes.append(f"{combo['name']} ({combo['effect']} {combo['level']}): "
                           + ("members already picked" if not need else f"adds {', '.join(c['name'] for c in new_members)}")
                           + f" ({verdict}){dropped}")

    # Arrange: combo members on page 1, then meatshields, then the cheapest units.
    order = sorted(picks, key=lambda p: (p["unit_id"] not in page1,
                                         roles[p["unit_id"]] != "meatshield", p.get("cost", 0)))
    slots = []
    for p in order[:engine.SLOTS]:
        slots.append({"unit_id": p["unit_id"], "form": p["form"], "talents": bool(p["talents"]),
                      "role": roles[p["unit_id"]], "note": _reason(p, profile, mats, roles[p["unit_id"]])})
    # Page 1 must hold every combo member: if more than five are sorted first the
    # combo loop above has already refused the combo, so this holds.
    slots += [None] * (engine.SLOTS - len(slots))

    lineup = {"id": "plan" + str(stage_id), "name": f"{profile['name']} ({profile['crown']}-crown)",
              "purpose": f"Planned for {profile['map']} / {profile['name']}", "slots": slots,
              "notes": _notes(profile, combo_notes, uber_cap)}
    ev = engine.evaluate(lineup, profile["restriction"], units, catalog["combos"])
    return {"stage": {k: v for k, v in profile.items() if k != "enemies"},
            "enemies": profile["enemies"][:15], "lineup": lineup, "restriction": profile["restriction"],
            "uber_cap": uber_cap, "combos": combo_notes,
            "active_combos": [by_id[i]["name"] for i in ev["active"]],
            "effects": ev["effects"], "warnings": ev["warnings"], "summary": ev["summary"]}


def _recharge(raw_s: float | None) -> float:
    """Seconds between spawns on a maxed account: unit_form holds the raw game
    value, before Lv30 research and the treasure take 264 frames off, down to
    the 2 s floor (battlecatsinfo unit.mjs)."""
    if not raw_s:
        return 99.0
    return max(cmb.RECHARGE_FLOOR, round(raw_s * 30) - cmb.MAXED_RESEARCH_CUT) / 30


def _research_value(combo: dict, picks: list[dict]) -> float:
    """combos.research_value, measured on the units this lineup fields."""
    cds = [round(p["recharge"] * 30) for p in picks if p.get("recharge")]
    if not cds:
        return cmb.effect_value(combo)[0]
    v = engine._parse_value(combo["value"])
    return cmb.research_gain(v, cds) * 10 * cmb.RESEARCH_EFFECTIVENESS


def _combo_only(u: dict) -> dict:
    """A member that is in the lineup only for its combo (it cannot deploy here)."""
    lo = _loadout(u)
    forms = [f["form"] for f in u["forms"]]
    form = lo[0] if lo else forms[-1]
    return {"unit": u, "unit_id": u["id"], "name": engine._form(u, form).get("name") or u["name"],
            "form": form, "talents": bool(lo and lo[1]), "uber": u["rarity"] in ("Uber Rare", "Legend Rare"),
            "cost": engine.slot_cost(u, form, False) * engine.CH2, "combo_only": True,
            "abilities": set(), "immunities": set(), "traits": set()}


def _reason(p: dict, profile: dict, mats: dict, role: str) -> str:
    if p.get("combo_only"):
        return "combo-only: sits on page 1 for its combo, not deployed"
    m = mats.get(id(p), {})
    top = profile["enemies"][:6]
    bits = []
    good = [e for e in top if m.get(e["enemy_id"], {}).get("hits")]
    if good:
        bits.append("targets " + ", ".join(e["name"] for e in good[:3]))
    safe = [e for e in top if m.get(e["enemy_id"], {}).get("safe")]
    if safe and len(safe) < len(top):
        bits.append(f"outranges {len(safe)}/{len(top)} top threats")
    elif top and len(safe) == len(top):
        bits.append("outranges every top threat")
    imm = [i for i in profile["hazards"] if i in p["immunities"]]
    if imm:
        bits.append("immune to " + ", ".join(imm))
    head = {"meatshield": "Meatshield", "attacker": "Pick", "combo": "Combo member"}.get(role, role)
    return f"{head}: " + ("; ".join(bits) if bits else "generalist")


def _notes(profile: dict, combo_notes: list[str], uber_cap: int) -> str:
    tw = ", ".join(f"{t} {w:.0%}" for t, w in list(profile["trait_weight"].items())[:5])
    hz = ", ".join(f"{h} {w:.0%}" for h, w in list(profile["hazards"].items())[:4]) or "none"
    lines = [f"Crown {profile['crown']} ({profile['crown_mag']}% magnification), restriction {profile['restriction']}, "
             f"Uber carry {uber_cap}.",
             f"Threat by trait: {tw}. Hazards: {hz}.",
             "Assumes every non-limited non-Uber is owned (max form, talents, Lv50) and Ubers per inventory.yaml."]
    lines += combo_notes
    return "\n".join(lines)
