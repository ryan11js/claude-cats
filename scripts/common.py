"""Shared plumbing for the Claude Cats fetchers.

Everything that touches the network goes through PoliteSession, and everything
that lands on disk goes through write_json/write_text so a crashed run can never
leave a half-written file behind.
"""

from __future__ import annotations

import hashlib
import json
import os
import sys
import time
from pathlib import Path
from typing import Any

import requests

ROOT = Path(__file__).resolve().parent.parent
RAW = ROOT / "raw"
PARSED = ROOT / "parsed"
DB = ROOT / "db"
CORPUS = ROOT / "corpus"
USER = ROOT / "user"

MANIFEST_PATH = RAW / "_manifest.json"

# MediaWiki's API etiquette asks clients to identify themselves with a contact
# address. Set BCWIKI_CONTACT in your environment if you want one sent; we
# deliberately do not hardcode a personal email into outgoing requests.
CONTACT = os.environ.get("BCWIKI_CONTACT", "").strip()
USER_AGENT = (
    f"ClaudeCats/0.1 (personal research database; {CONTACT})"
    if CONTACT
    else "ClaudeCats/0.1 (personal research database; local single-user tool)"
)


class PoliteSession:
    """A requests session that rate-limits itself and retries with backoff."""

    def __init__(self, delay: float = 1.0, timeout: int = 40, retries: int = 4):
        self.delay = delay
        self.timeout = timeout
        self.retries = retries
        self._last = 0.0
        self.s = requests.Session()
        self.s.headers.update({"User-Agent": USER_AGENT, "Accept-Encoding": "gzip, deflate"})

    def _wait(self) -> None:
        gap = time.monotonic() - self._last
        if gap < self.delay:
            time.sleep(self.delay - gap)
        self._last = time.monotonic()

    def get(self, url: str, params: dict | None = None, **kw) -> requests.Response:
        last_err: Exception | None = None
        for attempt in range(self.retries):
            self._wait()
            try:
                r = self.s.get(url, params=params, timeout=self.timeout, **kw)
                # 429/503 are the two the wikis actually use when asking us to slow down.
                if r.status_code in (429, 503):
                    raise requests.HTTPError(f"HTTP {r.status_code} (throttled)")
                r.raise_for_status()
                return r
            except Exception as e:  # noqa: BLE001 - retry on anything transient
                last_err = e
                if attempt < self.retries - 1:
                    back = 2.0 * (2**attempt)
                    log(f"    retry {attempt + 1}/{self.retries - 1} in {back:.0f}s ({e})")
                    time.sleep(back)
        raise RuntimeError(f"GET failed after {self.retries} attempts: {url}") from last_err

    def get_json(self, url: str, params: dict | None = None) -> Any:
        return self.get(url, params=params).json()


# battlecatsinfo's labels are Traditional Chinese, and several scripts log them
# while reporting what they derived. On Windows stdout defaults to cp1252, so a
# print of those names raises UnicodeEncodeError and kills the run. Reconfigure
# once here rather than depending on PYTHONIOENCODING being set by the caller.
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass


def log(msg: str) -> None:
    print(msg, flush=True)


def sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8", "replace")).hexdigest()


def write_text(path: Path, text: str) -> None:
    """Atomic write - temp file then replace, so readers never see a partial file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


def write_json(path: Path, obj: Any) -> None:
    write_text(path, json.dumps(obj, ensure_ascii=False, indent=1))


def read_json(path: Path, default: Any = None) -> Any:
    if not path.exists():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return default


def source_manifest_path(source: str) -> Path:
    return RAW / source / "_manifest.json"


def load_source_manifest(source: str) -> dict:
    """Per-source manifests.

    A single shared manifest file is unsafe here: fetchers can run concurrently,
    and a read-modify-write of one shared dict silently discards whatever another
    fetcher committed in between. One file per source removes the shared state.
    """
    return read_json(source_manifest_path(source), default={}) or {}


def save_source_manifest(source: str, data: dict) -> None:
    write_json(source_manifest_path(source), data)


def load_all_manifests() -> dict:
    """Merged read-only view of every source manifest."""
    out: dict = {}
    if RAW.exists():
        for d in sorted(p for p in RAW.iterdir() if p.is_dir()):
            m = read_json(d / "_manifest.json", default=None)
            if m is not None:
                out[d.name] = m
    return out


def safe_filename(title: str) -> str:
    """Wiki titles contain / : * ? " < > | which Windows forbids in filenames."""
    out = []
    for ch in title:
        out.append("_" if ch in '\\/:*?"<>|' else ch)
    name = "".join(out).strip(". ")
    # Windows also reserves these device names regardless of extension.
    if name.upper().split(".")[0] in {
        "CON", "PRN", "AUX", "NUL",
        *(f"COM{i}" for i in range(1, 10)),
        *(f"LPT{i}" for i in range(1, 10)),
    }:
        name = "_" + name
    # Leave headroom for the directory prefix and .json suffix.
    if len(name) > 120:
        name = name[:110] + "~" + sha256(title)[:8]
    return name or "_untitled"


def require_ok(condition: bool, msg: str) -> None:
    if not condition:
        log(f"FATAL: {msg}")
        sys.exit(1)
