"""Render a tier list folder into the files you share.

    tier_lists/<slug>/tierlist.png     the grid plus the title and tier lines
    tier_lists/<slug>/descriptions.md  two columns of icon + write-up cards
    tier_lists/<slug>/img/             the icons the markdown points at

The look copies XSkull's lists (TierMaker colours, native 104x79 icons, Lexend
for the text). Sizes in STYLE are native pixels; his screenshots show the same
layout at about 0.70x.

    python tools/tierlist/render.py advent_cats_xskull
    python tools/tierlist/render.py --all
"""

from __future__ import annotations

import argparse
import html
import math
import shutil
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

import core

STYLE = {
    "bg": (26, 26, 26),            # row background
    "rule": (0, 0, 0),             # line under each row
    "label_text": (26, 26, 26),
    "label_size": 18,              # Arial, tier letters
    "panel_bg": (255, 255, 255),
    "panel_text": (13, 13, 13),
    "panel_left": 98,              # gap between grid and title
    "panel_right": 60,
    "title_weight": 500,           # Lexend Medium, as on his site
    "title_size": 64,
    "title_top": 39,               # top of a capital in the title
    "line_weight": 400,            # Atkinson Hyperlegible Next
    "line_size": 22,
    "line_top": 155,               # top of a capital in the first tier line
    "line_pitch": 34,
    "missing_icon": (90, 90, 90),
}

# Badge geometry, from the Dark Heroes screenshot scaled to native size.
PLUS = {"size": 24, "thick": 8, "left": 9, "bottom": 8, "color": (85, 255, 0)}
MINUS = {"w": 28, "h": 8, "left": 8, "bottom": 9, "color": (255, 0, 0), "edge": (64, 16, 16)}
TALENT = {"size": 26, "right": 4, "bottom": 4}


# --- fonts -------------------------------------------------------------------

@lru_cache(maxsize=None)
def variable_font(path: str, weight: int, size: int) -> ImageFont.FreeTypeFont:
    """A variable font at one weight. Each weight needs its own font object,
    because a variation setting belongs to the object, not the file."""
    try:
        f = ImageFont.truetype(path, size)
        f.set_variation_by_axes([weight])
        return f
    except (OSError, ValueError) as e:
        core.log(f"[render] {Path(path).name} unavailable ({e}); using Arial")
        return ImageFont.truetype(str(core.FONT_LABEL), size)


def lexend(weight: int, size: int) -> ImageFont.FreeTypeFont:
    return variable_font(str(core.FONT_LEXEND), weight, size)


def body_font(weight: int, size: int) -> ImageFont.FreeTypeFont:
    return variable_font(str(core.FONT_BODY), weight, size)


@lru_cache(maxsize=None)
def label_font(size: int) -> ImageFont.FreeTypeFont:
    try:
        return ImageFont.truetype(str(core.FONT_LABEL), size)
    except OSError:
        return lexend(500, size)


def ink_top_to_baseline(font: ImageFont.FreeTypeFont, top: int) -> int:
    """Baseline y that puts the top of a capital letter at `top`."""
    return top - font.getbbox("H", anchor="ls")[1]


# --- pieces ------------------------------------------------------------------

def hex_rgb(h: str) -> tuple[int, int, int]:
    h = h.lstrip("#")
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))


def label_fill(color: str | list[str], w: int, h: int) -> Image.Image:
    if isinstance(color, str):
        return Image.new("RGB", (w, h), hex_rgb(color))
    edge, centre = hex_rgb(color[0]), hex_rgb(color[1])
    strip = Image.new("RGB", (w, 1))
    half = (w - 1) / 2
    for x in range(w):
        t = 1 - abs(x - half) / half if half else 1
        strip.putpixel((x, 0), tuple(round(e + (c - e) * t) for e, c in zip(edge, centre)))
    return strip.resize((w, h), Image.NEAREST)


def icon_image(unit: dict, form: str) -> Image.Image:
    """The form's icon as RGBA at 104x80, the size TierMaker scales images to."""
    f = core.form_of(unit, form)
    path = core.icon_file(f["icon"]) if f.get("icon") else None
    if path is None:
        canvas = Image.new("RGBA", (core.ICON_W, core.ICON_H), (0, 0, 0, 0))
        ImageDraw.Draw(canvas).rectangle([0, 0, core.ICON_W - 1, core.ICON_H - 1],
                                         fill=STYLE["missing_icon"], outline=(0, 0, 0), width=3)
        return canvas
    return Image.open(path).convert("RGBA").resize((core.ICON_W, core.ICON_H), Image.LANCZOS)


def dim(im: Image.Image) -> Image.Image:
    """XSkull's 'without the investment' look: the icon at half brightness."""
    r, g, b, a = im.split()
    rgb = Image.merge("RGB", (r, g, b)).point(lambda v: v // 2)
    return Image.merge("RGBA", (*rgb.split(), a))


def badge_plus() -> Image.Image:
    s, t, c = PLUS["size"], PLUS["thick"], PLUS["color"]
    im = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    lo = (s - t) // 2
    d.rectangle([lo, 0, lo + t - 1, s - 1], fill=c)
    d.rectangle([0, lo, s - 1, lo + t - 1], fill=c)
    return im


def badge_minus() -> Image.Image:
    w, h = MINUS["w"], MINUS["h"]
    im = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    ImageDraw.Draw(im).rectangle([0, 0, w - 1, h - 1], fill=MINUS["color"],
                                 outline=MINUS["edge"], width=1)
    return im


@lru_cache(maxsize=None)
def badge_talent(size: int | None = None) -> Image.Image:
    """A lookalike of the gold cat-eared medallion XSkull puts on talented units.
    Drawn at 8x and scaled down so the edges stay smooth."""
    size = size or TALENT["size"]
    k = 8
    S = size * k
    im = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    gold, gold_dark, red, red_light = (247, 196, 46), (150, 98, 0), (222, 60, 44), (250, 170, 150)
    cx, cy, r = S / 2, S * 0.56, S * 0.42
    ear = [(cx - r * 0.95, cy - r * 0.35), (cx - r * 0.75, cy - r * 1.18), (cx - r * 0.2, cy - r * 0.9)]
    for pts in (ear, [(2 * cx - x, y) for x, y in ear]):
        d.polygon(pts, fill=gold, outline=gold_dark, width=k)
    d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=gold, outline=gold_dark, width=k)
    r2 = r * 0.68
    d.ellipse([cx - r2, cy - r2, cx + r2, cy + r2], fill=red, outline=red_light, width=int(k * 1.2))
    glyph = lexend(800, int(r2 * 1.25))
    d.text((cx, cy + r2 * 0.05), "P", font=glyph, fill=(255, 226, 214), anchor="mm")
    return im.resize((size, size), Image.LANCZOS)


# --- the image ---------------------------------------------------------------

def grid_size(data: dict) -> tuple[int, list[int]]:
    L = core.layout_of(data)
    width = (L["label_w"] + L["pad"] + L["per_row"] * core.ICON_W
             + (L["per_row"] - 1) * L["gap"] + L["pad_r"])
    lines = [max(1, math.ceil(len(t.get("items") or []) / L["per_row"])) for t in data["tiers"]]
    return width, lines


def render_grid(data: dict, cat: dict[int, dict]) -> Image.Image:
    L = core.layout_of(data)
    width, lines = grid_size(data)
    height = sum(n * L["row_h"] + L["sep"] for n in lines)
    img = Image.new("RGBA", (width, height), STYLE["bg"] + (255,))
    draw = ImageDraw.Draw(img)
    font = label_font(STYLE["label_size"])
    plus, minus, talent = badge_plus(), badge_minus(), badge_talent()

    y = 0
    for tier, n in zip(data["tiers"], lines):
        h = n * L["row_h"]
        img.paste(label_fill(core.tier_color(tier), L["label_w"], h), (0, y))
        draw.text((L["label_w"] / 2, y + h / 2), tier["label"], font=font,
                  fill=STYLE["label_text"], anchor="mm")
        for i, item in enumerate(tier.get("items") or []):
            unit = cat.get(item["unit_id"])
            if unit is None:
                continue
            x = L["label_w"] + L["pad"] + (i % L["per_row"]) * (core.ICON_W + L["gap"])
            iy = y + (i // L["per_row"]) * L["row_h"]
            icon = icon_image(unit, item.get("form") or "normal")
            if core.is_dimmed(item, unit):
                icon = dim(icon)
            if item.get("standing", 0) > 0:
                icon.alpha_composite(plus, (PLUS["left"], core.ICON_H - PLUS["bottom"] - plus.height))
            elif item.get("standing", 0) < 0:
                icon.alpha_composite(minus, (MINUS["left"], core.ICON_H - MINUS["bottom"] - minus.height))
            if item.get("talents") and item.get("form") != "ultra":
                icon.alpha_composite(talent, (core.ICON_W - TALENT["right"] - talent.width,
                                              core.ICON_H - TALENT["bottom"] - talent.height))
            img.alpha_composite(icon, (x, iy))
        draw.rectangle([0, y + h, width - 1, y + h + L["sep"] - 1], fill=STYLE["rule"])
        y += h + L["sep"]
    return img.convert("RGB")


def wrap_tier(prefix: str, names: list[str], font: ImageFont.FreeTypeFont,
              width: float) -> list[tuple[float, str]]:
    """One tier's line, broken between names (never inside one) to fit `width`.
    Continuation lines hang under the first name, as on the maker's board.
    Returns (x offset, text) per visual line."""
    indent = font.getlength(prefix)
    room = width - indent
    toks = [n + "," for n in names[:-1]] + names[-1:]
    rows: list[str] = []
    for tok in toks:
        if rows and font.getlength(rows[-1] + " " + tok) <= room:
            rows[-1] += " " + tok
        else:
            rows.append(tok)
    return [(0, prefix + rows[0])] + [(indent, r) for r in rows[1:]]


def render_png(data: dict, cat: dict[int, dict]) -> Image.Image:
    grid = render_grid(data, cat)
    title_f = lexend(STYLE["title_weight"], STYLE["title_size"])
    line_f = body_font(STYLE["line_weight"], STYLE["line_size"])
    title = data.get("title") or ""
    title_w = title_f.getlength(title)

    wrap = core.layout_of(data).get("text_w")
    if wrap:
        wrap = max(float(wrap), title_w)   # the title never wraps
        rows = [r for prefix, names in core.tier_parts(data, cat)
                for r in wrap_tier(prefix, names, line_f, wrap)]
        text_w = max([wrap] + [x + line_f.getlength(s) for x, s in rows])   # the board's width
    else:
        rows = [(0, s) for s in core.tier_lines(data, cat)]
        text_w = max([title_w] + [line_f.getlength(s) for _, s in rows])
    left = grid.width + STYLE["panel_left"]
    width = int(left + text_w + STYLE["panel_right"])
    last = STYLE["line_top"] + STYLE["line_pitch"] * max(len(rows) - 1, 0)
    height = max(grid.height, last + STYLE["line_pitch"] + 20)

    img = Image.new("RGB", (width, height), STYLE["panel_bg"])
    img.paste(grid, (0, 0))
    d = ImageDraw.Draw(img)
    d.text((left, ink_top_to_baseline(title_f, STYLE["title_top"])), title, font=title_f,
           fill=STYLE["panel_text"], anchor="ls")
    for i, (x, s) in enumerate(rows):
        top = STYLE["line_top"] + i * STYLE["line_pitch"]
        d.text((left + x, ink_top_to_baseline(line_f, top)), s, font=line_f,
               fill=STYLE["panel_text"], anchor="ls")
    return img


# --- the markdown ------------------------------------------------------------

def text_escape(s: str) -> str:
    """Escape for HTML text, leaving quotes readable in the markdown source."""
    return html.escape(s, quote=False)


def description_html(entry: dict) -> str:
    desc = entry.get("description")
    if isinstance(desc, dict):
        parts = [f"({core.FORM_LABEL[f]}): {desc[f].strip()}" for f in core.FORMS
                 if (desc.get(f) or "").strip()]
        return "<br><br>".join(text_escape(p) for p in parts)
    return text_escape((desc or "").strip())


def render_md(data: dict, cat: dict[int, dict], folder: Path) -> str:
    """Cards in tier order, two per table row: icon, text, icon, text."""
    seen, order = set(), []
    for t in data["tiers"]:
        for item in t.get("items") or []:
            if item["unit_id"] not in seen and item["unit_id"] in cat:
                seen.add(item["unit_id"])
                order.append(item["unit_id"])

    img_dir = folder / "img"
    if img_dir.exists():
        shutil.rmtree(img_dir)
    img_dir.mkdir(parents=True)

    cells = []
    for uid in order:
        unit = cat[uid]
        entry = (data.get("units") or {}).get(str(uid)) or {}
        f = core.form_of(unit, unit["display_form"])
        src = core.icon_file(f["icon"]) if f.get("icon") else None
        name = f"{uid}_{f['idx']}.png"
        if src:
            shutil.copyfile(src, img_dir / name)
        name_text = entry.get("name") or unit["name"]
        title = text_escape(name_text)
        body = description_html(entry)
        link = unit.get("wiki_url") or ""
        text = f"<b>{title}</b>"
        if body:
            text += f"<br><br>{body}"
        if link:
            text += f'<br><br><a href="{html.escape(link)}">{text_escape(link)}</a>'
        icon = (f'<img src="img/{name}" width="{core.ICON_W}" alt="{html.escape(name_text)}">'
                if src else "")
        cells.append((icon, text))

    rows = []
    for i in range(0, len(cells), 2):
        pair = cells[i:i + 2]
        tds = []
        for icon, text in pair:
            tds.append(f'<td width="{core.ICON_W + 16}" valign="top">{icon}</td>')
            tds.append(f'<td valign="top">{text}</td>')
        if len(pair) == 1:
            tds.append("<td></td><td></td>")
        rows.append("<tr>\n" + "\n".join(tds) + "\n</tr>")

    title = data.get("title") or folder.name
    return f"# {title}\n\n<table>\n" + "\n".join(rows) + "\n</table>\n"


# --- entry points ------------------------------------------------------------

def render(slug: str, catalog: dict | None = None) -> dict:
    data = core.load_list(slug)
    cat = core.catalog_by_id(catalog or core.load_catalog())
    folder = core.list_dir(slug)
    png = folder / "tierlist.png"
    render_png(data, cat).save(png, optimize=True)
    md = folder / "descriptions.md"
    md.write_text(render_md(data, cat, folder), encoding="utf-8")
    return {"png": str(png), "md": str(md)}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("slugs", nargs="*", help="folder names under tier_lists/")
    ap.add_argument("--all", action="store_true", help="render every tier list")
    args = ap.parse_args()
    slugs = [x["slug"] for x in core.all_lists()] if args.all else args.slugs
    if not slugs:
        ap.error("name a tier list, or pass --all")
    catalog = core.load_catalog()
    for slug in slugs:
        out = render(slug, catalog)
        core.log(f"[render] {slug}: {out['png']}")
        core.log(f"[render] {slug}: {out['md']}")


if __name__ == "__main__":
    main()
