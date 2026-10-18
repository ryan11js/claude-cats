"""Shared pieces of the tier list maker.

serve.py (the browser board), render.py (the PNG and markdown) and
import_xskull.py all read from here, so the board and the exported image agree
on colours, tags and which icons are dimmed.

A tier list lives in tier_lists/<slug>/tierlist.json:

    {"version": 1, "title": "Advent Cat Tier List", "list_sep": ": ",
     "layout": {"per_row": 4, "text_w": 700},
     "tiers": [{"label": "SSS", "color": "sss",
                "items": [{"id": "p1", "unit_id": 581, "form": "normal",
                           "talents": false, "standing": 0, "dim": null, "tag": null}]}],
     "units": {"581": {"name": "Rock", "description": "..."}}}

`description` is either a string or, when forms play differently, a map keyed
normal / evolved / true / ultra.
"""

from __future__ import annotations

import io
import json
import os
import re
import sqlite3
import sys
import threading
import time
import uuid
from collections import Counter
from pathlib import Path

import requests
import yaml
from PIL import Image

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))

from common import DB, RAW, USER, USER_AGENT, log  # noqa: E402

HERE = Path(__file__).parent
TIER_LISTS = ROOT / "tier_lists"
ICON_CACHE = RAW / "icons"
# The game's own deploy icons (110x85, thick black frame), as uploaded to the
# wiki. XSkull's images use these; battlecatsinfo's 104x79 crops are the fallback.
WIKI_FILE = "https://battlecats.miraheze.org/wiki/Special:FilePath/"
BCINFO_IMG = "https://battlecatsinfo.github.io/img/"
# Drawn size: TierMaker scales every image to 80 px tall.
ICON_W, ICON_H = 104, 80

# XSkull's site: Lexend for headings, Atkinson Hyperlegible Next for body text.
# Both are OFL (licences alongside them in fonts/).
FONT_LEXEND = HERE / "fonts" / "Lexend[wght].ttf"
FONT_BODY = HERE / "fonts" / "AtkinsonHyperlegibleNext[wght].ttf"
FONT_LABEL = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts" / "arial.ttf"

FORMS = ["normal", "evolved", "true", "ultra"]
FORM_LABEL = {"normal": "First Form", "evolved": "Evolved Form",
              "true": "True Form", "ultra": "Ultra Form"}

SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")
PLACEHOLDER_NAME = re.compile(r"^\d+[-_ ]\d+$")

# Measured from XSkull's images (TierMaker's palette). SSS and SS are mirrored
# horizontal gradients, lighter in the middle: [edge, centre].
TIER_COLORS: dict[str, str | list[str]] = {
    "sss": ["#A9F9F9", "#F6F7F7"],
    "ss": ["#FEC252", "#FEF97A"],
    "s": "#FF7F7F",
    "a": "#FFBF7F",
    "b": "#FFFF7F",
    "c": "#7FFF7F",
    "d": "#7FFFFF",
    "e": "#7F7FFF",
    "f": "#FF7FFF",
}
PRESETS = {
    "sss-f": ["SSS", "SS", "S", "A", "B", "C", "D", "E", "F"],
    "s-f": ["S", "A", "B", "C", "D", "E", "F"],
}

# Native pixel sizes (icons at 104x80). The screenshots of XSkull's lists are
# this layout shown at about 0.70x.
DEFAULT_LAYOUT = {
    "per_row": 4,     # icons per line before a tier wraps
    "label_w": 93,    # tier label column
    "row_h": 80,      # one line of icons
    "sep": 1,         # black rule under every row
    "pad": 8,         # gap between label column and first icon
    "gap": 16,        # gap between icons
    "pad_r": 15,      # space after the last icon slot
    # "text_w" (optional): how wide the tier lines may run before they wrap,
    # between names, with a hanging indent. Absent means one line per tier.
}


def color_key(label: str) -> str:
    """'S+' -> 's', 'SSS' -> 'sss'. Unknown labels fall back to grey."""
    key = label.strip().rstrip("+-").lower()
    return key if key in TIER_COLORS else ""


def tier_color(tier: dict) -> str | list[str]:
    c = tier.get("color") or color_key(tier.get("label", ""))
    if isinstance(c, str) and c.startswith("#"):
        return c
    return TIER_COLORS.get(c, "#BFBFBF")


# --- tags and dimming --------------------------------------------------------

def auto_tag(item: dict, unit: dict) -> str:
    """XSkull's suffixes: (UF), (UT), (T) = True Form; (TL) is ours, for regular
    talents, so it cannot be confused with his (T)."""
    if item.get("form") == "ultra":
        return "(UF)"
    if item.get("talents"):
        return "(UT)" if unit.get("has_ultra_talent") else "(TL)"
    if item.get("form") == "true" and unit.get("display_form") != "true":
        return "(T)"  # not for Ancient Eggs, whose true form is the default
    return ""


def item_tag(item: dict, unit: dict) -> str:
    tag = item.get("tag")
    return auto_tag(item, unit) if tag is None else tag


def is_dimmed(item: dict, unit: dict) -> bool:
    """XSkull darkens a unit rated without its investment (plain Vigler next to
    Vigler (UF)). Units with nothing to invest in are never darkened."""
    if item.get("dim") is not None:
        return bool(item["dim"])
    investable = unit.get("has_ultra_form") or unit.get("has_ultra_talent")
    return bool(investable) and item.get("form") != "ultra" and not item.get("talents")


def item_label(item: dict, data: dict, unit: dict) -> str:
    name = ((data.get("units") or {}).get(str(item["unit_id"])) or {}).get("name") or unit["name"]
    tag = item_tag(item, unit)
    return f"{name} {tag}" if tag else name


def tier_parts(data: dict, catalog: dict[int, dict]) -> list[tuple[str, list[str]]]:
    """('S: ', ['Corn', 'Bullet Train']) per tier; an empty tier reads ['n/a']."""
    sep = data.get("list_sep", ": ")
    out = []
    for t in data.get("tiers") or []:
        names = [item_label(i, data, catalog[i["unit_id"]]) for i in t.get("items") or []
                 if i["unit_id"] in catalog]
        out.append((f"{t['label']}{sep}", names or ["n/a"]))
    return out


def tier_lines(data: dict, catalog: dict[int, dict]) -> list[str]:
    """'S: Corn, Bullet Train, Jetpack' / 'F - n/a', one per tier."""
    return [prefix + ", ".join(names) for prefix, names in tier_parts(data, catalog)]


def layout_of(data: dict) -> dict:
    return {**DEFAULT_LAYOUT, **(data.get("layout") or {})}


# --- the unit catalog --------------------------------------------------------

def _connect() -> sqlite3.Connection:
    db = DB / "bc.sqlite"
    if not db.exists():
        sys.exit(f"No database at {db}. Run: python scripts/update.py")
    con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    return con


def load_catalog() -> dict:
    """Every unit the maker can place, plus the category and banner lists."""
    con = _connect()
    units: dict[int, dict] = {}
    for r in con.execute(
        "SELECT unit_id, name_en, wiki_title, wiki_url, rarity, rarity_idx, has_true_form,"
        " has_ultra_form, has_talents, has_ultra_talent FROM unit ORDER BY unit_id"
    ):
        units[r["unit_id"]] = {
            "id": r["unit_id"], "first_name": r["name_en"], "wiki_title": r["wiki_title"],
            "wiki_url": r["wiki_url"], "rarity": r["rarity"], "rarity_idx": r["rarity_idx"],
            "has_true_form": r["has_true_form"], "has_ultra_form": r["has_ultra_form"],
            "has_talents": r["has_talents"], "has_ultra_talent": r["has_ultra_talent"],
            "forms": [], "groups": [], "xskull_names": [],
        }

    for r in con.execute(
        "SELECT unit_id, form, form_idx, form_name, icon_path FROM unit_form ORDER BY unit_id, form_idx"
    ):
        u = units.get(r["unit_id"])
        if u is not None:
            u["forms"].append({"form": r["form"], "idx": r["form_idx"],
                               "name": r["form_name"], "icon": r["icon_path"]})

    for r in con.execute("SELECT unit_id, kind, slug FROM unit_group"):
        if r["unit_id"] in units:
            units[r["unit_id"]]["groups"].append(f"{r['kind']}:{r['slug']}")

    votes: dict[int, Counter] = {}
    for r in con.execute("SELECT unit_id, display_name FROM rating WHERE unit_id IS NOT NULL"):
        votes.setdefault(r["unit_id"], Counter())[r["display_name"]] += 1

    groups = [dict(r) for r in con.execute(
        "SELECT kind, slug, name, section, MIN(sort) AS sort, COUNT(*) AS n"
        " FROM unit_group GROUP BY kind, slug ORDER BY kind, sort, name"
    )]
    con.close()

    aliases = _user_aliases()
    out = []
    for uid, u in units.items():
        for f in u["forms"]:
            if f["name"] and PLACEHOLDER_NAME.match(f["name"]):
                f["name"] = None  # "730_1": the game's own placeholder, not a name
        if u["first_name"] and PLACEHOLDER_NAME.match(u["first_name"]):
            u["first_name"] = None
        named = [f["name"] for f in u["forms"] if f["name"]]
        if not u["wiki_title"] and not named:
            continue  # placeholder slots for unreleased units
        u["xskull_names"] = [n for n, _ in votes.get(uid, Counter()).most_common()]
        u["name"] = (u["xskull_names"] or [u["first_name"] or (named[0] if named else f"Unit {uid}")])[0]
        for f in u["forms"]:
            f["name"] = f["name"] or f"{u['name']} ({FORM_LABEL.get(f['form'], f['form'])})"
        # Every Ancient Egg's first form is the same generic egg, so show the
        # first form that has an icon of its own.
        own = [f for f in u["forms"] if f["icon"] and f["icon"].startswith("u/")]
        u["display_form"] = (own[0] if own else u["forms"][0])["form"] if u["forms"] else "normal"
        keys = {u["name"], u["first_name"] or "", u["wiki_title"] or "", *named,
                *u["xskull_names"], *aliases.get(u["wiki_title"] or "", [])}
        u["search"] = " | ".join(sorted(k.lower() for k in keys if k))
        out.append(u)

    # Count only units the maker shows, and drop groups that are left empty.
    sizes = Counter(g for u in out for g in u["groups"])
    for g in groups:
        g["n"] = sizes[f"{g['kind']}:{g['slug']}"]
    return {"units": out, "groups": [g for g in groups if g["n"]]}


def _user_aliases() -> dict[str, list[str]]:
    """wiki title -> the names the user's aliases.yaml maps onto it."""
    path = USER / "aliases.yaml"
    if not path.exists():
        return {}
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    out: dict[str, list[str]] = {}
    blocks = [data.get("aliases") or {}] + list((data.get("page_aliases") or {}).values())
    for block in blocks:
        for name, title in (block or {}).items():
            if isinstance(title, str):
                out.setdefault(title, []).append(name)
    return out


def catalog_by_id(catalog: dict) -> dict[int, dict]:
    return {u["id"]: u for u in catalog["units"]}


def form_of(unit: dict, form: str) -> dict:
    for f in unit["forms"]:
        if f["form"] == form:
            return f
    return unit["forms"][0]


# --- icons -------------------------------------------------------------------

_locks: dict[str, threading.Lock] = {}
_locks_guard = threading.Lock()
_net = threading.Lock()          # one download at a time, spaced out
_last_fetch = [0.0]
FETCH_GAP = 0.2                  # seconds between requests
_missing: set[str] = set()
_local = threading.local()


def _session() -> requests.Session:
    s = getattr(_local, "session", None)
    if s is None:
        s = requests.Session()
        s.headers["User-Agent"] = USER_AGENT
        _local.session = s
    return s


def icon_cache_path(icon_path: str) -> Path:
    return ICON_CACHE / (icon_path.replace("/", "_") + ".png")


def wiki_icon_name(icon_path: str) -> str:
    """'u/196/3' -> 'Uni196_u00.png'; egg sprites 's/10/1' -> 'Uni010_m01.png'."""
    kind, num, idx = icon_path.split("/")
    if kind == "s":
        return f"Uni{int(num):03d}_m{int(idx):02d}.png"
    return f"Uni{int(num):03d}_{'fcsu'[int(idx)]}00.png"


def _get(url: str) -> bytes | None:
    """A PNG body, or None on 404 / error. Not retried: a miss falls back."""
    with _net:
        gap = time.monotonic() - _last_fetch[0]
        if gap < FETCH_GAP:
            time.sleep(FETCH_GAP - gap)
        _last_fetch[0] = time.monotonic()
        try:
            r = _session().get(url, timeout=20)
        except requests.RequestException as e:
            log(f"[icons] {url}: {e}")
            return None
    if r.status_code == 200 and r.content.startswith(b"\x89PNG"):
        return r.content
    if r.status_code != 404:
        log(f"[icons] {url}: HTTP {r.status_code}")
    return None


def normalise_icon(im: Image.Image) -> Image.Image:
    """Crop to the icon's black frame.

    Wiki uploads are usually the 110x85 icon on a transparent 128x128 canvas,
    but a few are opaque with a white margin around the frame (Lone Cat and
    Kitten is 112x86). Cropping to the dark pixels removes that margin; the
    size guard stops it from eating into an icon that is light near its edge.
    """
    im = im.convert("RGBA")
    box = im.getchannel("A").getbbox()
    if box:
        im = im.crop(box)
    dark = im.convert("L").point(lambda v: 255 if v < 230 else 0).getbbox()
    if dark and dark[2] - dark[0] >= 100 and dark[3] - dark[1] >= 75:
        im = im.crop(dark)
    return im


def icon_file(icon_path: str, fetch: bool = True) -> Path | None:
    """Local copy of a unit icon ('u/196/3'), downloading it if needed.

    Tries the wiki's game icon first, then battlecatsinfo's. A miss on both is
    remembered for the life of the process, and files land under a unique temp
    name so two threads asking for the same icon never see half a file.
    """
    path = icon_cache_path(icon_path)
    if path.exists():
        return path
    if not fetch or icon_path in _missing:
        return None
    with _locks_guard:
        lock = _locks.setdefault(icon_path, threading.Lock())
    with lock:
        if path.exists():
            return path
        png = _get(WIKI_FILE + wiki_icon_name(icon_path)) or _get(BCINFO_IMG + icon_path + ".png")
        if png is None:
            _missing.add(icon_path)
            return None
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(f"{path.name}.{uuid.uuid4().hex}.tmp")
        normalise_icon(Image.open(io.BytesIO(png))).save(tmp, format="PNG")
        os.replace(tmp, path)
        return path


# --- tier list files ---------------------------------------------------------

def list_dir(slug: str) -> Path:
    if not SLUG_RE.match(slug):
        raise ValueError(f"bad tier list name: {slug!r} (use a-z, 0-9, - and _)")
    return TIER_LISTS / slug


def load_list(slug: str) -> dict:
    return json.loads((list_dir(slug) / "tierlist.json").read_text(encoding="utf-8"))


def save_list(slug: str, data: dict) -> Path:
    folder = list_dir(slug)
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / "tierlist.json"
    tmp = path.with_name(f"tierlist.json.{uuid.uuid4().hex}.tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    os.replace(tmp, path)
    return path


def new_list(title: str, preset: str = "s-f") -> dict:
    labels = PRESETS.get(preset, PRESETS["s-f"])
    return {
        "version": 1,
        "title": title,
        "list_sep": ": ",
        "layout": {"per_row": DEFAULT_LAYOUT["per_row"]},
        "tiers": [{"label": t, "color": color_key(t), "items": []} for t in labels],
        "units": {},
    }


def new_item_id() -> str:
    return "p" + uuid.uuid4().hex[:8]


def all_lists() -> list[dict]:
    out = []
    if TIER_LISTS.exists():
        for d in sorted(TIER_LISTS.iterdir()):
            f = d / "tierlist.json"
            if f.exists():
                try:
                    title = json.loads(f.read_text(encoding="utf-8")).get("title") or d.name
                except (ValueError, OSError):
                    title = d.name
                out.append({"slug": d.name, "title": title,
                            "has_png": (d / "tierlist.png").exists()})
    return out
