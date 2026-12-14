"""The lineup builder's rules: catalog, restrictions, cat combos, coverage.

serve.py (the browser builder), render.py (PNG and markdown) and check.py (the
terminal) all evaluate a lineup through `evaluate()`, so the page, the exported
files and any answer Claude gives agree on which combos are live.

A set of lineups lives in lineups/<slug>/lineups.json:

    {"version": 1, "title": "4-Crown SoL", "restriction": "4crown", "notes": "...",
     "lineups": [{"id": "l1a2b3c4", "name": "Early SoL", "purpose": "...", "notes": "...",
                  "slots": [{"unit_id": 148, "form": "true", "talents": true,
                             "role": "meatshield", "note": "..."}, null, ...]}]}

`slots` always has 10 entries: 0-4 are page 1 of the battle bar, 5-9 page 2.

Three game rules the builder relies on:

* A combo member is satisfied by that unit at the combo's form **or any later
  form**. Rich Cat III's evolved form completes Itchy Riches; its True Form
  completes both Itchy Riches and Offshore Accounts.
* Combos are read from the **top row** (page 1, slots 1-5) only. Fandom's Cat
  Combo page: "When using a combination of certain Cats within the top row";
  Miraheze on Sakura: "by putting her in the first row, she will activate" her
  combo. A member sitting on page 2 does nothing.
* Combos come from the lineup, not from what is deployed. A unit the stage
  forbids from being deployed (an Uber on 4-crown) still contributes its
  combos. Fandom's Legend Stages page: on 4-crown "you can still have units of
  other rarities in your lineup, allowing you to use all the Cat Combos you want."
  It costs a top-row slot.

Same-effect combos add: two Attack Sm combos give +20%, not the larger of the
two (ThanksFeanor's CatCombo guide: "Combos of the same type stack additively").
"""

from __future__ import annotations

import json
import os
import re
import sqlite3
import sys
import uuid
from collections import defaultdict
from pathlib import Path

import yaml

HERE = Path(__file__).parent
ROOT = HERE.parents[1]
# Appended, not prepended: tools/tierlist has its own render.py, and this
# folder's must win when serve.py imports it.
sys.path.append(str(ROOT / "tools" / "tierlist"))
sys.path.append(str(ROOT / "scripts"))

import core as tl  # noqa: E402  the tier list maker's catalog and icon cache

from common import DB, USER  # noqa: E402

LINEUPS = ROOT / "lineups"
SLOTS = 10
COMBO_ROW = range(0, 5)  # only page 1 activates combos
FORM_IDX = {"normal": 0, "evolved": 1, "true": 2, "ultra": 3}
SLUG_RE = tl.SLUG_RE

# The database stores Chapter 1 cost. The Organize screen, and every stage
# outside EoC Chapter 1 and 3, charges the Chapter 2 price: 1.5x. Miraheze's
# cost notes give the ratio (e.g. Helmet Cat 1,100 / 1,650 / 2,200), and the
# user's screenshot shows Gravicci (2,940 in the database) at 4,410.
CH2 = 1.5

RARITIES = ["Normal", "Special", "Rare", "Super Rare", "Uber Rare", "Legend Rare"]

# Which rarities may be *deployed*. Anything else can still sit in the lineup
# for its combos. The 4-crown rule is from Miraheze and Fandom prose: Rare and
# Special only. Super Rares (Ogre Cat, Soap Cat, Kotatsu Cat), Normals (Titan,
# King Dragon) and Ubers (Chicken Cat) are each named as unusable there.
RESTRICTIONS = {
    "none": {"label": "No restriction", "rarities": RARITIES},
    "4crown": {"label": "4-Crown SoL / UL (Rare + Special deploy)", "rarities": ["Rare", "Special"]},
}

# Combos that battlecatsinfo leaves without an English effect name. Translated
# from the TW text; 249's effect is left in the original rather than guessed.
EFFECT_FALLBACK = {
    "「波動無効」的効果": "Wave Immunity (grant)",
    "「烈波無効」的效果": "Surge Immunity (grant)",
    "「烈波無効」的効果": "Surge Immunity (grant)",
    "降低生産成本": "Unit Cost Down",
}

# Combos whose effect only reaches part of the lineup. Miraheze, Fedora Cat:
# Blue Strike's Research Power "does not work for non-Ranger units", and the
# other Ranger pages describe their Strike combos the same way. Their effect is
# reported under its own name so it never looks like a lineup-wide buff.
SCOPED_COMBOS = {cid: "Nyanko Rangers only" for cid in (249, 250, 251, 252, 253, 255)}
NAME_FALLBACK = {255: "Gold Silver Strike"}  # Miraheze's name for it

# Combo effects that matter in battle, as opposed to research/accounting/base
# effects. Used to sort the combo finder, not to hide anything.
BATTLE_EFFECTS = {
    "Unit Attack", "Unit Defense", "Unit Speed", "Starting Money", "Worker Cat Start Level",
    "Worker Cat Max", "Cat Cannon Power", "Cat Cannon Recharge", "Cannon Start Level",
    "Cat Base Defense", "Accounting Power", "Research Power", "Unit Cost Down",
    "Wave Immunity (grant)", "Surge Immunity (grant)",
    '"Critical" Rate', '"Freeze" Effect', '"Knockback" Effect', '"Massive Damage" Effect',
    '"Resistant" Effect', '"Slow" Effect', '"Strengthen" Effect', '"Strong" Effect',
    '"Weaken" Effect', '"Witch Killer" Effect', '"Eva Angel Killer" Effect',
}

# How combos with the same effect combine (see the module docstring).
STACKING = "sum"

# Abilities worth surfacing in the coverage panel, in display order.
KEY_ABILITIES = [
    "Long Distance", "Omni Strike", "Wave Attack", "Mini-Wave", "Surge Attacks", "Mini-Surge",
    "Explosion", "Critical", "Metal Killer", "Freeze", "Slow", "Weaken", "Knockback", "Curse",
    "Warp", "Barrier Breaker", "Shield Piercing", "Zombie Killer", "Soulstrike",
    "Behemoth Slayer", "Colossus Slayer", "Sage Slayer", "Witch Killer", "EVA Angel Killer",
    "Massive Damage", "Insane Damage", "Strong Against", "Resistant", "Insanely Tough",
    "Wave Shield", "Kamikaze", "Money Up", "Dodge Attack", "Survive", "Savage Blow",
    "Strengthen", "Conjure", "Counter-Surge",
]
KEY_IMMUNITIES = [
    "Waves", "Surge", "Explosions", "Freeze", "Slow", "Weaken", "Knockback", "Warp",
    "Curse", "Toxic", "Boss Shockwave",
]
TRAITS = ["Red", "Floating", "Dark", "Metal", "Angel", "Alien", "Zombie", "Relic", "Aku", "Traitless"]

# Talents that only change numbers, not what a unit can do.
STAT_TALENTS = {"Defense Buff", "Attack Buff", "Move Speed Up", "Cost Down", "Recover Speed Up",
                "Attack Frequency Up"}


# --- catalog -----------------------------------------------------------------

def _connect() -> sqlite3.Connection:
    db = DB / "bc.sqlite"
    if not db.exists():
        sys.exit(f"No database at {db}. Run: python scripts/update.py")
    con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    return con


def _inventory() -> dict[int, dict]:
    path = USER / "inventory.yaml"
    if not path.exists():
        return {}
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    return {int(k): v for k, v in (data.get("units") or {}).items()}


def _my_tiers() -> dict[int, dict[str, str]]:
    """unit_id -> {list title: tier label} from the user's own tier lists."""
    out: dict[int, dict[str, str]] = defaultdict(dict)
    for info in tl.all_lists():
        if info["slug"].endswith("_xskull"):
            continue
        try:
            data = tl.load_list(info["slug"])
        except (OSError, ValueError):
            continue
        for tier in data.get("tiers", []):
            for it in tier.get("items", []):
                out[it["unit_id"]].setdefault(info["slug"], tier["label"])
    return out


def load_catalog() -> dict:
    """The tier list catalog plus per-form battle stats, talents, ownership and combos."""
    cat = tl.load_catalog()
    by_id = {u["id"]: u for u in cat["units"]}
    con = _connect()

    for r in con.execute(
        "SELECT unit_id, form, cost, recharge_s, range, hp_at_max, attack_at_max, dps_at_max,"
        " speed, knockbacks, attack_type, ld_start, ld_range FROM unit_form"
    ):
        u = by_id.get(r["unit_id"])
        if not u:
            continue
        for f in u["forms"]:
            if f["form"] == r["form"]:
                f.update(cost=r["cost"], recharge=r["recharge_s"], range=r["range"],
                         hp=r["hp_at_max"], atk=r["attack_at_max"],
                         dps=round(r["dps_at_max"] or 0), speed=r["speed"], kb=r["knockbacks"],
                         area=r["attack_type"], ld=[r["ld_start"], r["ld_range"]] if r["ld_range"] else None,
                         traits=[], abilities=[], immunities=[])

    def per_form(sql: str, key: str, strip: str = "") -> None:
        for r in con.execute(sql):
            u = by_id.get(r[0])
            if not u:
                continue
            for f in u["forms"]:
                if f["form"] == r[1] and key in f:
                    f[key].append(r[2].replace(strip, "") if strip else r[2])

    per_form("SELECT unit_id, form, trait FROM unit_form_trait", "traits")
    per_form("SELECT unit_id, form, ability FROM unit_form_ability", "abilities")
    per_form("SELECT unit_id, form, immunity FROM unit_form_immunity", "immunities", "Immune to ")

    for u in cat["units"]:
        u["talents"] = []
        u["cost_down"] = 0
    for r in con.execute("SELECT unit_id, slot, kind, name, max_level, np_cost_total, effect, params FROM talent ORDER BY unit_id, slot"):
        u = by_id.get(r["unit_id"])
        if u:
            u["talents"].append({"kind": r["kind"], "name": r["name"], "max": r["max_level"],
                                 "np": r["np_cost_total"], "effect": r["effect"]})
            if r["name"] == "Cost Down" and r["params"]:
                # params[1] is the Chapter 1 reduction at max level: Balrog's is
                # 500, which takes his 3,000c Organize price to the 2,250c the
                # user's screenshot shows.
                u["cost_down"] += json.loads(r["params"])[1]

    xs: dict[int, dict] = {}
    for r in con.execute(
        "SELECT unit_id, variant, tier, tier_rank FROM rating WHERE scope='cumulative' AND unit_id IS NOT NULL"
    ):
        best = xs.get(r["unit_id"])
        if best is None or r["tier_rank"] < best["rank"]:
            xs[r["unit_id"]] = {"tier": r["tier"], "rank": r["tier_rank"], "variant": r["variant"]}
    banner_xs: dict[int, dict] = {}
    for r in con.execute(
        "SELECT unit_id, tier, tier_rank FROM rating WHERE scope='banner' AND unit_id IS NOT NULL"
        " AND variant IN ('base','true')"
    ):
        b = banner_xs.get(r["unit_id"])
        if b is None or r["tier_rank"] < b["rank"]:
            banner_xs[r["unit_id"]] = {"tier": r["tier"], "rank": r["tier_rank"]}

    for r in con.execute("SELECT unit_id, is_limited FROM unit"):
        if r["unit_id"] in by_id:
            by_id[r["unit_id"]]["limited"] = bool(r["is_limited"])

    rated = set(xs)
    inv = _inventory()
    mine = _my_tiers()
    for u in cat["units"]:
        uid = u["id"]
        u["xskull"] = xs.get(uid) or banner_xs.get(uid)
        u["my_tiers"] = mine.get(uid, {})
        rec = inv.get(uid)
        # The inventory only tracks the 207 units on XSkull's cumulative list, so
        # silence about anything else means "not recorded", never "not owned".
        if rec:
            u["owned"] = "yes" if rec.get("owned") else "no"
            u["inv"] = {k: bool(rec.get(k)) for k in ("true_form", "ultra_form", "talents", "ultra_talents", "boosted")}
        else:
            u["owned"] = "no" if uid in rated else "unknown"

    combos = load_combos(con)
    con.close()
    member_of: dict[int, list[int]] = defaultdict(list)
    for c in combos:
        for m in c["members"]:
            member_of[m["unit_id"]].append(c["id"])
    for u in cat["units"]:
        u["combos"] = member_of.get(u["id"], [])
    cat["combos"] = combos
    return cat


def load_combos(con: sqlite3.Connection | None = None) -> list[dict]:
    own = con is None
    con = con or _connect()
    combos: dict[int, dict] = {}
    for r in con.execute("SELECT * FROM cat_combo WHERE size > 0 ORDER BY combo_id"):
        effect = r["effect_en"] or EFFECT_FALLBACK.get(r["effect_tw"] or "", r["effect_tw"] or "?")
        scope = SCOPED_COMBOS.get(r["combo_id"])
        combos[r["combo_id"]] = {
            "id": r["combo_id"],
            "name": r["name_en"] or NAME_FALLBACK.get(r["combo_id"]) or r["name_tw"] or f"Combo {r['combo_id']}",
            "effect": f"{effect} ({scope})" if scope else effect, "scope": scope,
            "level": r["level_en"], "value": r["value"], "size": r["size"],
            "battle": effect in BATTLE_EFFECTS and not scope, "members": [],
        }
    for r in con.execute("SELECT combo_id, unit_id, form_idx FROM cat_combo_member ORDER BY combo_id, unit_id"):
        if r["combo_id"] in combos:
            combos[r["combo_id"]]["members"].append({"unit_id": r["unit_id"], "form_idx": r["form_idx"]})
    if own:
        con.close()
    return list(combos.values())


# --- evaluation --------------------------------------------------------------

def _form(unit: dict, form: str) -> dict:
    return tl.form_of(unit, form)


def unit_kit(unit: dict, form: str, talents: bool) -> dict:
    """Traits, abilities and immunities of one slot, with talents folded in."""
    f = _form(unit, form)
    traits = set(f.get("traits") or [])
    abilities = set(f.get("abilities") or [])
    immunities = set(f.get("immunities") or [])
    from_talents: list[str] = []
    if talents:
        for t in unit.get("talents", []):
            n = t["name"] or ""
            if n in STAT_TALENTS or n.startswith("Resist "):
                continue
            if n.startswith("Immune to "):
                immunities.add(n[len("Immune to "):])
            elif n.startswith("Target "):
                traits.add(n[len("Target "):])
            elif n == "Explosion Attack":
                abilities.add("Explosion")
            else:
                abilities.add(n)
            from_talents.append(n)
    return {"traits": traits, "abilities": abilities, "immunities": immunities, "from_talents": from_talents}


def slot_cost(unit: dict, form: str, talents: bool) -> int:
    """Chapter 1 cost of one slot, with a Cost Down talent counted at max level."""
    cost = _form(unit, form).get("cost") or 0
    return max(0, cost - (unit.get("cost_down", 0) if talents else 0))


def _parse_value(v) -> float:
    if isinstance(v, (int, float)):
        return v
    try:
        return float(str(v).replace(",", ""))
    except ValueError:
        return 0


def evaluate(lineup: dict, restriction: str, units: dict[int, dict], combos: list[dict]) -> dict:
    allowed = set(RESTRICTIONS.get(restriction, RESTRICTIONS["none"])["rarities"])
    slots = list(lineup.get("slots") or [])[:SLOTS]
    slots += [None] * (SLOTS - len(slots))

    have: dict[int, int] = {}      # top row only: what combos can see
    below: dict[int, int] = {}     # page 2: present, but invisible to combos
    seen: dict[int, int] = {}
    slot_info = []
    warnings = []
    for i, s in enumerate(slots):
        if not s or s.get("unit_id") is None:
            slot_info.append(None)
            continue
        u = units.get(s["unit_id"])
        if u is None:
            slot_info.append({"index": i, "error": f"unknown unit {s['unit_id']}"})
            warnings.append(f"Slot {i + 1}: unit {s['unit_id']} is not in the database")
            continue
        if s["unit_id"] in seen:
            warnings.append(f"{u['name']} is in slots {seen[s['unit_id']] + 1} and {i + 1}; the game allows one copy")
        seen[s["unit_id"]] = i
        fi = FORM_IDX.get(s.get("form", "normal"), 0)
        row = have if i in COMBO_ROW else below
        row[s["unit_id"]] = max(row.get(s["unit_id"], -1), fi)
        f = _form(u, s.get("form", "normal"))
        kit = unit_kit(u, s.get("form", "normal"), bool(s.get("talents")))
        deployable = u["rarity"] in allowed
        slot_info.append({
            "index": i, "unit_id": u["id"], "name": f["name"], "unit_name": u["name"], "rarity": u["rarity"],
            "form": f["form"], "deployable": deployable, "owned": u.get("owned"),
            "cost": slot_cost(u, s.get("form", "normal"), bool(s.get("talents"))),
            "cost_ch2": round(slot_cost(u, s.get("form", "normal"), bool(s.get("talents"))) * CH2),
            "recharge": f.get("recharge"), "range": f.get("range"), "dps": f.get("dps"), "hp": f.get("hp"),
            "traits": sorted(kit["traits"]), "abilities": sorted(kit["abilities"]),
            "immunities": sorted(kit["immunities"]), "from_talents": kit["from_talents"],
            "role": s.get("role"),
        })
        if not deployable:
            if i in COMBO_ROW:
                warnings.append(f"{f['name']} ({u['rarity']}) cannot be deployed under this restriction; it is there for its combos")
            else:
                warnings.append(f"{f['name']} is on page 2: it cannot be deployed here and combos only read page 1, so this slot does nothing")
        if u.get("owned") == "no":
            warnings.append(f"{u['name']} is not owned according to user/inventory.yaml")

    active, near = [], []
    for c in combos:
        missing, upgrade, move = [], [], []
        for m in c["members"]:
            got = have.get(m["unit_id"])
            if got is None:
                (move if below.get(m["unit_id"], -1) >= m["form_idx"] else missing).append(m)
            elif got < m["form_idx"]:
                upgrade.append(m)
        short = len(missing) + len(upgrade) + len(move)
        if short == 0:
            active.append(c)
        elif (short <= 2 and short < c["size"]) or not missing:
            # Partly assembled, every member present but in too early a form,
            # or a member sitting on page 2 where combos cannot see it.
            near.append({**c, "missing": missing, "upgrade": upgrade, "move": move})

    effects: dict[str, dict] = {}
    for c in active:
        e = effects.setdefault(c["effect"], {"effect": c["effect"], "combos": [], "total": 0, "best": 0})
        v = _parse_value(c["value"])
        e["combos"].append(c["id"])
        e["total"] += v
        e["best"] = max(e["best"], v)
    for e in effects.values():
        e["applied"] = e["total"] if STACKING == "sum" else e["best"]

    live = [s for s in slot_info if s and "error" not in s and s["deployable"]]
    coverage = {
        "traits": {t: [s["index"] for s in live if t in s["traits"]] for t in TRAITS},
        "abilities": {a: [s["index"] for s in live if a in s["abilities"]] for a in KEY_ABILITIES},
        "immunities": {i: [s["index"] for s in live if i in s["immunities"]] for i in KEY_IMMUNITIES},
    }
    costs = sorted(s["cost_ch2"] for s in live)
    summary = {
        "deployable": len(live),
        "combo_only": sum(1 for s in slot_info if s and "error" not in s and not s["deployable"]),
        "empty": sum(1 for s in slot_info if s is None),
        "cost_total_ch2": sum(costs),
        "cheap_units": sum(1 for s in live if (s["cost"] or 0) <= 250 and (s["recharge"] or 99) <= 14),
        "max_range": max((s["range"] or 0 for s in live), default=0),
        "costs_ch2": costs,
    }
    return {"slots": slot_info, "active": [c["id"] for c in active], "near": near, "effects": list(effects.values()),
            "coverage": coverage, "summary": summary, "warnings": warnings, "stacking": STACKING}


# --- files -------------------------------------------------------------------

def set_dir(slug: str) -> Path:
    if not SLUG_RE.match(slug):
        raise ValueError(f"bad lineup set name: {slug!r} (use a-z, 0-9, - and _)")
    return LINEUPS / slug


def load_set(slug: str) -> dict:
    data = json.loads((set_dir(slug) / "lineups.json").read_text(encoding="utf-8"))
    for lu in data.get("lineups", []):
        slots = list(lu.get("slots") or [])[:SLOTS]
        lu["slots"] = slots + [None] * (SLOTS - len(slots))
    return data


def save_set(slug: str, data: dict) -> Path:
    folder = set_dir(slug)
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / "lineups.json"
    tmp = path.with_name(f"lineups.json.{uuid.uuid4().hex}.tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    os.replace(tmp, path)
    return path


def new_set(title: str, restriction: str = "4crown") -> dict:
    return {"version": 1, "title": title, "restriction": restriction, "notes": "",
            "lineups": [new_lineup("Lineup 1")]}


def new_lineup(name: str) -> dict:
    return {"id": "l" + uuid.uuid4().hex[:8], "name": name, "purpose": "", "notes": "", "slots": [None] * SLOTS}


def all_sets() -> list[dict]:
    out = []
    if LINEUPS.exists():
        for d in sorted(LINEUPS.iterdir()):
            f = d / "lineups.json"
            if f.exists():
                try:
                    data = json.loads(f.read_text(encoding="utf-8"))
                except (ValueError, OSError):
                    continue
                out.append({"slug": d.name, "title": data.get("title") or d.name,
                            "count": len(data.get("lineups", []))})
    return out


def slugify(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", text.lower()).strip("_")[:64] or "lineups"
