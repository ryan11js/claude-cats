"""What a cat combo is worth: the model behind the combo tier list and the planner.

A combo costs page-1 slots, and page 1 has five. So the question is never just
"how big is the effect" but "how big is the effect per slot I would not have
spent anyway". Each combo, under a restriction, gets:

* **effect value** `E`, from EFFECT_WEIGHT: Research Power and Unit Attack are
  worth most, because meatshield spam and damage decide stages; accounting and
  cannon effects little; trait-ability boosts ("Slow" Effect etc.) only count when
  the lineup has units with that ability, so here they are marked conditional.
* **member quality** `q` in 0..1 for each member: how good that unit is to field
  on its own. Your 4-crown tier lists decide it under the 4-crown restriction,
  XSkull's ratings otherwise. A member the restriction will not deploy (Vigler on
  4-crown) is worth 0: a dead slot that only powers the combo.
* **dead slots** `D` = sum of (1 - q). Cheating Heart with no restriction is
  Riceball (A) plus Vigler (S+), so it costs well under one slot. On 4-crown
  Vigler cannot deploy and the same combo costs more than one full slot.
* **sharing**: members that also power other worthwhile combos, so one slot
  pays twice (Jiangshi: Tiny Ancient Hunt; Cameraman: Little Warriors).

score = E / (D + SIZE_COST * size) * (1 + SHARE_BONUS * shared_combos)

`SIZE_COST` charges a little for every page-1 slot used, even by a great unit,
because page 1 is also where your meatshields want to be.

The weights are judgment calls, not game data, and are listed in one place so
they can be argued with. Your own tiers in lineups/_combo_tiers.json override
the computed ones.
"""

from __future__ import annotations

import json
import re
from collections import defaultdict

import engine

OVERRIDES = engine.LINEUPS / "_combo_tiers.json"

# Value of one combo, per unit of its effect. "per" is the effect size that earns
# `w` points: Research Power 10% is worth 1.0, so Cheating Heart (20%) is 2.0.
EFFECT_WEIGHT = {
    "Research Power": (10, 1.0),
    "Unit Attack": (10, 1.0),
    "Unit Defense": (10, 0.8),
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
SIZE_COST = 0.15
SHARE_BONUS = 0.1
UNKNOWN_QUALITY = 0.3   # a member neither you nor XSkull has rated

# The combos lineups/README.md calls meta, by combo id.
META = {168, 201, 23, 57, 176, 184, 210, 202, 215, 188, 31, 216, 238, 256}

TIERS = ["SSS", "SS", "S", "A", "B", "C", "D", "E", "F"]
# Lower bound of each tier's score.
# Calibrated on the v16.0 scores: Cheating Heart with no restriction (3.2) is SSS,
# Biohazard on 4-crown (1.7) is S, a lone Uber's Research Sm on 4-crown (0.9) is B.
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
    says so."""
    if u["rarity"] in ("Uber Rare", "Legend Rare"):
        return u.get("owned") == "yes"
    return not u.get("limited", False) or u.get("owned") == "yes"


def member_quality(u: dict, restriction: str) -> tuple[float, str]:
    """(q, why) for one combo member under a restriction."""
    allowed = engine.RESTRICTIONS[restriction]["rarities"]
    if u["rarity"] not in allowed:
        return 0.0, f"cannot deploy under {restriction}: combo-only slot"
    mine = {k: v for k, v in (u.get("my_tiers") or {}).items() if k.startswith("4_crown")}
    if restriction == "4crown" and mine:
        best = min(mine.values(), key=lambda t: TIER_RANK.get(t, 99))
        return _rank_to_q(TIER_RANK.get(best, 13)), f"{best} on your 4-crown lists"
    xs = u.get("xskull")
    if xs:
        return _rank_to_q(xs["rank"]), f"XSkull {xs['tier']}"
    if mine:
        best = min(mine.values(), key=lambda t: TIER_RANK.get(t, 99))
        return _rank_to_q(TIER_RANK.get(best, 13)), f"{best} on your 4-crown lists"
    return UNKNOWN_QUALITY, "unrated"


def effect_value(c: dict, abilities: set[str] | None = None) -> tuple[float, bool]:
    """(E, conditional). With `abilities` (the lineup's), a conditional effect
    counts only if some unit has the ability it boosts."""
    if c.get("scope"):
        return 0.0, False
    eff = c["effect"]
    v = engine._parse_value(c["value"])
    if eff in EFFECT_WEIGHT:
        per, w = EFFECT_WEIGHT[eff]
        return v / per * w, False
    if eff in CONDITIONAL:
        need, per, w = CONDITIONAL[eff]
        if abilities is not None and need not in abilities:
            return 0.0, True
        return v / per * w, True
    return 0.0, False


def score_all(catalog: dict, restriction: str = "4crown") -> list[dict]:
    """Every combo with its score, tier and reasoning, best first."""
    units = {u["id"]: u for u in catalog["units"]}
    rows = []
    for c in catalog["combos"]:
        E, cond = effect_value(c)
        members = []
        for m in c["members"]:
            u = units.get(m["unit_id"])
            if u is None:
                members.append({"unit_id": m["unit_id"], "form_idx": m["form_idx"], "q": 0.0,
                                "why": "not in the catalog", "owned": False, "name": f"#{m['unit_id']}"})
                continue
            q, why = member_quality(u, restriction)
            members.append({"unit_id": u["id"], "form_idx": m["form_idx"], "q": round(q, 2), "why": why,
                            "owned": owned(u), "name": u["name"], "rarity": u["rarity"]})
        D = sum(1 - m["q"] for m in members)
        rows.append({"id": c["id"], "name": c["name"], "effect": c["effect"], "level": c["level"],
                     "value": c["value"], "size": c["size"], "E": round(E, 2), "conditional": cond,
                     "dead_slots": round(D, 2), "members": members, "meta": c["id"] in META,
                     "available": all(m["owned"] for m in members), "battle": c["battle"]})

    # Sharing: a member that also sits in another combo worth having.
    worth = {r["id"] for r in rows if r["E"] >= 1.0}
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

    over = load_overrides().get(restriction, {})
    for r in rows:
        if str(r["id"]) in over:
            r["computed_tier"], r["tier"], r["override"] = r["tier"], over[str(r["id"])], True
    rows.sort(key=lambda r: (TIERS.index(r["tier"]), -r["score"]))
    return rows


def load_overrides() -> dict:
    try:
        return json.loads(OVERRIDES.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def save_override(restriction: str, combo_id: int, tier: str | None) -> dict:
    data = load_overrides()
    bucket = data.setdefault(restriction, {})
    if tier:
        if tier not in TIERS:
            raise ValueError(f"unknown tier {tier}")
        bucket[str(combo_id)] = tier
    else:
        bucket.pop(str(combo_id), None)
    OVERRIDES.parent.mkdir(parents=True, exist_ok=True)
    OVERRIDES.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return data


if __name__ == "__main__":
    import sys
    restriction = sys.argv[1] if len(sys.argv) > 1 else "4crown"
    cat = engine.load_catalog()
    for r in score_all(cat, restriction)[:int(sys.argv[2]) if len(sys.argv) > 2 else 40]:
        mem = ", ".join(f"{m['name']}({m['q']})" for m in r["members"])
        flag = ("M " if r["meta"] else "  ") + ("" if r["available"] else "[not owned] ")
        print(f"{r['tier']:<4}{r['score']:>6} {flag}{r['name']:<22} {r['effect']} {r['level']} "
              f"E{r['E']} D{r['dead_slots']} | {mem}" + (f" | shares {len(r['shares_with'])}" if r["shares_with"] else ""))
