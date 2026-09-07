"""A small, dependency-free wikitext parser.

Only what we actually need: pull templates out with their named parameters, split
a page into sections, and reduce markup to readable plain text. Written by hand
rather than pulled from a library because the pages we care about use nested
templates inside parameter values ({{AbilityIcon|Multi-Hit}} inside an Abilities
field), which naive regex splitting gets wrong.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field


@dataclass
class Template:
    name: str
    params: dict[str, str] = field(default_factory=dict)
    positional: list[str] = field(default_factory=list)
    start: int = 0
    end: int = 0

    def get(self, key: str, default: str = "") -> str:
        return self.params.get(key.lower().strip(), default)


def _split_top_level(body: str) -> list[str]:
    """Split on | that are not inside {{...}}, [[...]], <...> or a table."""
    parts, buf = [], []
    depth_brace = depth_brack = 0
    i, n = 0, len(body)
    while i < n:
        two = body[i : i + 2]
        if two == "{{":
            depth_brace += 1
            buf.append(two)
            i += 2
            continue
        if two == "}}":
            depth_brace -= 1
            buf.append(two)
            i += 2
            continue
        if two == "[[":
            depth_brack += 1
            buf.append(two)
            i += 2
            continue
        if two == "]]":
            depth_brack -= 1
            buf.append(two)
            i += 2
            continue
        # {| ... |} wikitables also contain pipes
        if two == "{|":
            depth_brace += 1
            buf.append(two)
            i += 2
            continue
        if two == "|}":
            depth_brace -= 1
            buf.append(two)
            i += 2
            continue
        ch = body[i]
        if ch == "|" and depth_brace <= 0 and depth_brack <= 0:
            parts.append("".join(buf))
            buf = []
            i += 1
            continue
        buf.append(ch)
        i += 1
    parts.append("".join(buf))
    return parts


def find_templates(text: str, name: str | None = None) -> list[Template]:
    """Find top-level templates. If name is given, match case-insensitively on a prefix.

    Prefix matching matters because the wiki versions its templates:
    'Cat Stats 1.2' should be findable by asking for 'Cat Stats'.
    """
    out: list[Template] = []
    i, n = 0, len(text)
    while i < n - 1:
        if text[i : i + 2] != "{{":
            i += 1
            continue
        depth, j = 1, i + 2
        while j < n - 1 and depth:
            two = text[j : j + 2]
            if two == "{{":
                depth += 1
                j += 2
            elif two == "}}":
                depth -= 1
                j += 2
            else:
                j += 1
        if depth:  # unbalanced; give up on this one
            i += 2
            continue
        inner = text[i + 2 : j - 2]
        chunks = _split_top_level(inner)
        tname = chunks[0].strip()
        if name is None or tname.lower().startswith(name.lower()):
            t = Template(name=tname, start=i, end=j)
            for c in chunks[1:]:
                if "=" in c:
                    k, _, v = c.partition("=")
                    t.params[k.strip().lower()] = v.strip()
                else:
                    t.positional.append(c.strip())
            out.append(t)
        i = j
    return out


HEADING_RE = re.compile(r"^(={2,6})\s*(.+?)\s*\1\s*$", re.MULTILINE)


def split_sections(text: str) -> list[dict]:
    """Split a page into [{level, title, body}] by == headings ==."""
    marks = list(HEADING_RE.finditer(text))
    out: list[dict] = []
    if not marks:
        return [{"level": 0, "title": "", "body": text.strip()}]
    if marks[0].start() > 0:
        out.append({"level": 0, "title": "", "body": text[: marks[0].start()].strip()})
    for idx, m in enumerate(marks):
        end = marks[idx + 1].start() if idx + 1 < len(marks) else len(text)
        title = re.sub(r"'''?", "", m.group(2)).strip()
        out.append(
            {
                "level": len(m.group(1)),
                "title": title,
                "body": text[m.end() : end].strip(),
            }
        )
    return out


_REF = re.compile(r"<ref[^>]*>.*?</ref>|<ref[^>]*/>", re.DOTALL | re.IGNORECASE)
_COMMENT = re.compile(r"<!--.*?-->", re.DOTALL)
_FILE_LINK = re.compile(r"\[\[(?:File|Image):[^\]]*\]\]", re.IGNORECASE)
_TAG = re.compile(r"<[^>]+>")


def to_plain(text: str, keep_links: bool = False) -> str:
    """Reduce wikitext to readable prose. Not lossless - meant for the prose corpus."""
    t = _COMMENT.sub("", text)
    t = _REF.sub("", t)
    t = _FILE_LINK.sub("", t)

    # Drop templates, innermost first, so nested ones disappear cleanly.
    prev = None
    while prev != t:
        prev = t
        t = re.sub(r"\{\{[^{}]*\}\}", "", t)

    # [[Target|Label]] -> Label ; [[Target]] -> Target
    def _link(m: re.Match) -> str:
        inner = m.group(1)
        target, _, label = inner.partition("|")
        shown = (label or target).strip()
        return f"[{shown}]({target.strip()})" if keep_links else shown

    t = re.sub(r"\[\[([^\[\]]+)\]\]", _link, t)
    t = re.sub(r"\[(?:https?://\S+)\s+([^\]]+)\]", r"\1", t)
    t = _TAG.sub("", t)
    t = re.sub(r"'''''(.+?)'''''", r"\1", t)
    t = re.sub(r"'''(.+?)'''", r"\1", t)
    t = re.sub(r"''(.+?)''", r"\1", t)
    t = t.replace("&nbsp;", " ").replace("&amp;", "&").replace("&quot;", '"')
    t = re.sub(r"[ \t]+", " ", t)
    t = re.sub(r"\n{3,}", "\n\n", t)
    return t.strip()


def strip_markup(value: str) -> str:
    """Clean a single template parameter value down to plain text."""
    return to_plain(value)


def parse_number(value: str) -> int | None:
    """First integer in a value, tolerating commas and stray markup."""
    if value is None:
        return None
    m = re.search(r"-?[\d,]+", str(value).replace(" ", " "))
    if not m:
        return None
    try:
        return int(m.group(0).replace(",", ""))
    except ValueError:
        return None
