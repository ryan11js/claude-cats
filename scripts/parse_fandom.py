"""Extract stage strategy guides from the Fandom wiki.

Miraheze is the better source for unit write-ups, but Fandom retains substantial
stage-specific strategy content - the 4-crown Stories of Legend / Uncanny Legends
material. Verified sizes: "Legend Stages/UL" 4,097 words, "Revival of Origin"
2,792, "An Ancient Curse" 1,814.

Only pages with real strategy prose are kept, so the corpus stays useful rather
than mirroring 8,000 articles of stat tables.

Output: parsed/fandom_guides.json
"""

from __future__ import annotations

import json
import re

from common import PARSED, RAW, load_source_manifest, log, write_json
from wikitext import split_sections, to_plain

# Section headings that actually contain advice. Editors number and qualify
# them ("Strategy 1", "Strategy 2 (4 Crown Restrictions)", "Recommended Ubers:"),
# and by late 2026 most stage pages used the numbered form, so an optional
# number, parenthetical and trailing colon are accepted after the keyword.
WANTED = re.compile(
    r"^(?:strategy|strategies|strategy/?usage|walkthrough|tips|how to beat|cheese|"
    r"recommended (?:lineup|units|ubers(?:/legends)?)|recommendations|battleground|guide)s?"
    r"(?:\s*\d+)?\s*(?:\(.*\))?\s*:?$",
    re.IGNORECASE,
)
MIN_WORDS = 40


def main() -> None:
    src = RAW / "fandom"
    # Only pages still live upstream. Deleted/renamed articles stay on disk as a
    # cache but are dropped from the manifest, and must not leak into the corpus.
    manifest = load_source_manifest("fandom")
    live = {e["file"] for e in manifest.values() if isinstance(e, dict) and e.get("file")}
    files = sorted(p for p in src.glob("*.json") if not live or p.name in live)
    log(f"[fandom] scanning {len(files)} live pages for strategy content "
        f"({len(list(src.glob('*.json'))) - len(files)} stale files skipped)")

    guides: list[dict] = []
    for i, fp in enumerate(files, 1):
        try:
            rec = json.loads(fp.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            continue
        wt = rec.get("wikitext") or ""
        if not wt:
            continue
        for sec in split_sections(wt):
            title = sec["title"].strip()
            if not WANTED.match(title):
                continue
            body = to_plain(sec["body"], keep_links=True)
            if len(body.split()) < MIN_WORDS:
                continue
            guides.append(
                {
                    "title": rec.get("title"),
                    "section": title,
                    "url": rec.get("url"),
                    "revid": rec.get("revid"),
                    "words": len(body.split()),
                    "body": body,
                }
            )
        if i % 2000 == 0:
            log(f"  ...{i}/{len(files)}")

    guides.sort(key=lambda g: -g["words"])
    total_words = sum(g["words"] for g in guides)
    log(f"[fandom] {len(guides)} strategy sections, {total_words:,} words total")
    log("[fandom] largest:")
    for g in guides[:8]:
        log(f"    {g['words']:>5}w  {g['title']} / {g['section']}")

    write_json(PARSED / "fandom_guides.json", guides)
    log(f"[fandom] wrote {PARSED / 'fandom_guides.json'}")


if __name__ == "__main__":
    main()
