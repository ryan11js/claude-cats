"""Turn one of XSkull's tier-list pages into a tier list folder.

Reads his placements from `rating` (in page order) and his unit write-ups from
`doc`, so the result can be rendered, compared against his image, or used as a
starting point for your own list.

    python tools/tierlist/import_xskull.py advent-cats --title "Advent Cat Tier List"
    python tools/tierlist/import_xskull.py dark-heroes --out dark_heroes_xskull

What the database cannot supply: the +/- standing marks, which he only draws in
the image. They start empty unless the tier itself is written 'S+' or 'A-'.
"""

from __future__ import annotations

import argparse
import datetime as dt
import re
import sqlite3

import core
from core import DB, RAW

LADDER = ["SSS", "SS", "S", "A", "B", "C", "D", "E", "F"]

# rating.variant -> how the placement is drawn
VARIANT_ITEM = {
    "base": {"form": "normal", "talents": False},
    "true": {"form": "true", "talents": False},
    "ultra": {"form": "ultra", "talents": False},
    "ultra_talent": {"form": "normal", "talents": True},
}
FORM_SPLIT = re.compile(r"\((First|Evolved|True|Ultra) Form\):\s*")
FORM_KEY = {"First": "normal", "Evolved": "evolved", "True": "true", "Ultra": "ultra"}


def split_tier(tier: str) -> tuple[str, int]:
    """'S+' -> ('S', 1), 'A-' -> ('A', -1), 'SS' -> ('SS', 0)."""
    if tier.endswith("+"):
        return tier[:-1], 1
    if tier.endswith("-"):
        return tier[:-1], -1
    return tier, 0


def split_description(text: str) -> str | dict:
    """'(First Form): a (True Form): b' -> {'normal': 'a', 'true': 'b'}."""
    parts = FORM_SPLIT.split(text or "")
    if len(parts) < 3:
        return (text or "").strip()
    return {FORM_KEY[parts[i]]: parts[i + 1].strip() for i in range(1, len(parts) - 1, 2)}


def page_separator(slug: str) -> str:
    """Whether the page writes 'SSS: Rock' or 'S - Vigler'."""
    path = RAW / "tierlist" / (slug.strip("/").replace("/", "__") + ".html")
    if path.exists():
        text = re.sub(r"<[^>]+>", " ", path.read_text(encoding="utf-8", errors="replace"))
        m = re.search(r"(?:^|\s)(?:SSS|SS|S|A|B|C|D|E|F)[+-]?\s*([-–:])\s+\S", text)
        if m:
            return ": " if m.group(1) == ":" else " - "
    return ": "


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("page", help="the page name at the end of its URL, e.g. advent-cats")
    ap.add_argument("--title", help="defaults to '<Page Name> Tier List'")
    ap.add_argument("--out", help="folder name under tier_lists/ (default <page>_xskull)")
    args = ap.parse_args()

    con = sqlite3.connect(f"file:{DB / 'bc.sqlite'}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    slugs = [r[0] for r in con.execute(
        "SELECT DISTINCT banner_slug FROM rating WHERE scope='banner' AND banner_slug LIKE ?",
        (f"%/{args.page.strip('/')}",))]
    if len(slugs) != 1:
        raise SystemExit(f"expected one XSkull page ending in /{args.page}, found {slugs}")
    slug = slugs[0]
    url = f"https://www.battlecatstierlist.com{slug}"

    rows = con.execute(
        "SELECT unit_id, display_name, variant, variant_label, tier FROM rating"
        " WHERE banner_slug=? AND unit_id IS NOT NULL ORDER BY page_order", (slug,)
    ).fetchall()
    docs = {r["unit_id"]: r["body"] for r in con.execute(
        "SELECT unit_id, body FROM doc WHERE source='xskull' AND section='unit_overview'"
        " AND url=? ORDER BY doc_id DESC", (url,))}
    game = con.execute("SELECT value FROM meta WHERE key='tierlist_game_version'").fetchone()
    con.close()

    by_tier: dict[str, list[dict]] = {t: [] for t in LADDER}
    units: dict[str, dict] = {}
    for r in rows:
        tier, standing = split_tier(r["tier"])
        item = {"id": core.new_item_id(), "unit_id": r["unit_id"], **VARIANT_ITEM[r["variant"]],
                "standing": standing, "dim": None,
                "tag": f"({r['variant_label']})" if r["variant_label"] else None}
        by_tier.setdefault(tier, []).append(item)
        entry = units.setdefault(str(r["unit_id"]), {"name": r["display_name"]})
        if r["unit_id"] in docs and "description" not in entry:
            entry["description"] = split_description(docs[r["unit_id"]])

    top = next((i for i, t in enumerate(LADDER) if by_tier[t]), 0)
    tiers = [{"label": t, "color": core.color_key(t), "items": by_tier[t]} for t in LADDER[top:]]
    widest = max((len(t["items"]) for t in tiers), default=4)

    page = slug.rstrip("/").split("/")[-1]
    data = {
        "version": 1,
        "title": args.title or f"{page.replace('-', ' ').title()} Tier List",
        "list_sep": page_separator(slug),
        "layout": {"per_row": min(max(widest, 4), 10)},
        "source": {"kind": "xskull", "url": url,
                   "imported": dt.date.today().isoformat(),
                   "tierlist_game_version": game[0] if game else None},
        "tiers": tiers,
        "units": units,
    }
    out = args.out or f"{page.replace('-', '_')}_xskull"
    path = core.save_list(out, data)
    missing = [u["name"] for u in units.values() if "description" not in u]
    core.log(f"[import] {len(rows)} placements, {len(units)} units, {len(tiers)} tiers -> {path}")
    if missing:
        core.log(f"[import] no write-up on the page for: {', '.join(missing)}")


if __name__ == "__main__":
    main()
