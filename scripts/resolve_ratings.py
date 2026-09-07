"""Resolve XSkull's unit names to canonical unit IDs.

Resolution order, strongest evidence first:

  1. The alias table learned from the Miraheze links on his own unit cards.
     "Balrog" -> Lesser Demon Cat (Uber Rare Cat) comes straight from his page,
     so no guessing is involved.
  2. Exact wiki title match.
  3. Exact match against any form name of any unit (his names are usually the
     evolved-form name, e.g. "Baby Cats" is form 2 of Baby Cat).
  4. Normalised match, ignoring case, punctuation and the "(Uber Rare Cat)" suffix.

Anything still unresolved is written out for you to rule on rather than guessed at.

Output: parsed/ratings_resolved.json
"""

from __future__ import annotations

import json
import re
from collections import defaultdict

import yaml

from common import PARSED, USER, log, write_json, write_text

USER_ALIASES = USER / "aliases.yaml"
UNRESOLVED_DOC = USER / "unresolved_units.md"


def norm(s: str) -> str:
    s = (s or "").lower()
    s = re.sub(r"\((?:uber rare|super rare|legend rare|rare|special|normal)\s*cat\)", "", s)
    s = re.sub(r"[^a-z0-9]+", "", s)
    return s


def strip_suffix(title: str) -> str:
    return re.sub(r"\s*\([^)]*\)\s*$", "", title or "").strip()


def main() -> None:
    units = json.loads((PARSED / "units.json").read_text(encoding="utf-8"))
    wiki = json.loads((PARSED / "wiki_units.json").read_text(encoding="utf-8"))
    data = json.loads((PARSED / "ratings.json").read_text(encoding="utf-8"))

    by_wiki_title: dict[str, int] = {}
    for uid, w in wiki.items():
        t = w.get("wiki_title")
        if t:
            by_wiki_title[t] = int(uid)
            by_wiki_title.setdefault(norm(t), int(uid))
            by_wiki_title.setdefault(norm(strip_suffix(t)), int(uid))

    by_name: dict[str, set] = defaultdict(set)
    for uid, u in units.items():
        for nm in u.get("names_en") or []:
            if nm:
                by_name[norm(nm)].add(int(uid))
    # Wiki form names too - they sometimes differ from battlecatsinfo's.
    for uid, w in wiki.items():
        for f in (w.get("forms") or {}).values():
            nm = f.get("form_name")
            if nm:
                by_name[norm(nm)].add(int(uid))
        for nm in w.get("form_names_info") or []:
            if nm:
                by_name[norm(nm)].add(int(uid))

    alias = {k: v for k, v in (data.get("alias") or {}).items()}

    alias_norm = {norm(k): v for k, v in alias.items()}
    # Prefix indexes, used only when a prefix is unambiguous. XSkull drops the
    # "Cat" suffix ("Paladin" for Paladin Cat) and shortens names ("Phono" for
    # Phonoa), so a unique prefix is good evidence - a shared one is not.
    prefix_alias: dict[str, set] = defaultdict(set)
    for k, t in alias.items():
        prefix_alias[norm(k)].add(t)
    prefix_name: dict[str, set] = defaultdict(set)
    for key, uids in by_name.items():
        prefix_name[key].update(uids)

    def unique_prefix(needle: str, table: dict[str, set]):
        if len(needle) < 4:
            return None
        hits = {v for k, vs in table.items() if k.startswith(needle) for v in vs}
        return next(iter(hits)) if len(hits) == 1 else None

    # Your rulings in user/aliases.yaml win over everything derived.
    user_alias: dict[str, str] = {}
    page_alias: dict[str, dict[str, str]] = {}
    if USER_ALIASES.exists():
        raw = yaml.safe_load(USER_ALIASES.read_text(encoding="utf-8")) or {}
        # Index by both the literal lowercase key and its normalised form, so a
        # curly apostrophe on one page and a straight one on another still match
        # the same ruling ("Li’l Valk" vs "Li'l Valk").
        for k, v in (raw.get("aliases") or {}).items():
            user_alias[str(k).lower()] = str(v)
            user_alias.setdefault(norm(str(k)), str(v))
        for slug, m in (raw.get("page_aliases") or {}).items():
            scoped: dict[str, str] = {}
            for k, v in (m or {}).items():
                scoped[str(k).lower()] = str(v)
                scoped.setdefault(norm(str(k)), str(v))
            page_alias[str(slug)] = scoped
        log(f"[resolve] {len(user_alias)} aliases and "
            f"{sum(len(v) for v in page_alias.values())} page-scoped aliases from {USER_ALIASES}")

    def lookup_title(title: str) -> int | None:
        uid = by_wiki_title.get(title) or by_wiki_title.get(norm(title))
        if uid is not None:
            return uid
        hits = by_name.get(norm(title)) or set()
        return next(iter(hits)) if len(hits) == 1 else None

    def resolve(display_name: str, slug: str | None = None) -> tuple[int | None, str]:
        n = norm(display_name)

        # Page-scoped rulings first: the same name can mean different units on
        # different pages ("Archer" is the Uber on the Fate collab page and the
        # Rare on the gacha-rares page).
        if slug:
            scoped = page_alias.get(slug) or {}
            target = scoped.get(display_name.lower()) or scoped.get(n)
            if target:
                uid = int(target) if str(target).isdigit() else lookup_title(target)
                if uid is not None:
                    return uid, "user-alias-page"
                log(f"[resolve] WARNING: page alias {slug} {display_name!r} -> "
                    f"{target!r} matched nothing")

        override = user_alias.get(display_name.lower()) or user_alias.get(n)
        if override:
            if str(override).isdigit():
                return int(override), "user-alias"
            uid = by_wiki_title.get(override) or by_wiki_title.get(norm(override))
            if uid is not None:
                return uid, "user-alias"
            hits = by_name.get(norm(override)) or set()
            if len(hits) == 1:
                return next(iter(hits)), "user-alias"
            log(f"[resolve] WARNING: user alias {display_name!r} -> {override!r} matched nothing")

        t = alias.get(display_name.lower()) or alias_norm.get(n)
        if t:
            uid = by_wiki_title.get(t) or by_wiki_title.get(norm(t))
            if uid is not None:
                return uid, "alias-link"
        uid = by_wiki_title.get(display_name) or by_wiki_title.get(n)
        if uid is not None:
            return uid, "wiki-title"
        hits = by_name.get(n) or set()
        if len(hits) == 1:
            return next(iter(hits)), "form-name"
        if len(hits) > 1:
            return None, f"ambiguous({len(hits)})"

        # "Paladin" -> "Paladin Cat"
        for suffixed in (n + "cat", n + "cats"):
            t = alias_norm.get(suffixed)
            if t:
                uid = by_wiki_title.get(t) or by_wiki_title.get(norm(t))
                if uid is not None:
                    return uid, "alias-suffix"
            hits = by_name.get(suffixed) or set()
            if len(hits) == 1:
                return next(iter(hits)), "name-suffix"

        t = unique_prefix(n, prefix_alias)
        if t:
            uid = by_wiki_title.get(t) or by_wiki_title.get(norm(t))
            if uid is not None:
                return uid, "alias-prefix"
        uid = unique_prefix(n, prefix_name)
        if uid is not None:
            return uid, "name-prefix"
        return None, "unresolved"

    cache: dict[tuple[str, str | None], tuple[int | None, str]] = {}

    def resolve_cached(name: str, slug: str | None = None):
        key = (name, slug if slug in page_alias else None)
        if key not in cache:
            cache[key] = resolve(name, slug)
        return cache[key]

    for row in data["ratings"]:
        uid, how = resolve_cached(row["display_name"], row.get("banner_slug"))
        row["unit_id"] = uid
        row["resolved_by"] = how
    for row in data["changes"]:
        uid, how = resolve_cached(row["display_name"])
        row["unit_id"] = uid
        row["resolved_by"] = how
    for c in data["cards"]:
        uid, how = resolve_cached(c["display_name"], c.get("slug"))
        c["unit_id"] = uid
        c["resolved_by"] = how

    def stats(rows, label):
        ok = sum(1 for r in rows if r.get("unit_id") is not None)
        log(f"[resolve] {label}: {ok}/{len(rows)} resolved ({ok / max(len(rows), 1):.1%})")
        by_how = defaultdict(int)
        for r in rows:
            by_how[r["resolved_by"]] += 1
        for how, n in sorted(by_how.items(), key=lambda kv: -kv[1]):
            log(f"            {how:<16} {n}")
        return ok

    stats(data["ratings"], "ratings")
    stats(data["changes"], "changelog")
    stats(data["cards"], "unit cards")

    unresolved = sorted(
        {r["display_name"] for r in data["ratings"] + data["changes"] if r["unit_id"] is None}
    )
    # Where each unresolved name appears, so the ruling can be made in context.
    context: dict[str, set] = defaultdict(set)
    for r in data["ratings"]:
        if r["unit_id"] is None:
            context[r["display_name"]].add(f"{r['banner_slug']} @ {r['tier']}")
    for r in data["changes"]:
        if r["unit_id"] is None:
            context[r["display_name"]].add(f"changelog {r['changed_on']}")

    if unresolved:
        log(f"\n[resolve] {len(unresolved)} distinct names need a ruling from you "
            f"-> {UNRESOLVED_DOC}")
        for n in unresolved[:15]:
            log(f"            {n!r}")

    ambiguous = data.get("ambiguous_alias") or {}
    lines = [
        "# Units XSkull names that I could not match automatically",
        "",
        "Add each one to `user/aliases.yaml` under `aliases:` as",
        "`\"<XSkull name>\": \"<exact Miraheze page title>\"` (a bare unit ID also works).",
        "Your entries take priority over everything the pipeline derives.",
        "",
        "```yaml",
        "aliases:",
        '  "Nypmh": "Nymph (Uber Rare Cat)"   # example - his typo',
        "```",
        "",
        f"## Unresolved names ({len(unresolved)})",
        "",
    ]
    for n in unresolved:
        where = ", ".join(sorted(context[n])[:4])
        lines.append(f'- `"{n}"` - seen in: {where}')
    if ambiguous:
        lines += ["", f"## Ambiguous: one name, several pages ({len(ambiguous)})", ""]
        for k, v in sorted(ambiguous.items()):
            lines.append(f"- `\"{k}\"` - could be: {', '.join(v)}")
    write_text(UNRESOLVED_DOC, "\n".join(lines) + "\n")

    if not USER_ALIASES.exists():
        write_text(
            USER_ALIASES,
            "# Your rulings on unit names XSkull writes differently from the wiki.\n"
            "# Map his name -> the exact Miraheze page title (or a numeric unit ID).\n"
            "# These override everything the pipeline derives.\n"
            "# See user/unresolved_units.md for the current list.\n"
            "aliases: {}\n",
        )
        log(f"[resolve] created {USER_ALIASES} for your rulings")

    data["unresolved_names"] = unresolved
    write_json(PARSED / "ratings_resolved.json", data)
    log(f"[resolve] wrote {PARSED / 'ratings_resolved.json'}")


if __name__ == "__main__":
    main()
