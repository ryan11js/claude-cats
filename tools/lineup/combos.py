"""What a cat combo is worth: the model behind the combo tier list and the planner.

A combo is meta when three things line up:

1. **The effect is big where it counts.** Sizes are game data (battlecatsinfo's
   combos_scheme.json), and they come in four scales, not one:

       Unit Attack, Unit Speed          Sm 10%  M 15%  L 20%  XL 30%
       Unit Defense, every ability boost Sm 10%  M 20%  L 30%  XL 50%
       Research Power                    Sm 10   M 20   L 30   XL 50   (see below)
       Starting Money                    Sm 300  M 500  L 1000 XL 2000

   Research is not a percentage of anything. battlecatsinfo's unit.mjs computes
   recharge as max(60, cd - research - treasure - combo/10) frames, where the
   combo term is value x 26.4: Sm takes 26.4 frames (0.88 s) off every unit's
   recharge, M 1.76 s, L 2.64 s, XL 4.4 s. A flat cut means its worth depends on
   who is in the lineup. A meatshield already at the 2 s floor gains nothing, a
   100 s Uber gains 1-3%, and a 4-10 s attacker or wall spawns 20-100% faster.
   So Research is valued as the spawn-rate gain averaged over the units in your
   saved lineups (lineups/*/lineups.json), the units you actually field.

2. **It costs few slots.** Page 1 has five. A member you would field anyway costs
   nothing; a filler unit costs a whole slot. Quality is the best of XSkull's
   rating and your own tier lists. Ubers and limited units count at their real
   strength: meta is meta, whether or not a restriction or your box lets you use
   it. (The planner still checks ownership and deployability when it builds an
   actual lineup.)

3. **Its members pull double duty.** A member that also powers another worthwhile
   combo (Jiangshi in Tiny Ancient Hunt, Cameraman in Little Warriors) means one
   slot pays twice.

    dead slots D = sum over members of (1 - quality)
    score = E / (D + SIZE_COST x size) x (1 + SHARE_BONUS x shared combos)

A combo is **meta** when it lands in S or above. The weights below are judgment
calls, not game data, and are listed in one place so they can be argued with.
Your own tiers in lineups/_combo_tiers.json override the computed ones.
"""

from __future__ import annotations

import json
import statistics
from collections import defaultdict
from functools import lru_cache

import engine

OVERRIDES = engine.LINEUPS / "_combo_tiers.json"

# Value of one combo, per unit of its effect. "per" is the effect size that earns
# `w` points, so a +10% Unit Attack combo is worth 1.0.
EFFECT_WEIGHT = {
    "Unit Attack": (10, 1.0),
    "Unit Defense": (10, 0.8),        # offence decides more stages than bulk
    "Wave Immunity (grant)": (1, 1.0),
    "Surge Immunity (grant)": (1, 1.0),
    "Starting Money": (500, 0.5),
    "Worker Cat Start Level": (1, 0.35),
    "Accounting Power": (10, 0.3),
    "Unit Speed": (10, 0.25),
    "Worker Cat Max": (10, 0.2),
    "Cat Cannon Recharge": (20, 0.15),
    "Cat Cannon Power": (20, 0.1),
    "Cannon Start Level": (2, 0.1),
    "Cat Base Defense": (20, 0.05),
}
# Boosts to an ability: only worth something if the lineup has that ability.
CONDITIONAL = {
    '"Slow" Effect': ("Slow", 10, 0.3),
    '"Freeze" Effect': ("Freeze", 10, 0.3),
    '"Knockback" Effect': ("Knockback", 10, 0.2),
    '"Weaken" Effect': ("Weaken", 10, 0.25),
    '"Strong" Effect': ("Strong Against", 10, 0.3),
    '"Massive Damage" Effect': ("Massive Damage", 10, 0.35),
    '"Resistant" Effect': ("Resistant", 10, 0.25),
    '"Strengthen" Effect': ("Strengthen", 10, 0.15),
    '"Critical" Rate': ("Critical", 1, 0.3),
}

# Research, from battlecatsinfo unit.mjs: frames off recharge per point of combo
# value, the treasure-plus-Lv30-research cut every recharge already gets, and the
# floor. All in frames at 30 fps.
RESEARCH_FRAMES_PER_POINT = 2.64
MAXED_RESEARCH_CUT = 264
RECHARGE_FLOOR = 60
# A spawn is only worth something if you can pay for it: on money-bound stages
# faster recharge goes partly unused. 1.0 would trust the spawn-rate gain fully.
RESEARCH_EFFECTIVENESS = 0.8
# Spawn-rate gain per Research level when there are no saved lineups to measure:
# the v16.0 figures over the 47 units in lineups/.
RESEARCH_FALLBACK = {10: 0.104, 20: 0.249, 30: 0.403, 50: 0.635}

SIZE_COST = 0.15        # every page-1 slot costs something, even a great unit's
SHARE_BONUS = 0.1
SHARE_MIN_E = 0.8       # a combo this valuable counts as "worthwhile" for sharing
UNKNOWN_QUALITY = 0.3   # a member neither you nor XSkull has rated
META_TIERS = {"SSS", "SS", "S"}

TIERS = ["SSS", "SS", "S", "A", "B", "C", "D", "E", "F"]
# Lower bound of each tier's score.
TIER_CUTS = [("SSS", 3.0), ("SS", 2.2), ("S", 1.6), ("A", 1.15), ("B", 0.85), ("C", 0.6), ("D", 0.4), ("E", 0.2)]


# The 23-step XSkull scale collapsed to 0..1: SSS 1.0, S ~0.83, A ~0.67, B 0.5.
def _rank_to_q(rank: int) -> float:
    return max(0.05, min(1.0, 1 - (rank - 1) / 18))


TIER_RANK = {t: i + 1 for i, t in enumerate(
    ["SSS", "SS", "S+", "S", "S-", "A+", "A", "A-", "B+", "B", "B-", "C+", "C", "C-",
     "D+", "D", "D-", "E+", "E", "E-", "F+", "F", "F-"])}


def owned(u: dict) -> bool:
    """The planner's ownership rule, chosen by the user: every permanently
    obtainable non-Uber counts as owned; Ubers and Legends only if the inventory
    says so. Informational on the tier list; it never lowers a combo's tier."""
    if u["rarity"] in ("Uber Rare", "Legend Rare"):
        return u.get("owned") == "yes"
    return not u.get("limited", False) or u.get("owned") == "yes"


def member_quality(u: dict) -> tuple[float, str]:
    """(q, why): how good a member is to field on its own, the best of XSkull's
    rating and your own tier lists. No restriction and no ownership enters it."""
    rated = []
    xs = u.get("xskull")
    if xs:
        rated.append((_rank_to_q(xs["rank"]), f"XSkull {xs['tier']}"))
    for slug, tier in (u.get("my_tiers") or {}).items():
        rated.append((_rank_to_q(TIER_RANK.get(tier, 13)), f"{tier} on your {slug}"))
    # A unit someone rated low keeps that rating; the default is only for silence.
    return max(rated) if rated else (UNKNOWN_QUALITY, "unrated")


def research_gain(value: float, cds: list[int]) -> float:
    """Mean spawn-rate gain from `value` points of Research over units whose
    recharge (after maxed research and treasure) is `cds` frames."""
    cut = value * RESEARCH_FRAMES_PER_POINT
    return statistics.mean(t / max(RECHARGE_FLOOR, t - cut) - 1 for t in cds)


@lru_cache(maxsize=1)
def fielded_recharges() -> tuple[int, ...]:
    """Recharge in frames, after maxed research and treasure, of every unit that
    fights in a saved lineup (combo-only slots excluded)."""
    cat = engine.load_catalog()
    units = {u["id"]: u for u in cat["units"]}
    seen: dict[tuple[int, str], int] = {}
    for path in engine.LINEUPS.glob("*/lineups.json"):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        for lu in data.get("lineups", []):
            for s in lu.get("slots") or []:
                if not s or s.get("role") == "combo" or s.get("unit_id") not in units:
                    continue
                rec = engine._form(units[s["unit_id"]], s.get("form") or "normal").get("recharge")
                if rec:
                    seen[(s["unit_id"], s.get("form"))] = max(RECHARGE_FLOOR, round(rec * 30) - MAXED_RESEARCH_CUT)
    return tuple(seen.values())


def research_value(value: float) -> float:
    cds = fielded_recharges()
    gain = research_gain(value, list(cds)) if cds else RESEARCH_FALLBACK.get(int(value), value / 100)
    return gain * 10 * RESEARCH_EFFECTIVENESS


def effect_value(c: dict, abilities: set[str] | None = None) -> tuple[float, bool]:
    """(E, conditional). With `abilities` (the lineup's), a conditional effect
    counts only if some unit has the ability it boosts."""
    if c.get("scope"):
        return 0.0, False
    eff = c["effect"]
    v = engine._parse_value(c["value"])
    if eff == "Research Power":
        return research_value(v), False
    if eff in EFFECT_WEIGHT:
        per, w = EFFECT_WEIGHT[eff]
        return v / per * w, False
    if eff in CONDITIONAL:
        need, per, w = CONDITIONAL[eff]
        if abilities is not None and need not in abilities:
            return 0.0, True
        return v / per * w, True
    return 0.0, False


def score_all(catalog: dict, restriction: str | None = None) -> list[dict]:
    """Every combo with its score, tier and reasoning, best first. One list for
    all content: `restriction` is accepted for old callers and ignored."""
    units = {u["id"]: u for u in catalog["units"]}
    rows = []
    for c in catalog["combos"]:
        E, cond = effect_value(c)
        members = []
        for m in c["members"]:
            u = units.get(m["unit_id"])
            if u is None:
                members.append({"unit_id": m["unit_id"], "form_idx": m["form_idx"], "q": UNKNOWN_QUALITY,
                                "why": "not in the catalog", "owned": False, "name": f"#{m['unit_id']}"})
                continue
            q, why = member_quality(u)
            members.append({"unit_id": u["id"], "form_idx": m["form_idx"], "q": round(q, 2), "why": why,
                            "owned": owned(u), "name": u["name"], "rarity": u["rarity"],
                            "limited": bool(u.get("limited"))})
        D = sum(1 - m["q"] for m in members)
        rows.append({"id": c["id"], "name": c["name"], "effect": c["effect"], "level": c["level"],
                     "value": c["value"], "size": c["size"], "E": round(E, 2), "conditional": cond,
                     "dead_slots": round(D, 2), "members": members,
                     "available": all(m["owned"] for m in members), "battle": c["battle"]})

    # Sharing: a member that also sits in another combo worth having.
    worth = {r["id"] for r in rows if r["E"] >= SHARE_MIN_E}
    by_member: dict[int, set[int]] = defaultdict(set)
    for r in rows:
        if r["id"] in worth:
            for m in r["members"]:
                by_member[m["unit_id"]].add(r["id"])
    for r in rows:
        shared = set()
        for m in r["members"]:
            shared |= by_member[m["unit_id"]] - {r["id"]}
        r["shares_with"] = sorted(shared)
        base = r["E"] / (r["dead_slots"] + SIZE_COST * r["size"]) if r["E"] else 0.0
        r["score"] = round(base * (1 + SHARE_BONUS * len(shared)), 2)
        r["tier"] = next((t for t, cut in TIER_CUTS if r["score"] >= cut), "F")

    over = load_overrides()
    for r in rows:
        if str(r["id"]) in over:
            r["computed_tier"], r["tier"], r["override"] = r["tier"], over[str(r["id"])], True
        r["meta"] = r["tier"] in META_TIERS
    rows.sort(key=lambda r: (TIERS.index(r["tier"]), -r["score"]))
    return rows


def load_overrides() -> dict:
    """combo id (as a string) -> tier. Files from before the list was unified
    kept one bucket per restriction; the no-restriction one wins, then 4-crown."""
    try:
        data = json.loads(OVERRIDES.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if any(isinstance(v, dict) for v in data.values()):
        merged = {}
        for key in ("4crown", "none", "all"):
            merged.update(data.get(key) or {})
        return merged
    return data


def save_override(combo_id: int, tier: str | None) -> dict:
    data = load_overrides()
    if tier:
        if tier not in TIERS:
            raise ValueError(f"unknown tier {tier}")
        data[str(combo_id)] = tier
    else:
        data.pop(str(combo_id), None)
    OVERRIDES.parent.mkdir(parents=True, exist_ok=True)
    OVERRIDES.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return data


if __name__ == "__main__":
    import sys
    args = [a for a in sys.argv[1:] if a not in ("4crown", "none")]   # old restriction argument
    cat = engine.load_catalog()
    cds = fielded_recharges()
    print(f"Research measured on {len(cds)} fielded units: "
          + ", ".join(f"{lv} +{research_gain(v, list(cds)):.0%}" for lv, v in (("Sm", 10), ("M", 20), ("L", 30), ("XL", 50)))
          + " spawn rate\n")
    for r in score_all(cat)[:int(args[0]) if args else 40]:
        mem = ", ".join(f"{m['name']}({m['q']})" for m in r["members"])
        flag = ("M " if r["meta"] else "  ") + ("" if r["available"] else "[not owned] ")
        print(f"{r['tier']:<4}{r['score']:>6} {flag}{r['name']:<24} {r['effect']} {r['level']} "
              f"E{r['E']} D{r['dead_slots']} | {mem}" + (f" | shares {len(r['shares_with'])}" if r["shares_with"] else ""))
