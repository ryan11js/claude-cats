"""Lineup builder: ten slots, cat combos, restriction checks and coverage.

Opens a local page with the battle bar (page 1 and page 2), a pool of every
unit and a combo panel. Every change is evaluated by engine.py, the same code
render.py and check.py use, so the page never disagrees with the exported files.

    python tools/lineup/serve.py            # opens a browser
    python tools/lineup/serve.py --no-open

Sets of lineups autosave to lineups/<slug>/lineups.json. Render writes one PNG
per lineup and lineups.md next to it.

The Plan tab builds a lineup for one stage (planner.py), and /combos is the cat
combo tier list and browser (combos.py).
"""

from __future__ import annotations

import argparse
import json
import re
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, unquote, urlsplit

import combos
import engine
import planner
import render

HTML = engine.HERE / "index.html"
SCRIPTS = {"/app.js", "/combos.js"}
COMBOS_HTML = engine.HERE / "combos.html"
ICON_RE = re.compile(r"^/icon/([us]/\d+/\d)\.png$")
SET_RE = re.compile(r"^/set/([a-z0-9][a-z0-9_-]{0,63})$")
IMG_RE = re.compile(r"^/img/([a-z0-9][a-z0-9_-]{0,63})/([a-z0-9_-]{1,64}\.png)$")


class Handler(BaseHTTPRequestHandler):
    catalog: dict = {}
    catalog_json: bytes = b"{}"
    units: dict[int, dict] = {}

    def log_message(self, *a):
        pass

    def _send(self, code: int, body: bytes, ctype: str = "application/json", cache: str = "no-store") -> None:
        try:
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", cache)
            self.end_headers()
            self.wfile.write(body)
        except (ConnectionAbortedError, ConnectionResetError, BrokenPipeError):
            pass

    def _json(self, obj, code: int = 200) -> None:
        self._send(code, json.dumps(obj, ensure_ascii=False).encode("utf-8"))

    def _body(self) -> dict:
        n = int(self.headers.get("Content-Length", 0))
        return json.loads(self.rfile.read(n) or b"{}")

    def do_GET(self):
        url = urlsplit(self.path)
        path, query = unquote(url.path), parse_qs(url.query)
        if path in ("/", "/index.html"):
            return self._send(200, HTML.read_bytes(), "text/html; charset=utf-8")
        if path == "/combos":
            return self._send(200, COMBOS_HTML.read_bytes(), "text/html; charset=utf-8")
        if path == "/stages":
            return self._json(planner.find_stages((query.get("q") or [""])[0], 30))
        if path == "/combo-scores":
            cds = list(combos.fielded_recharges())
            return self._json({"tiers": combos.TIERS, "meta_tiers": sorted(combos.META_TIERS, key=combos.TIERS.index),
                               "combos": combos.score_all(self.catalog),
                               "research": {"units": len(cds), "gain": {
                                   lv: round(combos.research_gain(v, cds), 3) if cds else None
                                   for lv, v in (("Sm", 10), ("M", 20), ("L", 30), ("XL", 50))}},
                               "weights": {"effect": combos.EFFECT_WEIGHT, "conditional": combos.CONDITIONAL,
                                           "size_cost": combos.SIZE_COST, "share_bonus": combos.SHARE_BONUS}})
        if path in SCRIPTS:
            return self._send(200, (engine.HERE / path[1:]).read_bytes(), "text/javascript; charset=utf-8")
        if path == "/catalog":
            return self._send(200, self.catalog_json)
        if path == "/sets":
            return self._json(engine.all_sets())
        m = ICON_RE.match(path)
        if m:
            f = engine.tl.icon_file(m.group(1))
            if f is None:
                return self._send(404, b"", "image/png")
            return self._send(200, f.read_bytes(), "image/png", "max-age=86400")
        m = IMG_RE.match(path)
        if m:
            f = engine.set_dir(m.group(1)) / "img" / m.group(2)
            return (self._send(200, f.read_bytes(), "image/png") if f.exists()
                    else self._send(404, b"", "image/png"))
        m = SET_RE.match(path)
        if m:
            try:
                return self._json(engine.load_set(m.group(1)))
            except FileNotFoundError:
                return self._json({"error": "no such lineup set"}, 404)
        self._send(404, b"{}")

    def do_POST(self):
        path = unquote(urlsplit(self.path).path)
        try:
            body = self._body()
            if path == "/evaluate":
                return self._json(engine.evaluate(body["lineup"], body.get("restriction", "none"),
                                                  self.units, self.catalog["combos"]))
            if path == "/plan":
                return self._json(planner.plan(int(body["stage_id"]), body.get("crown"),
                                               int(body.get("ubers") or 0), self.catalog))
            if path == "/combo-tier":
                combos.save_override(int(body["id"]), body.get("tier"))
                return self._json({"ok": True})
            if path == "/new":
                slug = body.get("slug") or engine.slugify(body.get("title", ""))
                if (engine.set_dir(slug) / "lineups.json").exists():
                    return self._json({"error": f"{slug} already exists"}, 409)
                engine.save_set(slug, engine.new_set(body.get("title") or slug, body.get("restriction", "4crown")))
                return self._json({"ok": True, "slug": slug})
            m = SET_RE.match(path)
            if m:
                saved = engine.save_set(m.group(1), body["data"])
                return self._json({"ok": True, "path": str(saved)})
            if path.startswith("/render/"):
                slug = path[len("/render/"):]
                out = render.render(slug, self.catalog)
                return self._json({"ok": True, **out})
        except ValueError as e:
            return self._json({"error": str(e)}, 400)
        except Exception as e:
            engine.tl.log(f"[lineup] {path}: {e!r}")
            return self._json({"error": repr(e)}, 500)
        self._json({"error": "unknown endpoint"}, 404)


class Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = False


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--port", type=int, default=8733)
    ap.add_argument("--no-open", action="store_true")
    args = ap.parse_args()

    catalog = engine.load_catalog()
    Handler.catalog = catalog
    Handler.units = {u["id"]: u for u in catalog["units"]}
    Handler.catalog_json = json.dumps({
        **catalog,
        "restrictions": engine.RESTRICTIONS,
        "form_labels": engine.tl.FORM_LABEL,
        "form_idx": engine.FORM_IDX,
        "ch2": engine.CH2,
        "traits": engine.TRAITS,
        "key_abilities": engine.KEY_ABILITIES,
        "key_immunities": engine.KEY_IMMUNITIES,
        "stacking": engine.STACKING,
    }, ensure_ascii=False).encode("utf-8")
    engine.tl.log(f"[lineup] {len(catalog['units'])} units, {len(catalog['combos'])} combos")

    srv = Server(("127.0.0.1", args.port), Handler)
    url = f"http://127.0.0.1:{args.port}/"
    engine.tl.log(f"[lineup] open {url}   (Ctrl+C to stop - your work autosaves)")
    if not args.no_open:
        threading.Timer(0.5, lambda: webbrowser.open(url)).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        engine.tl.log("\n[lineup] stopped")


if __name__ == "__main__":
    main()
