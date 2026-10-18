"""Parse Miraheze unit pages into structured JSON.

Unit pages follow a consistent shape:
  {{Cat Info|ID = 25|rarity = EX|categories = Mythic|...}}   <- the in-game unit ID
  {{Cat Stats 1.2|Normal Base HP = ...|True Abilities = ...}} <- per-form stat block
  {{Upgrade Cost|UR}}
  ==Strategy/Usage==  with ===True Form=== / ===Ultra Form=== / ===Talents=== subsections

The ID field is the join key to battlecatsinfo (whose cat.tsv row index is the
same in-game unit ID) and, through XSkull's embedded wiki links, to his ratings.

Output: parsed/wiki_units.json, parsed/wiki_pages_index.json
"""

from __future__ import annotations

import json
import re

from common import PARSED, RAW, log, write_json
from wikitext import find_templates, parse_number, split_sections, strip_markup, to_plain

FORMS = ["normal", "evolved", "true", "ultra"]

# Fields inside {{Cat Stats}}, as "<Form> <Field>". Values are raw game units:
# frames for timings, and cost in the in-game currency.
STAT_FIELDS = {
    "base hp": "hp",
    "base ap": "ap",
    "range": "range",
    "foreswing": "foreswing",
    "attack cooldown": "attack_cooldown",
    "attack length": "attack_length",
    "speed": "speed",
    "kb": "kb",
    "cost": "cost",
    "recharge": "recharge",
    "attack type": "attack_type",
    "targets": "targets",
    "abilities": "abilities",
    "name": "form_name",
}

PROSE_SECTIONS = {
    "strategy/usage": "strategy",
    "strategy": "strategy",
    "true form": "true_form",
    "ultra form": "ultra_form",
    "talents": "talents",
    "orb": "orb",
    "cat combos": "cat_combos",
    "catfruit evolution": "catfruit_evolution",
    "description": "description",
    "evolution": "evolution",
    "cost": "cost_notes",
    "trivia": "trivia",
}


def parse_ability_field(raw: str) -> list[str]:
    """{{AbilityIcon|Multi-Hit}} [[Special Abilities#Multi-Hit|Multi-Hit]] (85,000 at 5f) -> names."""
    if not raw or raw.strip() in {"-", ""}:
        return []
    names = re.findall(r"\{\{\s*AbilityIcon\s*\|\s*([^}|]+)", raw, re.IGNORECASE)
    if not names:
        names = re.findall(r"\[\[Special Abilities#([^|\]]+)", raw, re.IGNORECASE)
    seen, out = set(), []
    for n in names:
        n = n.strip()
        if n and n.lower() not in seen:
            seen.add(n.lower())
            out.append(n)
    return out


def parse_targets_field(raw: str) -> list[str]:
    if not raw or raw.strip() in {"-", ""}:
        return []
    cleaned = strip_markup(raw)
    parts = re.split(r"[,/]| and ", cleaned)
    return [p.strip() for p in parts if p.strip() and p.strip() != "-"]


# "The Battle Cats Unite!" (Nintendo Switch) is a separate game with its own unit
# ID space, so its pages collide with mobile IDs. Keep them, but in their own
# namespace - they are not part of the mobile meta this database is built for.
SWITCH_RE = re.compile(r"\(Switch [^)]*\)|\(Unite![^)]*\)", re.IGNORECASE)


def game_of(title: str) -> str:
    return "switch" if SWITCH_RE.search(title) else "mobile"


def parse_unit_page(rec: dict) -> dict | None:
    wt = rec.get("wikitext") or ""
    info = find_templates(wt, "Cat Info")
    if not info:
        return None
    ci = info[0]
    unit_id = parse_number(ci.get("id"))
    if unit_id is None:
        return None

    out: dict = {
        "unit_id": unit_id,
        "game": game_of(rec["title"]),
        "wiki_title": rec["title"],
        "url": rec.get("url"),
        "revid": rec.get("revid"),
        "timestamp": rec.get("timestamp"),
        "rarity": strip_markup(ci.get("rarity")),
        "categories": [c.strip() for c in strip_markup(ci.get("categories")).split(",") if c.strip()],
        # Page-level [[Category:...]] tags ("Li'l Cats", "Collaboration Event Cats"),
        # which say how a unit is obtained. Cat Info's own field only ever says Mythic.
        "page_categories": sorted(
            {c.strip() for c in re.findall(r"\[\[\s*Category\s*:\s*([^\]|]+)", wt)}
        ),
        "form_names_info": [
            strip_markup(ci.get(f"name{i}")) for i in (1, 2, 3, 4) if ci.get(f"name{i}")
        ],
        "forms": {},
        "prose": {},
        "upgrade_cost_class": None,
        "cat_combos": [],
    }

    up = find_templates(wt, "Upgrade Cost")
    if up:
        out["upgrade_cost_class"] = (up[0].positional[0] if up[0].positional else "").strip() or None

    stats = find_templates(wt, "Cat Stats")
    if stats:
        st = stats[0]
        out["stats_template"] = st.name
        out["level_max_raw"] = strip_markup(st.get("lv.max"))
        out["scaling_raw"] = st.get("scaling")
        out["has_orb"] = st.get("orb", "").strip().lower() in {"true", "yes", "1"}
        for form in FORMS:
            fd: dict = {}
            for wiki_key, our_key in STAT_FIELDS.items():
                raw = st.get(f"{form} {wiki_key}")
                if raw == "":
                    continue
                if our_key in {"attack_type", "form_name"}:
                    fd[our_key] = strip_markup(raw)
                elif our_key == "targets":
                    fd["targets"] = parse_targets_field(raw)
                elif our_key == "abilities":
                    fd["abilities"] = parse_ability_field(raw)
                    fd["abilities_raw"] = strip_markup(raw)
                elif our_key == "ap":
                    # Multi-hit units carry "5000,200,300" - keep every hit.
                    hits = [parse_number(x) for x in str(raw).split(",")]
                    hits = [h for h in hits if h is not None]
                    fd["ap_hits"] = hits
                    fd["ap"] = sum(hits) if hits else None
                elif our_key == "foreswing":
                    hits = [parse_number(x) for x in str(raw).split(",")]
                    hits = [h for h in hits if h is not None]
                    fd["foreswing_hits"] = hits
                    fd["foreswing"] = hits[0] if hits else None
                else:
                    fd[our_key] = parse_number(raw)
            # A form counts as present only if it has real numbers behind it.
            if fd.get("hp") is not None or fd.get("form_name"):
                out["forms"][form] = fd

        # Wiki-computed display values, useful as a cross-check on our own math.
        vals: dict = {}
        for key, raw in st.params.items():
            if key.startswith("val-"):
                vals[key[4:]] = strip_markup(raw)
        if vals:
            out["wiki_computed"] = vals

    for sec in split_sections(wt):
        key = PROSE_SECTIONS.get(sec["title"].strip().lower())
        if key and sec["body"].strip():
            body = to_plain(sec["body"], keep_links=True)
            if body:
                out["prose"][key] = (out["prose"].get(key, "") + "\n\n" + body).strip()

    for combo in find_templates(wt, "CatCombo"):
        for v in list(combo.params.values()) + combo.positional:
            v = strip_markup(v)
            if v and len(v) < 80:
                out["cat_combos"].append(v)

    return out


def main() -> None:
    src = RAW / "miraheze"
    files = sorted(src.glob("*.json"))
    log(f"[parse_wiki] scanning {len(files)} Miraheze pages...")

    units: dict[str, dict] = {}
    switch_units: dict[str, dict] = {}
    index: list[dict] = []
    dupes: list[tuple] = []
    parsed_n = 0

    for i, fp in enumerate(files, 1):
        try:
            rec = json.loads(fp.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError) as e:
            log(f"  skip {fp.name}: {e}")
            continue
        index.append(
            {
                "title": rec.get("title"),
                "url": rec.get("url"),
                "revid": rec.get("revid"),
                "bytes": len(rec.get("wikitext") or ""),
                "file": fp.name,
            }
        )
        u = parse_unit_page(rec)
        if not u:
            continue
        parsed_n += 1
        key = str(u["unit_id"])
        bucket = switch_units if u["game"] == "switch" else units
        if key in bucket:
            dupes.append((u["unit_id"], bucket[key]["wiki_title"], u["wiki_title"]))
            # Prefer the page with more parsed forms; ties go to the incumbent.
            if len(u["forms"]) <= len(bucket[key]["forms"]):
                continue
        bucket[key] = u
        if i % 2000 == 0:
            log(f"  ...{i}/{len(files)}")

    write_json(PARSED / "wiki_units.json", units)
    write_json(PARSED / "wiki_units_switch.json", switch_units)
    write_json(PARSED / "wiki_pages_index.json", index)

    with_stats = sum(1 for u in units.values() if u["forms"])
    with_strategy = sum(1 for u in units.values() if u["prose"].get("strategy"))
    log(f"[parse_wiki] {parsed_n} pages had a Cat Info template")
    log(f"[parse_wiki] {len(units)} mobile unit IDs; {with_stats} with stat blocks")
    log(f"[parse_wiki] {len(switch_units)} Switch (Battle Cats Unite!) units held separately")
    log(f"[parse_wiki] {with_strategy} with Strategy/Usage prose")
    if dupes:
        log(f"[parse_wiki] WARNING: {len(dupes)} colliding IDs within one game:")
        for d in dupes[:8]:
            log(f"    id={d[0]}: {d[1]!r} vs {d[2]!r}")
    log(f"[parse_wiki] wrote {PARSED / 'wiki_units.json'}")


if __name__ == "__main__":
    main()
