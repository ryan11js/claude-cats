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
LINK_RE = re.compile(r"\[\[Special Abilities#([^|\]]+)(?:\|([^\]]+))?\]\]")
COST_RE = re.compile(r"\((?:Total\s+)?Cost:\s*([\d,]+)\s*NP\)", re.IGNORECASE)

# Anchors that group many distinct talents under one wiki heading. For these the
# per-bullet label is the specific name; everywhere else the anchor is canonical
# and the labels are just editor variation ("Immune to Warp" vs "Warp Blocker").
GENERIC_ANCHORS = {"stat enhancements", "resist", "special abilities"}


def choose_name(anchor: str, label_counter: Counter) -> str:
    if anchor.strip().lower() in GENERIC_ANCHORS:
        return label_counter.most_common(1)[0][0]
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
        name = choose_name(anchor, c)
        table[str(tid)] = {
            "name": name,
            "anchor": anchor,
            "name_zh": zh_by_type.get(tid),
            "source": "wiki-aligned",
            "votes": c.get(name, c.most_common(1)[0][1]),
            "total": total,
            "agreement": round(c.get(name, c.most_common(1)[0][1]) / total, 4),
            "alternatives": {k: v for k, v in c.items() if k != name} or None,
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

    log(f"[talents] resolved {len(table)} talent type IDs")
    for tid, info in sorted(table.items(), key=lambda kv: int(kv[0])):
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
        known = (table.get(str(tid)) or {}).get("name")
        if not known:
            return False
        k = known.lower()
        return k in (bullet["label"].lower(), bullet["anchor"].lower())

    matched_units = 0
    for uid, bullets in per_unit_bullets.items():
        tals = units[uid].get("talents") or []
        i = 0
        hits = 0
        for b in bullets:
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
