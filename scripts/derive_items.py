"""Derive the evolution-material item ID -> name table.

battlecatsinfo encodes evolution costs as ordered "qty!itemId" lists, e.g.
    evol_require  = 200000!0|3!33|2!30|3!34|1!36|1!37
    evol4_require = 2000000!0|1!181|1!182|10!38
Item ID 0 is XP. The other IDs index the game's item table, but titem.tsv's row
order only lines up with those IDs in the catfruit band - it diverges for stones
and gems, so a fixed offset cannot be trusted.

The Miraheze {{Catfruit Evolution}} template lists the same materials in the same
order with the same quantities:
    Catfruit1 = GreenSeed        Quantity Catfruit1 = x3
    Catfruit2 = PurpleSeed       Quantity Catfruit2 = x2

So we align them positionally across every unit that has both, and only accept a
name for an ID when the quantities corroborate it. Each ID's mapping is then
reported with the vote count and agreement rate that produced it.

Output: parsed/items.json
"""

from __future__ import annotations

import json
import re
from collections import Counter, defaultdict

from common import PARSED, RAW, log, safe_filename, write_json
from wikitext import find_templates

DATA = RAW / "bcinfo" / "data"
XP_ITEM_ID = 0


def load_cat_tsv() -> dict[int, dict[str, str]]:
    lines = (DATA / "cat.tsv").read_text(encoding="utf-8").splitlines()
    header = lines[0].split("\t")
    out: dict[int, dict[str, str]] = {}
    for uid, ln in enumerate(lines[1:]):
        cells = ln.split("\t")
        cells += [""] * (len(header) - len(cells))
        out[uid] = dict(zip(header, cells))
    return out


def parse_require(raw: str) -> list[tuple[int, int]]:
    """'200000!0|3!33' -> [(200000, 0), (3, 33)] preserving order."""
    out = []
    for part in (raw or "").split("|"):
        part = part.strip()
        if "!" not in part:
            continue
        q, _, i = part.partition("!")
        try:
            out.append((int(q), int(i)))
        except ValueError:
            continue
    return out


QTY_RE = re.compile(r"x?\s*([\d,]+)")


def wiki_materials(params: dict, ultra: bool) -> list[tuple[str, int]]:
    """Ordered [(short_name, qty)] from a {{Catfruit Evolution}} template."""
    suffix = " ultra" if ultra else ""
    out: list[tuple[str, int]] = []
    for n in range(1, 9):
        name = params.get(f"catfruit{n}{suffix}", "").strip()
        qty_raw = params.get(f"quantity catfruit{n}{suffix}", "").strip()
        if not name or not qty_raw:
            continue
        m = QTY_RE.search(qty_raw)
        if not m:
            continue
        out.append((name, int(m.group(1).replace(",", ""))))
    return out


def main() -> None:
    wiki = json.loads((PARSED / "wiki_units.json").read_text(encoding="utf-8"))
    cats = load_cat_tsv()

    votes: dict[int, Counter] = defaultdict(Counter)
    aligned = skipped = 0

    for uid_s, w in wiki.items():
        uid = int(uid_s)
        row = cats.get(uid)
        if not row:
            continue
        fp = RAW / "miraheze" / f"{safe_filename(w['wiki_title'])}.json"
        if not fp.exists():
            continue
        wt = json.loads(fp.read_text(encoding="utf-8")).get("wikitext", "")
        tpls = find_templates(wt, "Catfruit Evolution")
        if not tpls:
            continue
        params = tpls[0].params

        for req_col, is_ultra in (("evol_require", False), ("evol4_require", True)):
            bc = [(q, i) for q, i in parse_require(row.get(req_col, "")) if i != XP_ITEM_ID]
            wk = wiki_materials(params, ultra=is_ultra)
            if not bc or not wk:
                continue
            if len(bc) != len(wk):
                skipped += 1
                continue
            # Only trust the pairing when every quantity agrees.
            if any(q != wq for (q, _), (_, wq) in zip(bc, wk)):
                skipped += 1
                continue
            for (_, item_id), (name, _) in zip(bc, wk):
                votes[item_id][name] += 1
            aligned += 1

    log(f"[items] aligned {aligned} evolution blocks ({skipped} skipped: shape/qty mismatch)")

    table: dict[str, dict] = {}
    for item_id, c in sorted(votes.items()):
        name, n = c.most_common(1)[0]
        total = sum(c.values())
        table[str(item_id)] = {
            "name": name,
            "votes": n,
            "total": total,
            "agreement": round(n / total, 4),
            "alternatives": {k: v for k, v in c.items() if k != name} or None,
        }

    table[str(XP_ITEM_ID)] = {"name": "XP", "votes": aligned, "total": aligned, "agreement": 1.0,
                              "alternatives": None}

    log(f"[items] resolved {len(table)} item IDs")
    for item_id, info in sorted(table.items(), key=lambda kv: int(kv[0])):
        flag = "OK" if info["agreement"] >= 0.98 else "??"
        alt = f"  alts={info['alternatives']}" if info["alternatives"] else ""
        log(
            f"  {flag} id {item_id:>3} -> {info['name']:<16} "
            f"{info['votes']}/{info['total']} ({info['agreement']:.0%}){alt}"
        )

    bad = [k for k, v in table.items() if v["agreement"] < 0.98]
    write_json(PARSED / "items.json", {"items": table, "aligned_blocks": aligned,
                                       "skipped_blocks": skipped, "low_confidence": bad})
    log(f"\n[items] wrote {PARSED / 'items.json'}")
    if bad:
        log(f"[items] NOTE: {len(bad)} IDs below 98% agreement: {bad}")


if __name__ == "__main__":
    main()
