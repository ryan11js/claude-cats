"""Fetch article wikitext from the two Battle Cats wikis via the MediaWiki API.

Two-phase so that updates stay cheap:

  Phase A  ask for revision IDs only, 500 pages per request. No content, so a
           full survey of ~9k articles costs ~18 requests.
  Phase B  fetch content only for pages whose revid differs from the manifest,
           50 per request.

On a first run phase B does all the work; on later runs it usually does almost
none. Fandom's HTML is behind a Cloudflare managed challenge, but its api.php is
not - so this must remain the only way we touch Fandom.

Usage:
    python scripts/fetch_wiki.py miraheze
    python scripts/fetch_wiki.py fandom
    python scripts/fetch_wiki.py both --limit 200
"""

from __future__ import annotations

import argparse
import sys

from common import (
    RAW,
    PoliteSession,
    load_source_manifest,
    log,
    safe_filename,
    save_source_manifest,
    write_json,
)

SITES = {
    "miraheze": {
        "api": "https://battlecats.miraheze.org/w/api.php",
        "page_url": "https://battlecats.miraheze.org/wiki/{}",
        "license": "CC BY-SA 4.0",
    },
    "fandom": {
        # scriptpath is empty on Fandom: /api.php, NOT /w/api.php
        "api": "https://battle-cats.fandom.com/api.php",
        "page_url": "https://battle-cats.fandom.com/wiki/{}",
        "license": "CC BY-SA",
    },
}


def survey(sess: PoliteSession, api: str, namespace: int = 0) -> dict[str, dict]:
    """Phase A: title -> {pageid, revid, timestamp} for every article. No content."""
    pages: dict[str, dict] = {}
    params = {
        "action": "query",
        "generator": "allpages",
        "gapnamespace": namespace,
        "gaplimit": 500,
        "gapfilterredir": "nonredirects",
        "prop": "revisions",
        "rvprop": "ids|timestamp",
        "format": "json",
        "formatversion": 2,
        "maxlag": 5,
    }
    while True:
        data = sess.get_json(api, params)
        for p in data.get("query", {}).get("pages", []):
            revs = p.get("revisions") or []
            if not revs:
                continue
            pages[p["title"]] = {
                "pageid": p["pageid"],
                "revid": revs[0]["revid"],
                "timestamp": revs[0]["timestamp"],
            }
        log(f"  surveyed {len(pages)} articles...")
        if "continue" not in data:
            break
        params.update(data["continue"])
    return pages


def fetch_content(sess: PoliteSession, api: str, pageids: list[int]) -> dict[int, dict]:
    """Phase B: full wikitext for the given page ids, 50 at a time."""
    out: dict[int, dict] = {}
    for i in range(0, len(pageids), 50):
        chunk = pageids[i : i + 50]
        data = sess.get_json(
            api,
            {
                "action": "query",
                "pageids": "|".join(str(x) for x in chunk),
                "prop": "revisions",
                "rvprop": "content|ids|timestamp",
                "rvslots": "main",
                "format": "json",
                "formatversion": 2,
                "maxlag": 5,
            },
        )
        for p in data.get("query", {}).get("pages", []):
            revs = p.get("revisions") or []
            if not revs:
                continue
            slot = revs[0].get("slots", {}).get("main", {})
            out[p["pageid"]] = {
                "title": p["title"],
                "pageid": p["pageid"],
                "revid": revs[0]["revid"],
                "timestamp": revs[0]["timestamp"],
                "wikitext": slot.get("content", ""),
            }
        log(f"  fetched {min(i + 50, len(pageids))}/{len(pageids)} pages")
    return out


def run(site: str, limit: int | None = None) -> int:
    cfg = SITES[site]
    outdir = RAW / site
    outdir.mkdir(parents=True, exist_ok=True)
    sess = PoliteSession(delay=1.0)
    site_man: dict = load_source_manifest(site)

    log(f"[{site}] surveying revisions...")
    current = survey(sess, cfg["api"])
    log(f"[{site}] {len(current)} articles live on the wiki")

    stale = [
        (title, meta)
        for title, meta in current.items()
        if str(site_man.get(title, {}).get("revid")) != str(meta["revid"])
        or not (outdir / f"{safe_filename(title)}.json").exists()
    ]
    if limit:
        stale = stale[:limit]

    if not stale:
        log(f"[{site}] already up to date - nothing to fetch")
    else:
        log(f"[{site}] {len(stale)} pages new or changed; fetching content...")
        by_id = {meta["pageid"]: title for title, meta in stale}
        got = fetch_content(sess, cfg["api"], list(by_id.keys()))
        for pageid, rec in got.items():
            rec["site"] = site
            rec["url"] = cfg["page_url"].format(rec["title"].replace(" ", "_"))
            rec["license"] = cfg["license"]
            write_json(outdir / f"{safe_filename(rec['title'])}.json", rec)
            site_man[rec["title"]] = {
                "pageid": pageid,
                "revid": rec["revid"],
                "timestamp": rec["timestamp"],
                "file": f"{safe_filename(rec['title'])}.json",
            }

    # Pages deleted or renamed upstream: drop them from the manifest so the
    # loader stops expecting them, but leave the raw file on disk.
    removed = [t for t in list(site_man) if t not in current]
    for t in removed:
        site_man.pop(t, None)
    if removed:
        log(f"[{site}] {len(removed)} pages no longer exist upstream (manifest pruned)")

    save_source_manifest(site, site_man)
    log(f"[{site}] done - {len(site_man)} articles tracked in {outdir}")
    return len(stale)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("site", choices=["miraheze", "fandom", "both"])
    ap.add_argument("--limit", type=int, default=None, help="cap pages fetched (for testing)")
    args = ap.parse_args()

    sites = ["miraheze", "fandom"] if args.site == "both" else [args.site]
    for s in sites:
        try:
            run(s, args.limit)
        except Exception as e:  # noqa: BLE001
            log(f"[{s}] FAILED: {e}")
            sys.exit(1)


if __name__ == "__main__":
    main()
