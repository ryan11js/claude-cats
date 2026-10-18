"""Download every unit icon into raw/icons/ so the maker never waits on one.

Optional: serve.py and render.py fetch icons on demand. Icons already on disk are
skipped, so re-running after a game update only fetches the new units. Takes
about 10 minutes from empty (requests are spaced 0.2 s apart).

    python tools/tierlist/fetch_icons.py
"""

from __future__ import annotations

from PIL import Image

import core


def renormalise_cache() -> int:
    """Re-crop cached icons that aren't the game's 110x85, e.g. ones saved before
    normalise_icon learned to drop white margins."""
    fixed = 0
    for f in core.ICON_CACHE.glob("*.png"):
        with Image.open(f) as im:
            if im.size == (110, 85):
                continue
            out = core.normalise_icon(im)
        if out.size != im.size:
            out.save(f, format="PNG")
            fixed += 1
    return fixed


def main() -> None:
    catalog = core.load_catalog()
    paths = sorted({f["icon"] for u in catalog["units"] for f in u["forms"] if f["icon"]})
    todo = [p for p in paths if not core.icon_cache_path(p).exists()]
    core.log(f"[icons] {len(paths)} icons, {len(paths) - len(todo)} already cached, {len(todo)} to fetch")
    missing = []
    for i, p in enumerate(todo, 1):
        if core.icon_file(p) is None:
            missing.append(p)
        if i % 100 == 0:
            core.log(f"[icons] {i}/{len(todo)}")
    core.log(f"[icons] done; {len(missing)} not found on either source: {missing[:20]}")
    core.log(f"[icons] re-cropped {renormalise_cache()} cached icons with a margin")


if __name__ == "__main__":
    main()
