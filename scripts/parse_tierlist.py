"""Parse XSkull's tier list site into ratings, unit overviews and methodology.

Google Sites puts all content paragraphs in <p class="zfr3Q">, and the site
navigation is not in those tags - so no boilerplate stripping is needed. Pages
are walked in document order tracking the current <h1> section and <h3> unit.

Three things come out of this:

1. Ratings, keyed by (unit, variant). XSkull rates a unit once per form/talent
   state - Windy (UF) sits at S while plain Windy sits at B - so the tier delta
   between variants measures what an investment actually buys.
2. An alias table. Each unit card carries its own Miraheze link, so his short
   names ("Balrog") resolve to canonical pages (Lesser Demon Cat) for free. Tier
   lines that name a unit without linking it are resolved through that table.
3. The changelog, which is a dated feed of (unit, old tier, new tier, reasoning).

Output: parsed/ratings.json, parsed/tierlist_docs.json
"""

from __future__ import annotations

import json
import re
from collections import defaultdict
from urllib.parse import unquote

from bs4 import BeautifulSoup

from common import PARSED, RAW, log, read_json, write_json

SRC = RAW / "tierlist"

# 23-step scale, best first. Rank 1 = SSS.
TIERS = [
    "SSS", "SS", "S+", "S", "S-", "A+", "A", "A-", "B+", "B", "B-",
    "C+", "C", "C-", "D+", "D", "D-", "E+", "E", "E-", "F+", "F", "F-",
]
TIER_RANK = {t: i + 1 for i, t in enumerate(TIERS)}

_TIER_ALT = "|".join(re.escape(t) for t in sorted(TIERS, key=len, reverse=True))
# Tier markers can repeat inside one paragraph on the cumulative list, e.g.
# "... Dioramos (UF) S+ - Cat Clan Heroes ...", so we scan for every marker
# rather than matching the paragraph as a single line. Since the v16.0 refresh
# the cumulative list writes markers in brackets ("[SS]: Luna, ... [S+]: Cat
# Clan Heroes") while banner pages keep "SS - Luna"; both forms are accepted.
TIER_MARKER_RE = re.compile(r"(?:(?<=^)|(?<=\s))\[?(" + _TIER_ALT + r")\]?\s*[-–:]\s*")

# Only these pages carry actual rankings. The methodology pages describe what each
# tier *means* ("SSS: Exclusive to units considered..."), which looks identical to
# a tier line and must not be parsed as one.
RATING_PAGE_RE = re.compile(r"^/(tier-lists/|current-tier-list$|the-top-10$)")


def tier_segments(text: str) -> list[tuple[str, str]]:
    """[(tier, units_blob)] for a paragraph that begins with a tier marker."""
    marks = list(TIER_MARKER_RE.finditer(text))
    if not marks or marks[0].start() != 0:
        return []
    out = []
    for i, m in enumerate(marks):
        end = marks[i + 1].start() if i + 1 < len(marks) else len(text)
        out.append((m.group(1), text[m.end() : end].strip()))
    return out
CHANGE_RE = re.compile(
    r"^(.*?)\s+(" + "|".join(re.escape(t) for t in sorted(TIERS, key=len, reverse=True)) + r")"
    r"\s*(?:->|→|-->)\s*(" + "|".join(re.escape(t) for t in sorted(TIERS, key=len, reverse=True)) + r")\s*$"
)
DATE_RE = re.compile(r"^\s*(\d{1,2})/(\d{1,2})/(\d{2,4})\s*:?\s*$")
MIRA_RE = re.compile(r"battlecats\.miraheze\.org/wiki/([^\s\"'>]+)")

VARIANTS = {"UF": "ultra", "UT": "ultra_talent", "T": "true"}


def wiki_title_from_url(url: str) -> str:
    m = MIRA_RE.search(url)
    if not m:
        return ""
    return unquote(m.group(1)).replace("_", " ").strip()


def split_variant(name: str) -> tuple[str, str, str | None]:
    """'Windy (UF)' -> ('Windy', 'ultra', None); unknown tags kept as a label."""
    m = re.match(r"^(.*?)\s*\(([^)]+)\)\s*$", name.strip())
    if not m:
        return name.strip(), "base", None
    base, tag = m.group(1).strip(), m.group(2).strip()
    key = tag.upper().replace("PRE-", "")
    if key in VARIANTS:
        variant = VARIANTS[key]
        if tag.upper().startswith("PRE-"):
            return base, "base", tag
        return base, variant, None
    return base, "base", tag


def split_units(blob: str) -> list[str]:
    """'Thundia (UF), Kai (UT), Kuu (UT)' -> list, tolerating 'n/a'."""
    if blob.strip().lower() in {"n/a", "na", "none", "-"}:
        return []
    parts = re.split(r",(?![^(]*\))", blob)
    return [p.strip() for p in parts if p.strip() and p.strip().lower() != "n/a"]


def page_blocks(html: str) -> list[dict]:
    """Content elements in document order: headings, paragraphs, and their links.

    `text` joins every text node with a space, which keeps tier lines splittable
    but breaks words that Google Sites wraps in several spans ("d amage",
    "Alien ."). `prose` keeps the page's own whitespace instead, so it reads
    correctly; it is only used for unit-card descriptions, where no structure
    has to be recovered from it.
    """
    soup = BeautifulSoup(html, "lxml")
    for br in soup.find_all("br"):
        br.replace_with("\n")
    out: list[dict] = []
    for el in soup.select("h1, h2, h3, h4, p.zfr3Q"):
        text = " ".join(el.get_text(" ", strip=True).split())
        if not text:
            continue
        prose = " ".join(el.get_text("").split())
        links = [a.get("href", "") for a in el.select("a[href]")]
        out.append({"tag": el.name, "text": text, "prose": prose, "links": links})
    return out


def parse_page(path, slug: str) -> dict:
    blocks = page_blocks(path.read_text(encoding="utf-8", errors="replace"))
    ratings: list[dict] = []
    cards: list[dict] = []
    prose: list[dict] = []

    is_rating_page = bool(RATING_PAGE_RE.match(slug))
    section = None
    cur_unit: dict | None = None

    for b in blocks:
        text, tag = b["text"], b["tag"]
        if tag in {"h1", "h2"}:
            section = text
            cur_unit = None
            continue
        if tag in {"h3", "h4"}:
            cur_unit = {"display_name": text, "slug": slug, "description": "", "wiki_title": None}
            cards.append(cur_unit)
            continue

        segments = tier_segments(text) if is_rating_page else []
        if segments and "faq" not in (section or "").lower():
            for tier, blob in segments:
                for raw_name in split_units(blob):
                    base, variant, label = split_variant_prefix(raw_name)
                    ratings.append(
                        {
                            "display_name": base,
                            "variant": variant,
                            "variant_label": label,
                            "tier": tier,
                            "tier_rank": TIER_RANK[tier],
                            "banner_slug": slug,
                            "scope": "cumulative" if slug == "/current-tier-list" else "banner",
                            "raw": raw_name,
                        }
                    )
            continue

        mira = [wiki_title_from_url(u) for u in b["links"] if "miraheze" in u]
        mira += [wiki_title_from_url(text)] if MIRA_RE.search(text) else []
        mira = [x for x in mira if x]
        if cur_unit is not None:
            if mira:
                cur_unit["wiki_title"] = mira[0]
            elif not text.startswith("http"):
                cur_unit["description"] = (cur_unit["description"] + " " + b["prose"]).strip()
        elif len(text) > 40:
            prose.append({"section": section, "text": text})

    return {"ratings": ratings, "cards": cards, "prose": prose}


def parse_changelog(path) -> list[dict]:
    blocks = page_blocks(path.read_text(encoding="utf-8", errors="replace"))
    out: list[dict] = []
    cur_date: str | None = None
    pending: list[dict] = []

    for b in blocks:
        text = b["text"]
        dm = DATE_RE.match(text)
        if dm:
            mth, day, yr = dm.groups()
            yr = f"20{yr}" if len(yr) == 2 else yr
            cur_date = f"{yr}-{int(mth):02d}-{int(day):02d}"
            pending = []
            continue

        # Some entries put the date inline ahead of the first change.
        lead = re.match(r"^(\d{1,2})/(\d{1,2})/(\d{2,4}):?\s+(.*)$", text)
        if lead:
            mth, day, yr, text = lead.groups()
            yr = f"20{yr}" if len(yr) == 2 else yr
            cur_date = f"{yr}-{int(mth):02d}-{int(day):02d}"
            pending = []

        if text.lower().startswith("reasoning"):
            reason = text.split(":", 1)[1].strip() if ":" in text else text
            for p in pending:
                p["reasoning"] = reason
            pending = []
            continue

        cm = CHANGE_RE.match(text)
        if cm and cur_date:
            raw_name, from_t, to_t = cm.group(1).strip(), cm.group(2), cm.group(3)
            raw_name = re.sub(r"^[-*•]\s*", "", raw_name)
            base, variant, label = split_variant_prefix(raw_name)
            rec = {
                "changed_on": cur_date,
                "display_name": base,
                "variant": variant,
                "variant_label": label,
                "from_tier": from_t,
                "to_tier": to_t,
                "from_rank": TIER_RANK.get(from_t),
                "to_rank": TIER_RANK.get(to_t),
                "reasoning": None,
                "raw": text,
            }
            out.append(rec)
            pending.append(rec)
    return out


def split_variant_prefix(name: str) -> tuple[str, str, str | None]:
    """Variants also appear as prefixes: 'UF Bora', 'Pre-UF Bora', 'Non-UT Twinstars'."""
    n = name.strip()
    m = re.match(r"^(Pre-|Non-)?(UF|UT|T)\s+(.+)$", n, re.IGNORECASE)
    if m:
        pre, tag, rest = m.groups()
        if pre:
            # "Pre-UF"/"Non-UT" rate the unit *without* that investment, i.e. base.
            return rest.strip(), "base", f"{pre.rstrip('-').title()}-{tag.upper()}"
        return rest.strip(), VARIANTS[tag.upper()], None
    return split_variant(n)


def main() -> None:
    pages = read_json(SRC / "_pages.json", []) or []
    log(f"[tierlist] parsing {len(pages)} pages")

    all_ratings: list[dict] = []
    all_cards: list[dict] = []
    docs: list[dict] = []
    changes: list[dict] = []

    for path in sorted(SRC.glob("*.html")):
        slug = "/" + path.stem.replace("__", "/")
        if "changelog/tier-list-changelog" in slug:
            changes = parse_changelog(path)
            continue
        res = parse_page(path, slug)
        all_ratings.extend(res["ratings"])
        all_cards.extend(res["cards"])
        if res["prose"]:
            body = "\n\n".join(p["text"] for p in res["prose"])
            docs.append(
                {
                    "slug": slug,
                    "url": f"https://www.battlecatstierlist.com{slug}",
                    "title": slug.strip("/").split("/")[-1].replace("-", " ").title(),
                    "section": slug.strip("/").split("/")[0],
                    "body": body,
                }
            )

    # Alias table: XSkull display name -> canonical Miraheze title, learned from
    # the links he puts on every unit card.
    alias: dict[str, str] = {}
    alias_votes: dict[str, set] = defaultdict(set)
    for c in all_cards:
        if c["wiki_title"]:
            alias_votes[c["display_name"].lower()].add(c["wiki_title"])
    for name, titles in alias_votes.items():
        if len(titles) == 1:
            alias[name] = next(iter(titles))

    log(f"[tierlist] {len(all_ratings)} rating rows across {len(set(r['banner_slug'] for r in all_ratings))} pages")
    log(f"[tierlist] {len(all_cards)} unit cards; {len(alias)} name->wiki aliases learned")
    log(f"[tierlist] {len(changes)} changelog entries")
    log(f"[tierlist] {len(docs)} prose pages (methodology etc.)")

    write_json(
        PARSED / "ratings.json",
        {
            "ratings": all_ratings,
            "cards": all_cards,
            "alias": alias,
            "ambiguous_alias": {k: sorted(v) for k, v in alias_votes.items() if len(v) > 1},
            "changes": changes,
            "tier_rank": TIER_RANK,
        },
    )
    write_json(PARSED / "tierlist_docs.json", docs)
    log(f"[tierlist] wrote {PARSED / 'ratings.json'}")


if __name__ == "__main__":
    main()
