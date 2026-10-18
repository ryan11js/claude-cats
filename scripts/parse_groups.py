"""Group every unit by how it is obtained: a category for non-Ubers, a banner for
Ubers and Legend Rares.

Categories follow the menu of XSkull's non-Uber tier lists (Normal Cats, Crazed
Cats, ... Ancient Eggs). Banners are the gacha sets. Three sources are merged,
and a unit can sit in several groups - Luza is both a Mythic and an Ancient Egg:

  xskull    the units on each of his tier-list pages (parsed/ratings_resolved.json)
  bcinfo    gacha_scheme.json categories and pools.json gacha banners, which cover
            the units XSkull does not rate
  miraheze  page tags such as [[Category:Li'l Cats]] (parsed/wiki_units.json)

Pools are matched to XSkull's pages through an explicit table, not by guessing
from overlap. Aggregate pools (fests, Platinum, Busters) contain most of the
roster, so they only count for a unit that appears in no other pool.

Output: parsed/unit_groups.json
"""

from __future__ import annotations

from collections import defaultdict

from common import PARSED, RAW, log, read_json, write_json

BCINFO = RAW / "bcinfo" / "data"

# The user's menu, in display order. Extras come after.
CATEGORIES = [
    ("normal-cats", "Normal Cats"),
    ("crazed-cats", "Crazed Cats"),
    ("lil-cats", "Li'l Cats"),
    ("brainwashed-cats", "Brainwashed Cats"),
    ("mythic-cats", "Mythic Cats"),
    ("purchasable-specials", "Purchasable Specials"),
    ("gacha-rares", "Gacha Rares"),
    ("gacha-super-rares", "Gacha Super Rares"),
    ("advent-cats", "Advent Cats"),
    ("ancient-eggs", "Ancient Eggs"),
]
EXTRA_CATEGORIES = [
    ("killer-cats", "Killer Cats"),
    ("monthly-event-cats", "Monthly Event Cats"),
    ("stage-drops", "Other Stage Drops"),
    ("collab-event", "Collab & Event"),
]
CATEGORY_NAME = dict(CATEGORIES + EXTRA_CATEGORIES)
CATEGORY_SORT = {slug: i for i, (slug, _) in enumerate(CATEGORIES + EXTRA_CATEGORIES)}
MENU = {slug for slug, _ in CATEGORIES}

# gacha_scheme.json category keys (Taiwanese) -> menu slug.
BCINFO_CATEGORY = {
    "常駐稀有貓": "gacha-rares",            # Rare Cats
    "常駐激稀有貓": "gacha-super-rares",    # Super Rare Cats
    "土龍鑽部隊": "gacha-super-rares",      # Grandon Mining Corps
    "限定激稀有系列": "gacha-super-rares",  # Neneko and Gang
    "貓咪軍團支援隊": "gacha-super-rares",  # Reinforcements
    "洗腦貓": "brainwashed-cats",
    "狂亂貓": "crazed-cats",
    "殺意貓": "killer-cats",
    "EX罐頭購買貓": "purchasable-specials",
    "降臨和漩渦關卡掉落": "advent-cats",     # Advent and Cyclone Drops
    "遠古的蛋": "ancient-eggs",
    "月份貓": "monthly-event-cats",
}
# Story, Legend and Tower drops are mostly Mythics, but also hold Moneko and
# Bean Cats. Units here that no source calls Mythic go to "Other Stage Drops".
BCINFO_STAGE_DROPS = {"主章節掉落貓", "傳說關卡掉落貓", "風雲貓咪塔掉落貓"}

MIRAHEZE_CATEGORY = {
    "Normal Cats": "normal-cats",
    "Crazed Cats": "crazed-cats",
    "Li'l Cats": "lil-cats",
    "Brainwashed Cats": "brainwashed-cats",
    "Mythic Cats": "mythic-cats",
    "Ancient Eggs": "ancient-eggs",
}

# XSkull's banner pages: slug -> (display name, section, bcinfo pool en_names).
BANNERS = {
    # base sets
    "nekolugas": ("Nekolugas", "base", ["Tales of the Nekoluga"]),
    "dynamites": ("Dynamites", "base", ["The Dynamites"]),
    "sengoku-wargods": ("Sengoku Wargods", "base", ["Sengoku Wargods Vajiras"]),
    "galaxy-gals": ("Galaxy Gals", "base", ["Cyber Academy Galaxy Gals"]),
    "dragon-emperors": ("Dragon Emperors", "base", ["Lords of Destruction Dragon Emperors"]),
    "ultra-souls": ("Ultra Souls", "base", ["Ancient Heroes Ultra Souls"]),
    "dark-heroes": ("Dark Heroes", "base", ["Justice Strikes Back: Dark Heroes"]),
    "the-almighties": ("The Almighties", "base", ["The Almighties The Majestic Zeus"]),
    "iron-legion": ("Iron Legion", "base", ["Frontline Assault Iron Legion"]),
    "elemental-pixies": ("Elemental Pixies", "base", ["Nature's Guardians Elemental Pixies"]),
    "girls-monsters": ("Girls & Monsters", "base", ["Girls & Monsters: Angels of Terror"]),
    # collabs
    "baki-hanma": ("Baki Hanma", "collab", ["Hanma Baki: Son of Ogre"]),
    "demon-slayer": ("Demon Slayer", "collab", ["Demon Slayer: Kimetsu No Yaiba"]),
    "evangelion": ("Evangelion", "collab", ["Neon Genesis Evangelion", "Neon Genesis Evangelion 2nd"]),
    "fate-stay-night": ("Fate/stay night", "collab", ["Fate/Stay Night: Heaven's Feel"]),
    "madoka-magica": ("Madoka Magica", "collab", ["Puella Magi Madoka Magica"]),
    "merc-storia": ("Merc Storia", "collab", ["Merc Storia"]),
    "sonic-the-hedgehog": ("Sonic the Hedgehog", "collab", ["Sonic the Hedgehog"]),
    "street-fighter": ("Street Fighter", "collab", ["Street Fighter V BLUE TEAM", "Street Fighter V RED TEAM"]),
    "survive-mola-mola": ("Survive! Mola Mola!", "collab", ["Survive! Mola Mola!"]),
    # seasonal
    "valentine-gals": ("Valentine Gals", "seasonal", ["Valentine Gals"]),
    "white-day": ("White Day", "seasonal", ["White Day"]),
    "easter-carnival": ("Easter Carnival", "seasonal", ["Easter Carnival"]),
    "june-bride": ("June Bride", "seasonal", ["June Bride"]),
    "gals-of-summer-sunshine": ("Gals of Summer: Sunshine", "seasonal", ["Gals of Summer: Sunshine"]),
    "gals-of-summer-blue-ocean": ("Gals of Summer: Blue Ocean", "seasonal", ["Gals of Summer: Blue Ocean"]),
    "halloween-capsules": ("Halloween", "seasonal", ["Halloween Capsules"]),
    "xmas-gals": ("Xmas Gals", "seasonal", ["Xmas Gals"]),
    # miscellaneous: XSkull pages only, their pools are aggregates
    "uberfest-epicfest": ("Uberfest / Epicfest", "misc", []),
    "buster-exclusives": ("Buster Exclusives", "misc", []),
    "legend-rares": ("Legend Rares", "misc", []),
    "celebratory-banners": ("Celebratory Banners", "misc", []),
}
SECTION_OF_PAGE = {
    "base-tier-lists": "base",
    "collab-tier-lists": "collab",
    "seasonal-tier-lists": "seasonal",
    "miscellaneous-tier-lists": "misc",
}
SECTION_SORT = {"base": 0, "collab": 1, "seasonal": 2, "misc": 3, "other": 4}
CORE_SETS = {slug for slug, (_, section, _) in BANNERS.items() if section == "base"}

# Pools that re-run most of the roster. They only name a unit's banner when the
# unit appears in nothing else (and then only the smallest of them).
AGGREGATE_POOLS = {
    "Best of the Best Milestone Edition", "Superfest", "Uberfest", "Epicfest",
    "Platinum Capsules", "Legend Capsules", "BUSTERFEST", "Red Busters", "Air Busters",
    "Metal Busters", "Wave Busters", "Colossus Busters", "Dynasty Fest", "Royal Fest",
}
UBER_RARITIES = {"Uber Rare", "Legend Rare"}


def slugify(text: str) -> str:
    out = "".join(c.lower() if c.isalnum() else "-" for c in text)
    return "-".join(p for p in out.split("-") if p)


def banner_sort(slug: str, section: str) -> int:
    order = list(BANNERS).index(slug) if slug in BANNERS else 999
    return SECTION_SORT[section] * 1000 + order


class Groups:
    def __init__(self) -> None:
        self.rows: dict[tuple, dict] = {}
        self.by_unit: dict[int, set[tuple[str, str]]] = defaultdict(set)

    def add(self, uid: int, kind: str, slug: str, name: str, section: str,
            sort: int, source: str) -> None:
        key = (uid, kind, slug)
        row = self.rows.get(key)
        if row is None:
            self.rows[key] = {"unit_id": uid, "kind": kind, "slug": slug, "name": name,
                              "section": section, "sort": sort, "sources": {source}}
            self.by_unit[uid].add((kind, slug))
        else:
            row["sources"].add(source)

    def has(self, uid: int, kind: str, slug: str | None = None) -> bool:
        return any(k == kind and (slug is None or s == slug) for k, s in self.by_unit[uid])

    def out(self) -> list[dict]:
        rows = []
        for r in sorted(self.rows.values(), key=lambda r: (r["unit_id"], r["kind"], r["sort"])):
            r = dict(r)
            r["source"] = ",".join(sorted(r.pop("sources")))
            rows.append(r)
        return rows


def pool_units(pool: dict) -> list[int]:
    """Uber (group 3) and Legend (group 4) units in a gacha pool."""
    items = pool.get("group_items") or []
    return [i for g in items[3:5] for t, i in g if t == "unit"]


def main() -> None:
    units = read_json(PARSED / "units.json", {}) or {}
    wiki = read_json(PARSED / "wiki_units.json", {}) or {}
    ratings = (read_json(PARSED / "ratings_resolved.json", {}) or {}).get("ratings") or []
    scheme = read_json(BCINFO / "gacha_scheme.json", {}) or {}
    pools = read_json(BCINFO / "pools.json", []) or []

    rarity = {int(k): u.get("rarity") for k, u in units.items()}
    g = Groups()

    def cat(uid: int, slug: str, source: str) -> None:
        if uid in rarity and rarity[uid] not in UBER_RARITIES:
            section = "menu" if slug in MENU else "extra"
            g.add(uid, "category", slug, CATEGORY_NAME[slug], section, CATEGORY_SORT[slug], source)

    # --- XSkull's pages -----------------------------------------------------
    for r in ratings:
        uid, page = r.get("unit_id"), r.get("banner_slug") or ""
        if uid is None or r.get("scope") != "banner":
            continue
        parts = page.strip("/").split("/")
        if len(parts) != 3:
            continue
        _, group, slug = parts
        if group == "non-uber-tier-lists" and slug in CATEGORY_NAME:
            cat(uid, slug, "xskull")
        elif group in SECTION_OF_PAGE:
            # A page missing from BANNERS is a new one on his site: title-case it.
            name = BANNERS[slug][0] if slug in BANNERS else slug.replace("-", " ").title()
            section = SECTION_OF_PAGE[group]
            g.add(uid, "banner", slug, name, section, banner_sort(slug, section), "xskull")

    # --- bcinfo categories ----------------------------------------------------
    for key, ids in (scheme.get("categories") or {}).items():
        slug = BCINFO_CATEGORY.get(key)
        for uid in ids:
            if slug:
                cat(uid, slug, "bcinfo")

    # --- Miraheze tags --------------------------------------------------------
    for uid_s, w in wiki.items():
        uid = int(uid_s)
        tags = set(w.get("page_categories") or [])
        if "Mythic" in (w.get("categories") or []):
            tags.add("Mythic Cats")
        for tag in tags:
            if tag in MIRAHEZE_CATEGORY:
                cat(uid, MIRAHEZE_CATEGORY[tag], "miraheze")

    for uid, rar in rarity.items():
        if rar == "Normal":
            cat(uid, "normal-cats", "rarity")

    for key in BCINFO_STAGE_DROPS:
        for uid in (scheme.get("categories") or {}).get(key, []):
            if not g.has(uid, "category", "mythic-cats"):
                cat(uid, "stage-drops", "bcinfo")

    # --- bcinfo gacha pools -----------------------------------------------------
    pool_to_banner = {p: slug for slug, (_, _, ps) in BANNERS.items() for p in ps}
    by_name = {p["en_name"]: p for p in pools if p.get("type") in ("rare", "event")}
    members: dict[str, list[int]] = {n: pool_units(p) for n, p in by_name.items()}
    in_core = {uid for slug in CORE_SETS for p in BANNERS[slug][2] for uid in members.get(p, [])}

    unit_pools: dict[int, list[str]] = defaultdict(list)
    for name, ids in members.items():
        for uid in ids:
            unit_pools[uid].append(name)

    for uid, names in unit_pools.items():
        if rarity.get(uid) not in UBER_RARITIES:
            continue
        regular = [n for n in names if n not in AGGREGATE_POOLS]
        if uid in in_core:
            # River City and the Busters re-run old Ubers; their home is the core set.
            regular = [n for n in regular if pool_to_banner.get(n) in CORE_SETS]
        if regular:
            chosen = regular
        elif g.has(uid, "banner"):
            continue
        else:
            agg = [n for n in names if n in AGGREGATE_POOLS]
            chosen = [min(agg, key=lambda n: len(members[n]))] if agg else []
        for name in chosen:
            slug = pool_to_banner.get(name)
            if slug:
                bname, sec, _ = BANNERS[slug]
            else:
                slug, bname = "pool-" + slugify(name), name
                sec = "collab" if by_name[name].get("collab") else "other"
            g.add(uid, "banner", slug, bname, sec, banner_sort(slug, sec), "bcinfo")

    # --- everything else -------------------------------------------------------
    # Placeholder slots with no wiki page are left out entirely.
    # Ubers sold in no gacha pool (event rewards such as Nimue or Kunio-kun) get a
    # catch-all banner so the banner filter can still reach them.
    on_wiki = {int(k) for k in wiki}
    for uid, rar in rarity.items():
        if uid not in on_wiki:
            continue
        if rar in UBER_RARITIES and not g.has(uid, "banner"):
            g.add(uid, "banner", "other-ubers", "Other Ubers", "other",
                  banner_sort("other-ubers", "other") + 1, "fallback")
        elif rar not in UBER_RARITIES and not g.has(uid, "category"):
            cat(uid, "collab-event", "fallback")

    rows = g.out()
    write_json(PARSED / "unit_groups.json", rows)

    by_kind = defaultdict(lambda: defaultdict(int))
    for r in rows:
        by_kind[r["kind"]][r["name"]] += 1
    for kind in ("category", "banner"):
        log(f"[groups] {kind}: {len(by_kind[kind])} groups, "
            f"{sum(by_kind[kind].values())} memberships")
    for slug, name in CATEGORIES:
        log(f"[groups]   {name:22} {by_kind['category'][name]}")
    fallback = sorted(r["unit_id"] for r in rows if r["slug"] == "other-ubers")
    log(f"[groups] Ubers/Legends in no gacha pool (-> Other Ubers): {len(fallback)} {fallback[:12]}")


if __name__ == "__main__":
    main()
