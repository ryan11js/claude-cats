"""Render a lineup set into the files you share.

    lineups/<slug>/img/<lineup id>.png   the battle bar: two rows of five, with costs
    lineups/<slug>/lineups.md            every lineup: image, slot table, live combos

The PNG copies the Organize screen: icons with the Chapter 2 price in the
corner. A unit the restriction will not let you deploy gets a red COMBO tag,
since it is in the lineup only for its cat combo.

    python tools/lineup/render.py 4_crown_sol
    python tools/lineup/render.py --all
"""

from __future__ import annotations

import argparse
import html
import importlib.util
from pathlib import Path

from PIL import Image, ImageDraw

import engine

tl = engine.tl
_spec = importlib.util.spec_from_file_location("tl_render", engine.ROOT / "tools" / "tierlist" / "render.py")
tlr = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(tlr)

W, H = tl.ICON_W, tl.ICON_H
GAP, PAD, ROW_GAP = 10, 16, 12
LABEL_W = 70
BG = (214, 170, 96)        # the Organize screen's tan
PANEL = (233, 205, 150)
EMPTY = (190, 150, 84)
COST = (255, 214, 0)
COMBO_RED = (215, 38, 38)


def slot_icon(unit: dict, slot: dict, deployable: bool) -> Image.Image:
    im = tlr.icon_image(unit, slot.get("form", "normal")).copy()
    d = ImageDraw.Draw(im)
    cost = f"{round(engine.slot_cost(unit, slot.get('form', 'normal'), bool(slot.get('talents'))) * engine.CH2)}¢"
    font = tlr.lexend(700, 17)
    d.text((W - 5, H - 4), cost, font=font, fill=COST, anchor="rd", stroke_width=3, stroke_fill=(0, 0, 0))
    if slot.get("talents") and unit.get("talents"):
        im.alpha_composite(tlr.badge_talent(20), (4, H - 24))
    if not deployable:
        tag = tlr.lexend(700, 13)
        d.rectangle([0, 0, 58, 17], fill=COMBO_RED)
        d.text((29, 9), "COMBO", font=tag, fill=(255, 255, 255), anchor="mm")
    return im


def render_png(lineup: dict, restriction: str, units: dict[int, dict]) -> Image.Image:
    allowed = set(engine.RESTRICTIONS[restriction]["rarities"])
    w = PAD * 2 + LABEL_W + 5 * W + 4 * GAP
    h = PAD * 2 + 2 * H + ROW_GAP + 44
    im = Image.new("RGBA", (w, h), BG + (255,))
    d = ImageDraw.Draw(im)
    d.text((PAD, PAD + 14), lineup.get("name") or "Lineup", font=tlr.lexend(600, 24), fill=(40, 24, 8), anchor="lm")
    top = PAD + 36
    for row in range(2):
        y = top + row * (H + ROW_GAP)
        d.rounded_rectangle([PAD, y + 18, PAD + LABEL_W - 8, y + H - 18], 14, fill=(250, 200, 40), outline=(90, 60, 10), width=2)
        d.text((PAD + (LABEL_W - 8) / 2, y + H / 2), f"Page {row + 1}", font=tlr.lexend(700, 14), fill=(40, 24, 8), anchor="mm")
        for col in range(5):
            x = PAD + LABEL_W + col * (W + GAP)
            slot = lineup["slots"][row * 5 + col]
            unit = units.get(slot["unit_id"]) if slot else None
            if unit is None:
                d.rectangle([x, y, x + W - 1, y + H - 1], fill=EMPTY, outline=(120, 86, 30), width=2)
                continue
            im.alpha_composite(slot_icon(unit, slot, unit["rarity"] in allowed), (x, y))
    return im


def _esc(s: str) -> str:
    return html.escape(s or "", quote=False)


def render_md(data: dict, catalog: dict, folder: Path) -> str:
    units = {u["id"]: u for u in catalog["units"]}
    combos = {c["id"]: c for c in catalog["combos"]}
    restriction = data.get("restriction", "none")
    img = folder / "img"
    img.mkdir(parents=True, exist_ok=True)
    for old in img.glob("*.png"):
        old.unlink()

    out = [f"# {data.get('title') or folder.name}", ""]
    out.append(f"Restriction: **{engine.RESTRICTIONS[restriction]['label']}**. Costs are the Chapter 2 "
               "price the Organize screen shows. A red COMBO tag marks a unit that cannot be deployed here "
               "and sits in the lineup only for its cat combo.")
    if data.get("notes"):
        out += ["", data["notes"].strip()]
    out.append("")
    for lu in data.get("lineups", []):
        out.append(f"- [{lu.get('name')}](#{engine.slugify(lu.get('name') or '').replace('_', '-')})")
    out.append("")

    for lu in data.get("lineups", []):
        ev = engine.evaluate(lu, restriction, units, catalog["combos"])
        render_png(lu, restriction, units).save(img / f"{lu['id']}.png", optimize=True)
        out += [f"## {lu.get('name')}", ""]
        if lu.get("purpose"):
            out += [f"*{lu['purpose'].strip()}*", ""]
        out += [f"![{_esc(lu.get('name'))}](img/{lu['id']}.png)", ""]
        out += ["| # | Unit | Form | ¢ | Role | Why |", "|---|---|---|---|---|---|"]
        for i, s in enumerate(lu["slots"]):
            info = ev["slots"][i]
            if not s or not info or "error" in info:
                continue
            u = units[s["unit_id"]]
            name = f"[{info['name']}]({u['wiki_url']})" if u.get("wiki_url") else info["name"]
            form = tl.FORM_LABEL.get(info["form"], info["form"]) + (" + talents" if s.get("talents") and u.get("talents") else "")
            cost = str(info["cost_ch2"]) if info["deployable"] else f"combo only ({info['rarity']})"
            out.append(f"| {i + 1} | {name} `{u['id']}` | {form} | {cost} | {_esc(s.get('role') or '')} | {_esc(s.get('note') or '')} |")
        out.append("")
        if ev["active"]:
            out.append("**Cat combos live**")
            out.append("")
            for cid in ev["active"]:
                c = combos[cid]
                out.append(f"- {c['name']}: {c['effect']} {c['level'] or ''} (+{c['value']})")
            out.append("")
        cov = ev["coverage"]
        traits = [t for t, idx in cov["traits"].items() if idx]
        imm = [f"{k} ({len(v)})" for k, v in cov["immunities"].items() if v]
        out.append(f"Targets: {', '.join(traits) or 'none'}. Immunities: {', '.join(imm) or 'none'}. "
                   f"Deployable units: {ev['summary']['deployable']}, combo-only: {ev['summary']['combo_only']}.")
        out.append("")
        if lu.get("notes"):
            out += [lu["notes"].strip(), ""]
        warn = [w for w in ev["warnings"] if "cannot be deployed" not in w]
        if warn:
            out += ["> " + w for w in warn] + [""]
    return "\n".join(out)


def render(slug: str, catalog: dict | None = None) -> dict:
    catalog = catalog or engine.load_catalog()
    data = engine.load_set(slug)
    folder = engine.set_dir(slug)
    md = folder / "lineups.md"
    md.write_text(render_md(data, catalog, folder), encoding="utf-8")
    return {"md": str(md), "images": [f"/img/{slug}/{lu['id']}.png" for lu in data.get("lineups", [])]}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("slugs", nargs="*", help="folder names under lineups/")
    ap.add_argument("--all", action="store_true")
    args = ap.parse_args()
    slugs = [s["slug"] for s in engine.all_sets()] if args.all else args.slugs
    if not slugs:
        ap.error("name a lineup set, or pass --all")
    catalog = engine.load_catalog()
    for slug in slugs:
        out = render(slug, catalog)
        tl.log(f"[lineup] {slug}: {out['md']}")


if __name__ == "__main__":
    main()
