"""Drag-and-drop tier list maker.

Opens a local page with a tier board and a pool of every unit, filterable by
rarity, banner (Ubers and Legends) and category (the non-Uber menu: Normal,
Crazed, Li'l, ... Ancient Eggs). Right-click a placed unit to pick which form's
icon it shows, toggle talents, mark +/- within the tier, or edit its write-up.
The board, pool, inspector and render preview are windows (wm.js) that snap,
tile and resize together; app.js is the maker itself.
Work autosaves to tier_lists/<name>/tierlist.json; Render writes the PNG and the
descriptions markdown next to it.

    python tools/tierlist/serve.py            # opens a browser
    python tools/tierlist/serve.py --no-open
    python tools/tierlist/fetch_icons.py      # optional: download every icon up front
"""

from __future__ import annotations

import argparse
import io
import json
import re
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import unquote, urlsplit

import core
import render

HTML = core.HERE / "index.html"
FONTS = core.HERE / "fonts"
SCRIPTS = {"/wm.js", "/app.js"}   # the window manager and the maker, next to index.html
ICON_RE = re.compile(r"^/icon/([us]/\d+/\d)\.png$")
LIST_RE = re.compile(r"^/list/([a-z0-9][a-z0-9_-]{0,63})(/tierlist\.png)?$")


def png_bytes(im) -> bytes:
    buf = io.BytesIO()
    im.save(buf, format="PNG")
    return buf.getvalue()


class Handler(BaseHTTPRequestHandler):
    catalog: dict = {}
    catalog_json: bytes = b"{}"
    assets: dict[str, bytes] = {}

    def log_message(self, *a):  # keep the console clean
        pass

    def _send(self, code: int, body: bytes, ctype: str = "application/json",
              cache: str = "no-store") -> None:
        try:
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", cache)
            self.end_headers()
            self.wfile.write(body)
        except (ConnectionAbortedError, ConnectionResetError, BrokenPipeError):
            pass  # the browser gave up on it (e.g. a lazy image scrolled away)

    def _json(self, obj, code: int = 200) -> None:
        self._send(code, json.dumps(obj, ensure_ascii=False).encode("utf-8"))

    def _body(self) -> dict:
        n = int(self.headers.get("Content-Length", 0))
        return json.loads(self.rfile.read(n) or b"{}")

    def do_GET(self):
        path = unquote(urlsplit(self.path).path)
        if path in ("/", "/index.html"):
            return self._send(200, HTML.read_bytes(), "text/html; charset=utf-8")
        if path in SCRIPTS:
            return self._send(200, (core.HERE / path[1:]).read_bytes(), "text/javascript; charset=utf-8")
        if path == "/catalog":
            return self._send(200, self.catalog_json)
        if path == "/lists":
            return self._json(core.all_lists())

        m = ICON_RE.match(path)
        if m:
            f = core.icon_file(m.group(1))
            if f is None:
                return self._send(404, b"", "image/png")
            return self._send(200, f.read_bytes(), "image/png", "max-age=86400")

        if path.startswith("/asset/") and path[7:] in self.assets:
            return self._send(200, self.assets[path[7:]], "image/png", "max-age=3600")

        if path.startswith("/fonts/"):
            f = FONTS / path[7:]
            if f.parent == FONTS and f.suffix == ".ttf" and f.exists():
                return self._send(200, f.read_bytes(), "font/ttf", "max-age=86400")

        m = LIST_RE.match(path)
        if m:
            folder = core.list_dir(m.group(1))
            if m.group(2):
                png = folder / "tierlist.png"
                return (self._send(200, png.read_bytes(), "image/png") if png.exists()
                        else self._send(404, b"", "image/png"))
            if (folder / "tierlist.json").exists():
                return self._json(core.load_list(m.group(1)))
            return self._json({"error": "no such tier list"}, 404)

        self._send(404, b"{}")

    def do_POST(self):
        path = unquote(urlsplit(self.path).path)
        try:
            body = self._body()
            if path == "/new":
                slug = body.get("slug", "")
                folder = core.list_dir(slug)
                if (folder / "tierlist.json").exists():
                    return self._json({"error": f"{slug} already exists"}, 409)
                core.save_list(slug, core.new_list(body.get("title") or slug, body.get("preset", "s-f")))
                return self._json({"ok": True, "slug": slug})

            m = LIST_RE.match(path)
            if m and not m.group(2):
                saved = core.save_list(m.group(1), body["data"])
                return self._json({"ok": True, "path": str(saved)})

            if path.startswith("/render/"):
                slug = path[len("/render/"):]
                core.list_dir(slug)  # validates the name
                out = render.render(slug, self.catalog)
                return self._json({"ok": True, **out, "png_url": f"/list/{slug}/tierlist.png"})
        except ValueError as e:
            return self._json({"error": str(e)}, 400)
        except Exception as e:  # report to the page instead of dropping the request
            core.log(f"[tierlist] {path}: {e!r}")
            return self._json({"error": repr(e)}, 500)
        self._json({"error": "unknown endpoint"}, 404)


class Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = False  # a second copy should fail, not share the port


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--port", type=int, default=8732)
    ap.add_argument("--no-open", action="store_true")
    args = ap.parse_args()

    catalog = core.load_catalog()
    Handler.catalog = catalog
    Handler.catalog_json = json.dumps({
        **catalog,
        "tier_colors": core.TIER_COLORS,
        "presets": core.PRESETS,
        "layout": core.DEFAULT_LAYOUT,
        "form_labels": core.FORM_LABEL,
        "icon_size": [core.ICON_W, core.ICON_H],
        "badges": {"plus": render.PLUS, "minus": render.MINUS, "talent": render.TALENT},
    }, ensure_ascii=False).encode("utf-8")
    Handler.assets = {
        "plus.png": png_bytes(render.badge_plus()),
        "minus.png": png_bytes(render.badge_minus()),
        "talent.png": png_bytes(render.badge_talent()),
    }
    cached = len(list(core.ICON_CACHE.glob("*.png"))) if core.ICON_CACHE.exists() else 0
    core.log(f"[tierlist] {len(catalog['units'])} units, {len(catalog['groups'])} groups, "
             f"{cached} icons cached (missing ones download as you browse)")

    srv = Server(("127.0.0.1", args.port), Handler)
    url = f"http://127.0.0.1:{args.port}/"
    core.log(f"[tierlist] open {url}   (Ctrl+C to stop - your work autosaves)")
    if not args.no_open:
        threading.Timer(0.5, lambda: webbrowser.open(url)).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        core.log("\n[tierlist] stopped")


if __name__ == "__main__":
    main()
