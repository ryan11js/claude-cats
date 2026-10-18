"""Check a rendered tier list against a screenshot of the original.

Scales tierlist.png down to the screenshot's size and writes _compare.png into
the list folder: the reference on top, the render in the middle, and the
difference (amplified) at the bottom. Prints the numbers that matter for
matching the layout: row boundaries, label colours, and where the text sits.

    python tools/tierlist/compare.py advent_cats_xskull --scale 0.702
"""

from __future__ import annotations

import argparse

from PIL import Image, ImageChops, ImageStat

import core
import render


def ink_rows(im: Image.Image, x0: int, x1: int, thresh: int = 128) -> list[tuple[int, int]]:
    """Vertical extents of dark text lines between x0 and x1."""
    g = im.convert("L")
    rows, start = [], None
    for y in range(g.height):
        dark = any(g.getpixel((x, y)) < thresh for x in range(x0, min(x1, g.width)))
        if dark and start is None:
            start = y
        elif not dark and start is not None:
            rows.append((start, y - 1))
            start = None
    return rows


def ink_x(im: Image.Image, y0: int, y1: int, x0: int, thresh: int = 128) -> tuple[int, int]:
    g = im.convert("L")
    xs = [x for x in range(x0, g.width) for y in range(y0, y1 + 1) if g.getpixel((x, y)) < thresh]
    return (min(xs), max(xs)) if xs else (0, 0)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("slug")
    ap.add_argument("--ref", help="screenshot (default: reference.png in the list folder)")
    ap.add_argument("--scale", type=float, default=0.702)
    args = ap.parse_args()

    folder = core.list_dir(args.slug)
    data = core.load_list(args.slug)
    ref = Image.open(args.ref or folder / "reference.png").convert("RGB")
    out = Image.open(folder / "tierlist.png").convert("RGB")
    small = out.resize((round(out.width * args.scale), round(out.height * args.scale)), Image.LANCZOS)

    grid_w, _ = render.grid_size(data)
    gw = round(grid_w * args.scale)
    w, h = min(gw, ref.width), min(small.height, ref.height)
    a, b = ref.crop((0, 0, w, h)), small.crop((0, 0, w, h))
    diff = ImageChops.difference(a, b)
    print(f"grid region {w}x{h}: mean abs diff per channel "
          f"{[round(v, 1) for v in ImageStat.Stat(diff).mean]}")

    # Label colours and row bands, sampled down the label column.
    L = core.layout_of(data)
    y = 0
    _, lines = render.grid_size(data)
    for tier, n in zip(data["tiers"], lines):
        hh = n * L["row_h"]
        sy = round((y + 6) * args.scale)
        for sx in (3, round(L["label_w"] * args.scale / 2)):
            if sy < ref.height:
                print(f"  {tier['label']:>3} x={sx:>2}: ref #{'%02X%02X%02X' % ref.getpixel((sx, sy))}"
                      f"  ours #{'%02X%02X%02X' % small.getpixel((sx, sy))}")
        y += hh + L["sep"]

    # Text panel: line extents in both.
    x0 = gw + 10
    for name, im in (("ref", ref), ("ours", small)):
        rows = ink_rows(im, x0, im.width)
        spans = [(r, ink_x(im, r[0], r[1], x0)) for r in rows[:12]]
        print(f"{name} text lines (y0,y1 | x0,x1):")
        for (y0, y1), (xa, xb) in spans:
            print(f"    {y0:>4},{y1:>4} h={y1 - y0 + 1:>3} | {xa:>4},{xb:>4} w={xb - xa + 1}")

    W = max(ref.width, small.width)
    sheet = Image.new("RGB", (W, ref.height + small.height + h + 20), (255, 255, 255))
    sheet.paste(ref, (0, 0))
    sheet.paste(small, (0, ref.height + 10))
    sheet.paste(diff.point(lambda v: min(255, v * 3)), (0, ref.height + small.height + 20))
    sheet.save(folder / "_compare.png")
    print(f"wrote {folder / '_compare.png'}")


if __name__ == "__main__":
    main()
