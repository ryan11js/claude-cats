"""Derive English names for battlecatsinfo's talent type IDs.

battlecatsinfo names talents only in Traditional Chinese. The Miraheze wiki lists
each unit's talents in the same order, in English, with their NP costs:

    *'''[[Special Abilities#Strengthen|Strengthen]]''': ... (Total Cost: 165 NP)
    *'''[[Special Abilities#Immune to Surge|Immune to Surge]]''' (Cost: 75 NP)

We align the two lists positionally and only accept a pairing when the NP costs
agree, which makes the mapping self-verifying rather than assumed. Each talent
type then takes the majority English name across every unit that has it.

Output: parsed/talents.json
"""

from __future__ import annotations

import json
import re
from collections import Counter, defaultdict

from common import PARSED, RAW, log, safe_filename, write_json
from wikitext import split_sections, to_plain

BULLET_RE = re.compile(r"^\*+\s*(.+)$", re.MULTILINE)
# Older revisions link "[[Special Abilities#Strengthen|...]]"; by late 2026 most
# abilities have their own page and bullets link "[[Strengthen|Attack Up]]".
# The anchor is the section or page name either way.
LINK_RE = re.compile(r"\[\[(?:Special Abilities#)?([^|\]#]+)(?:\|([^\]]+))?\]\]")
COST_RE = re.compile(r"\((?:Total\s+)?Cost:\s*([\d,]+)\s*NP\)", re.IGNORECASE)

# Anchors that group many distinct talents under one wiki heading. For these the
# per-bullet label is the specific name; everywhere else the anchor is canonical
# and the labels are just editor variation ("Immune to Warp" vs "Warp Blocker").
GENERIC_ANCHORS = {"stat enhancements", "resist", "special abilities"}


# Names fixed before Miraheze's 2026 restructure, which renamed some bullets
# ("Defense Buff" -> "HP Buff") and moved abilities onto their own pages
# ("Explosion Attack" -> "Explosion"). tools/lineup keys on these exact strings,
# so the established name wins over whatever the wiki currently says.
NAME_PINS = {"HP Buff": "Defense Buff", "Explosion": "Explosion Attack"}
# Target talents now link the trait's category page rather than an anchor.
CATEGORY_TARGET_RE = re.compile(r"^:?Category:(\w+) Enemies$", re.IGNORECASE)


def choose_name(anchor: str, label_counter: Counter) -> str:
    """The wiki's own name for a talent type, before NAME_PINS is applied."""
    if anchor.strip().lower() in GENERIC_ANCHORS:
        return label_counter.most_common(1)[0][0]
    m = CATEGORY_TARGET_RE.match(anchor.strip())
    if m:
        return f"Target {m.group(1).title()}"
    return anchor


def build_zh_lexicon() -> dict[str, str]:
    """Chinese -> English for trait and status words, from already-derived mappings."""
    scheme = json.loads(
        (RAW / "bcinfo" / "data" / "units_scheme.json").read_text(encoding="utf-8")
    )
    mapping = json.loads((PARSED / "mappings.json").read_text(encoding="utf-8"))["mapping"]
    lex: dict[str, str] = {}

    trait_names = scheme.get("traits", {}).get("names", [])
    for feat, info in mapping.items():
        if not feat.startswith("trait:"):
            continue
        bit = int(feat.split(":")[1])
        if bit < len(trait_names):
            lex[trait_names[bit]] = info["name"].split(":", 1)[1]

    immunes = scheme.get("immunes", [])
    for feat, info in mapping.items():
        if not feat.startswith("immune:"):
            continue
        bit = int(feat.split(":")[1])
        if bit < len(immunes):
            # "Immune to Freeze" -> "Freeze"
            lex[immunes[bit]] = info["name"].split(":", 1)[1].replace("Immune to ", "")
    return lex


def translate_zh(zh: str, lex: dict[str, str]) -> str | None:
    """Fallback for talent names no wiki alignment covered, using known patterns."""
    if not zh:
        return None

    def look(word: str) -> str | None:
        # The immunity lexicon keys carry a trailing 傷害 ("damage") that the
        # attack-side talent names drop, so try both spellings.
        return lex.get(word) or lex.get(word + "傷害")

    if zh in lex:
        return f"Target {lex[zh]}"
    if zh.startswith("屬性 "):
        inner = zh[3:].strip()
        return f"Target {lex[inner]}" if inner in lex else None
    for suffix, fmt in (
        ("無效", "Immune to {}"),
        ("耐性", "Resist {}"),
        ("反擊", "Counter-{}"),
        ("攻撃", "{} Attack"),
        ("攻擊", "{} Attack"),
    ):
        if zh.endswith(suffix):
            en = look(zh[: -len(suffix)])
            if en:
                return fmt.format(en.rstrip("s") if suffix in ("反擊", "攻撃", "攻擊") else en)
    return None


def wiki_talent_bullets(wikitext: str) -> list[dict]:
    """Ordered [{anchor, label, effect, np}] from the ==Talents== section.

    A bullet looks like:
      *'''[[Special Abilities#Strengthen|Strengthen]]''': Adds 5% attack power at
      33% health, improves by 5% per level up to 50% (Total Cost: 165 NP)

    The effect text is worth keeping verbatim. battlecatsinfo stores the same
    numbers as an eight-slot integer array whose meaning changes per talent type,
    so the wiki's sentence is the readable version of it.
    """
    out: list[dict] = []
    for sec in split_sections(wikitext):
        title = sec["title"].strip().lower()
        if title not in {"talents", "ultra talents", "super talents"}:
            continue
        for m in BULLET_RE.finditer(sec["body"]):
            line = m.group(1)
            lm = LINK_RE.search(line)
            cm = COST_RE.search(line)
            if not lm or not cm:
                continue
            anchor = lm.group(1).strip()
            label = (lm.group(2) or anchor).strip()
            # Everything between the link and the cost parenthetical is the effect.
            effect = line[lm.end() : cm.start()]
            effect = re.sub(r"^\s*'''\s*:?\s*|^\s*:\s*", "", effect)
            effect = to_plain(effect).strip(" :;,")
            out.append(
                {
                    "anchor": anchor,
                    "label": re.sub(r"'''|''", "", label).strip(),
                    "effect": effect or None,
                    "np": int(cm.group(1).replace(",", "")),
                    "section": title,
                }
            )
    return out


def main() -> None:
    units = json.loads((PARSED / "units.json").read_text(encoding="utf-8"))
    wiki = json.loads((PARSED / "wiki_units.json").read_text(encoding="utf-8"))

    label_votes: dict[int, Counter] = defaultdict(Counter)
    anchor_votes: dict[int, Counter] = defaultdict(Counter)
    # Per (unit, slot) effect text, filled in by a second, more permissive pass.
    effects: dict[str, dict] = {}
    per_unit_bullets: dict[str, list[dict]] = {}
    aligned = skipped = 0

    for uid, u in units.items():
        tals = u.get("talents") or []
        if not tals:
            continue
        w = wiki.get(uid)
        if not w:
            continue
        fp = RAW / "miraheze" / f"{safe_filename(w['wiki_title'])}.json"
        if not fp.exists():
            continue
        wt = json.loads(fp.read_text(encoding="utf-8")).get("wikitext", "")
        bullets = wiki_talent_bullets(wt)
        per_unit_bullets[uid] = bullets
        if len(bullets) != len(tals):
            skipped += 1
            continue
        # Only trust the pairing when every NP cost lines up.
        if any(t.get("np_cost_total") != b["np"] for t, b in zip(tals, bullets)):
            skipped += 1
            continue
        for t, b in zip(tals, bullets):
            label_votes[t["type_id"]][b["label"]] += 1
            anchor_votes[t["type_id"]][b["anchor"]] += 1
        aligned += 1

    log(f"[talents] aligned {aligned} units ({skipped} skipped: length or NP mismatch)")

    zh_by_type: dict[int, str] = {}
    for u in units.values():
        for t in u.get("talents") or []:
            if t.get("name_zh"):
                zh_by_type[t["type_id"]] = t["name_zh"]

    table: dict[str, dict] = {}
    for tid, c in sorted(label_votes.items()):
        total = sum(c.values())
        anchor = anchor_votes[tid].most_common(1)[0][0]
        wiki_name = choose_name(anchor, c)
        name = NAME_PINS.get(wiki_name, wiki_name)
        # Votes count bullets that used either the pinned or the wiki's name.
        votes = c.get(wiki_name, 0) + (c.get(name, 0) if name != wiki_name else 0)
        votes = votes or c.most_common(1)[0][1]
        table[str(tid)] = {
            "name": name,
            "anchor": anchor,
            "name_zh": zh_by_type.get(tid),
            "source": "wiki-aligned",
            "votes": votes,
            "total": total,
            "agreement": round(votes / total, 4),
            "alternatives": {k: v for k, v in c.items() if k not in {name, wiki_name}} or None,
        }

    # Talents no aligned unit covered: translate from Chinese with known patterns.
    lex = build_zh_lexicon()
    for tid, zh in sorted(zh_by_type.items()):
        if str(tid) in table:
            continue
        en = translate_zh(zh, lex)
        if en:
            table[str(tid)] = {
                "name": en,
                "anchor": None,
                "name_zh": zh,
                "source": "translated",
                "votes": 0,
                "total": 0,
                "agreement": 1.0,
                "alternatives": None,
            }

    # Fallback for types no unit aligned on, typically brand-new Ultra Talents
    # whose units the wiki has not caught up on (bullet count or NP off by one
    # talent, so the strict pass skips the whole unit). Within the same section
    # (talents vs ultra talents) of one unit, look for the single bullet with the
    # same NP cost once bullets naming an already-resolved talent on that unit
    # are set aside. Only a unique candidate votes, and every vote must agree.
    np_votes: dict[int, Counter] = defaultdict(Counter)
    np_anchor: dict[int, Counter] = defaultdict(Counter)
    for uid, bullets in per_unit_bullets.items():
        tals = units[uid].get("talents") or []
        taken = set()
        for t in tals:
            info = table.get(str(t["type_id"]))
            if info:
                taken.add(info["name"].lower())
                taken |= {w.lower() for w, p in NAME_PINS.items() if p == info["name"]}
        for t in tals:
            if str(t["type_id"]) in table:
                continue
            section = "ultra talents" if t.get("kind") == "ultra_talent" else "talents"
            cands = [
                b for b in bullets
                if b["section"] == section and b["np"] == t.get("np_cost_total")
                and b["label"].lower() not in taken and b["anchor"].lower() not in taken
            ]
            if len(cands) == 1:
                np_votes[t["type_id"]][cands[0]["label"]] += 1
                np_anchor[t["type_id"]][cands[0]["anchor"]] += 1
    for tid, c in sorted(np_votes.items()):
        if len(c) != 1:
            continue
        label, votes = c.most_common(1)[0]
        table[str(tid)] = {
            "name": NAME_PINS.get(label, label),
            "anchor": np_anchor[tid].most_common(1)[0][0],
            "name_zh": zh_by_type.get(tid),
            "source": "np-matched",
            "votes": votes,
            "total": votes,
            "agreement": 1.0,
            "alternatives": None,
        }

    log(f"[talents] resolved {len(table)} talent type IDs")
    for tid, info in sorted(table.items(), key=lambda kv: int(kv[0])):
        if info["source"] == "np-matched":
            log(f"  ~~ type {tid:>3} -> {info['name']:<22} (NP-matched on {info['votes']} unit(s), "
                f"from {info['name_zh']})")
            continue
        if info["source"] == "translated":
            log(f"  ~~ type {tid:>3} -> {info['name']:<22} (translated from {info['name_zh']})")
            continue
        alt = f"  alts={list(info['alternatives'])}" if info["alternatives"] else ""
        log(
            f"  OK type {tid:>3} -> {info['name']:<22} "
            f"[{str(info['anchor']):<22}] {info['votes']}/{info['total']}{alt}"
        )

    all_types = set(zh_by_type)
    missing = sorted(all_types - {int(k) for k in table})
    # Second pass, effect text only.
    #
    # The strict pass above demands the two lists be the same length, which is what
    # makes the type-to-name mapping trustworthy. But the wiki omits some talents
    # from its bullet list, notably trait-target Ultra Talents (Akira has "Target
    # Aku" in the game data and no bullet for it), so whole units get dropped and
    # lose their effect text with them.
    #
    # Here the bullets are matched as a subsequence instead: walk both lists
    # forward, skipping battlecatsinfo talents the wiki never wrote up. A pairing
    # is only accepted when the NP cost matches *and* the name we already derived
    # agrees with what the bullet was called, so a skip cannot silently shift
    # every later effect onto the wrong talent.
    def names_agree(tid: int, bullet: dict) -> bool:
        entry = table.get(str(tid)) or {}
        known = entry.get("name")
        if not known:
            return False
        accept = {known.lower()}
        accept |= {w.lower() for w, pinned in NAME_PINS.items() if pinned == known}
        anchor = (entry.get("anchor") or "").lower()
        # A generic anchor such as "Stat Enhancements" covers several talents,
        # so it cannot confirm which one a bullet is.
        if anchor and anchor not in GENERIC_ANCHORS:
            accept.add(anchor)
        return bool(accept & {bullet["label"].lower(), bullet["anchor"].lower()})

    matched_units = 0
    for uid, bullets in per_unit_bullets.items():
        tals = units[uid].get("talents") or []
        i = 0
        hits = 0
        for b in bullets:
            start = i
            while i < len(tals):
                t = tals[i]
                i += 1
                if t.get("np_cost_total") == b["np"] and names_agree(t["type_id"], b):
                    if b["effect"]:
                        effects[f"{uid}:{t['slot']}"] = {
                            "effect": b["effect"],
                            "wiki_label": b["label"],
                        }
                    hits += 1
                    break
            else:
                # Nothing matched this bullet (the wiki's NP or name disagrees
                # with the game data). Rewind so it does not use up the talents
                # that later bullets still need to pair with.
                i = start
        if hits:
            matched_units += 1

    log(f"[talents] {len(effects)} effect descriptions across {matched_units} units")
    write_json(
        PARSED / "talents.json",
        {
            "talents": table,
            "effects": effects,
            "aligned_units": aligned,
            "skipped_units": skipped,
            "unresolved_type_ids": {str(t): zh_by_type[t] for t in missing},
        },
    )
    log(f"\n[talents] wrote {PARSED / 'talents.json'}")
    if missing:
        log(f"[talents] {len(missing)} type IDs still unresolved: "
            f"{[(t, zh_by_type[t]) for t in missing]}")


if __name__ == "__main__":
    main()
