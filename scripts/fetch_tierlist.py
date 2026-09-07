"""Fetch XSkull's battlecatstierlist.com - the analytical layer.

The site is Google Sites: server-rendered HTML, no JS execution needed, no API,
no sitemap (/sitemap.xml returns the 404 page). The full URL set is enumerable
from the navigation on /home, which every page carries, so we discover rather
than hardcode - new banner pages get picked up automatically.

Content lives in stable Google Sites classes: <p class="zfr3Q CDt4Ke"> for
paragraphs. Tier labels are split across multiple <span>s inside a paragraph, so
parsers must read the paragraph's concatenated text, never individual spans.

Pages are stored with a content hash so unchanged pages are skipped. Note that
Google Sites sends no-cache, so every request reaches origin - stay polite.

Usage:
    python scripts/fetch_tierlist.py
"""

from __future__ import annotations

import re

from bs4 import BeautifulSoup

from common import (
    RAW,
    PoliteSession,
    load_source_manifest,
    log,
    save_source_manifest,
    sha256,
    write_json,
)


def content_fingerprint(html: str) -> str:
    """Hash the visible content, not the raw bytes.

    Google Sites injects a fresh CSP `nonce` and reporting tokens on every
    request, so hashing raw HTML marks all 80 pages as changed every single run.
    Hashing the text we actually parse makes change detection mean something.
    """
    soup = BeautifulSoup(html, "lxml")
    parts = [
        " ".join(el.get_text(" ", strip=True).split())
        for el in soup.select("h1, h2, h3, h4, p.zfr3Q")
    ]
    links = sorted({a.get("href", "") for a in soup.select("a[href*='miraheze']")})
    return sha256("\n".join([p for p in parts if p] + links))

BASE = "https://www.battlecatstierlist.com"
OUTDIR = RAW / "tierlist"

# XSkull's banner-level statistics sheet, published view-only and CSV-exportable.
SHEET_CSV = (
    "https://docs.google.com/spreadsheets/d/"
    "10wzp3rOUSNCbQOCGJV-7Zy5BBK2jPC_gGgeTenPJ_gI/export?format=csv&gid=0"
)

SEEDS = ["/home", "/current-tier-list"]


def slug_to_name(path: str) -> str:
    return path.strip("/").replace("/", "__") or "index"


def discover(sess: PoliteSession) -> list[str]:
    """Walk the nav on the seed pages to build the full page list."""
    found: set[str] = set()
    for seed in SEEDS:
        html = sess.get(BASE + seed).text
        for m in re.finditer(r'href="(/[^"#?]*)"', html):
            p = m.group(1)
            # Skip Google Sites internals and asset paths.
            if p.startswith(("/_", "/system/")) or p == "/":
                continue
            found.add(p.rstrip("/") or "/home")
    found.update(SEEDS)
    return sorted(found)


def main() -> None:
    OUTDIR.mkdir(parents=True, exist_ok=True)
    sess = PoliteSession(delay=1.2)
    site_man: dict = load_source_manifest("tierlist")

    log("[tierlist] discovering pages from nav...")
    paths = discover(sess)
    log(f"[tierlist] {len(paths)} pages found")

    changed = 0
    for i, path in enumerate(paths, 1):
        url = BASE + path
        try:
            html = sess.get(url).text
        except Exception as e:  # noqa: BLE001
            log(f"  [{i}/{len(paths)}] FAILED {path}: {e}")
            continue
        h = content_fingerprint(html)
        name = slug_to_name(path)
        prev = site_man.get(path, {})
        if prev.get("sha256") == h and (OUTDIR / f"{name}.html").exists():
            continue
        (OUTDIR / f"{name}.html").write_text(html, encoding="utf-8")
        site_man[path] = {"url": url, "sha256": h, "bytes": len(html), "file": f"{name}.html"}
        changed += 1
        log(f"  [{i}/{len(paths)}] updated {path}")

    # Banner statistics sheet (small CSV, always refetched - it has no etag we can trust)
    try:
        csv = sess.get(SHEET_CSV).text
        (OUTDIR / "_banner_stats.csv").write_text(csv, encoding="utf-8")
        site_man["_banner_stats"] = {"url": SHEET_CSV, "sha256": sha256(csv), "bytes": len(csv)}
        log("[tierlist] banner statistics sheet saved")
    except Exception as e:  # noqa: BLE001
        log(f"[tierlist] banner stats sheet failed (non-fatal): {e}")

    # Version pin, used later as a staleness signal against the game version.
    home = (OUTDIR / "home.html").read_text(encoding="utf-8", errors="replace")
    ver = re.search(r"Updated Game Version\s*([\d.]+)", home) or re.search(
        r"(\d+\.\d+)\s+Tier Lists are here", home
    )
    if ver:
        site_man["_game_version"] = ver.group(1)
        log(f"[tierlist] site pins game version {ver.group(1)}")

    save_source_manifest("tierlist", site_man)
    write_json(OUTDIR / "_pages.json", paths)
    log(f"[tierlist] done - {changed} pages changed, {len(paths)} tracked")


if __name__ == "__main__":
    main()
