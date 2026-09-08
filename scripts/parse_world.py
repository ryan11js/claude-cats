"""Parse the rest of battlecatsinfo: enemies, cat combos, maps and stages.

Encoding notes taken from battlecatsinfo's own build code (js/stage.js):

  stage.id, stage.xp, stage.energy and map.id are base 36. Other numeric columns
  are base 10.

  stage.enemy_lines is pipe separated, one line per spawn group, each line comma
  separated. Field 0 is the enemy id in base 36. Field 7 is the stage
  magnification, also base 36, and may be "hp+atk" when the two differ.
  battlecatsinfo defaults that field to '2s', which is 100.

Enemies reuse the trait, ability and immunity bit layout already derived for cat
units, which is verifiable: Doge's trait mask is 256, and bit 8 is Traitless.

English names come from name_fandom where battlecatsinfo has it, otherwise from
the t*.tsv translation files. Those files are not column-consistent (some rows
are jp/tw/en/kr, others tw/jp/en/kr), so the English field is detected per row
rather than read from a fixed index.

Output: parsed/world.json
"""

from __future__ import annotations

import json
import re
from typing import Any

from common import PARSED, RAW, log, write_json

DATA = RAW / "bcinfo" / "data"
FPS = 30
DEFAULT_MAG = "2s"  # base 36 for 100


def read_tsv(name: str) -> tuple[list[str], list[list[str]]]:
    lines = (DATA / name).read_text(encoding="utf-8").splitlines()
    header = lines[0].split("\t")
    rows = []
    for ln in lines[1:]:
        cells = ln.split("\t")
        if len(cells) < len(header):
            cells += [""] * (len(header) - len(cells))
        rows.append(cells)
    return header, rows


def b36(value: str, default: int | None = None) -> int | None:
    v = (value or "").strip()
    if not v:
        return default
    try:
        return int(v, 36)
    except ValueError:
        return default


def b10(value: str, default: int | None = None) -> int | None:
    v = (value or "").strip()
    if not v:
        return default
    try:
        return int(v, 10)
    except ValueError:
        return default


_LETTER_RE = re.compile(r"[A-Za-z]")


def looks_english(s: str) -> bool:
    if not s or not _LETTER_RE.search(s):
        return False
    return sum(1 for c in s if ord(c) < 128) / len(s) > 0.8


def build_lexicon(*files: str) -> dict[str, str]:
    """Map any non-English field to the English field on the same row."""
    lex: dict[str, str] = {}
    for fn in files:
        if not (DATA / fn).exists():
            continue
        _, rows = read_tsv(fn)
        for r in rows:
            en = next((c.strip() for c in r if looks_english(c.strip())), None)
            if not en:
                continue
            for c in r:
                c = c.strip()
                if c and c != en:
                    lex.setdefault(c, en)
    return lex


def parse_ability_field(raw: str) -> dict[int, list[int]]:
    out: dict[int, list[int]] = {}
    for rec in (raw or "").split("|"):
        rec = rec.strip()
        if not rec:
            continue
        sep = "@" if "@" in rec else ("&" if "&" in rec else None)
        if sep is None:
            if rec.isdigit():
                out[int(rec)] = []
            continue
        head, _, tail = rec.partition(sep)
        if not head.strip().isdigit():
            continue
        out[int(head)] = [int(x) for x in tail.split("!") if x.strip().lstrip("-").isdigit()]
    return out


def load_names() -> tuple[dict, dict, dict]:
    mapping = json.loads((PARSED / "mappings.json").read_text(encoding="utf-8"))["mapping"]

    def pick(prefix: str) -> dict[int, str]:
        return {
            int(k.split(":")[1]): v["name"].split(":", 1)[1]
            for k, v in mapping.items()
            if k.startswith(prefix)
        }

    return pick("trait:"), pick("ability:"), pick("immune:")


def parse_enemies(trait_name, ability_name, immune_name, lex) -> dict:
    header, rows = read_tsv("enemy.tsv")
    col = {n: i for i, n in enumerate(header)}
    _, trows = read_tsv("tenemy.tsv")

    out: dict[str, Any] = {}
    from_fandom = from_translation = untranslated = 0
    for r in rows:
        eid = b10(r[col["id"]])
        if eid is None:
            continue

        def s(k: str) -> str:
            return (r[col[k]] or "").strip()

        def n(k: str, d: int = 0) -> int:
            return b10(s(k), d) or 0

        name_tw = s("name_tw")
        name_en = s("name_fandom")
        if name_en:
            from_fandom += 1
        else:
            # tenemy row index lines up with enemy id (the header is stripped by
            # read_tsv, so rows[0] is enemy 0).
            if eid < len(trows):
                name_en = next(
                    (c.strip() for c in trows[eid] if looks_english(c.strip())), ""
                )
            if not name_en:
                name_en = lex.get(name_tw, "")
            if name_en:
                from_translation += 1
            else:
                untranslated += 1

        atk_hits = [n("attack_power_1"), n("attack_power_2"), n("attack_power_3")]
        atk_hits = [a for a in atk_hits if a]
        atk_total = sum(atk_hits)
        freq = n("attack_frequency") or 1
        tmask, imask = n("trait"), n("immunity")
        abil = parse_ability_field(s("ability"))
        ld1, ld2 = b10(s("long_distance_1")), b10(s("long_distance_2"))

        abilities = [ability_name.get(a, f"ability_{a}") for a in sorted(abil)]
        if ld1 is not None:
            abilities.append(
                "Omni Strike" if min(ld1, ld1 + (ld2 or 0)) < 0 else "Long Distance"
            )
        if len(atk_hits) > 1:
            abilities.append("Multi-Hit")

        out[str(eid)] = {
            "enemy_id": eid,
            "name_en": name_en or None,
            "name_tw": name_tw or None,
            "name_jp": s("name_jp") or None,
            "hp": n("health_point"),
            "attack_power": atk_total,
            "attack_power_hits": atk_hits,
            "attack_frequency_f": freq,
            "attack_frequency_s": round(freq / FPS, 3),
            "foreswing_f": n("preswing_1"),
            "backswing_f": n("backswing"),
            "range": n("range"),
            "speed": n("speed"),
            "knockbacks": n("knockbacks"),
            "attack_type": "Area" if n("attack_type") == 1 else "Single",
            "money": n("earn"),
            "is_starred_alien": bool(s("star")),
            "traits": [trait_name[b] for b in range(24) if tmask >> b & 1 and b in trait_name],
            "trait_mask": tmask,
            "immunities": [
                immune_name[b] for b in range(12) if imask >> b & 1 and b in immune_name
            ],
            "abilities": abilities,
            "long_distance": None if ld1 is None else {"start": ld1, "range": ld2},
            "dps": round(FPS * atk_total / freq, 2) if freq else 0.0,
        }

    log(
        f"[world] {len(out)} enemies: {from_fandom} named from name_fandom, "
        f"{from_translation} from translation files, {untranslated} untranslated"
    )
    return out


# combos_scheme.levels is a fixed six-item list and the single characters do not
# appear in any of the translation files, so the English names are set here.
COMBO_LEVEL_EN = {
    "小": "Sm",
    "中": "M",
    "大": "L",
    "究極": "XL",
    "移除": "Remove",
    "賦予": "Grant",
}


def parse_combos(lex) -> list[dict]:
    header, rows = read_tsv("combos.tsv")
    col = {n: i for i, n in enumerate(header)}
    scheme = json.loads((DATA / "combos_scheme.json").read_text(encoding="utf-8"))
    eff_names = scheme.get("names", [])
    eff_values = scheme.get("values", [])
    levels = scheme.get("levels", [])
    reqs = scheme.get("requirements", {})

    combos: list[dict] = []
    for i, r in enumerate(rows):
        name_tw = (r[col["name"]] or "").strip()
        etype = b10((r[col["type"]] or "").strip(), -1)
        elevel = b10((r[col["level"]] or "").strip(), 0) or 0

        pairs = [x for x in (r[col["units"]] or "").strip().split(",") if x != ""]
        members = []
        for j in range(0, len(pairs) - 1, 2):
            uid, form = b10(pairs[j]), b10(pairs[j + 1])
            if uid is not None:
                members.append({"unit_id": uid, "form_idx": form or 0})

        eff_tw = eff_names[etype] if 0 <= etype < len(eff_names) else None
        vals = eff_values[etype] if 0 <= etype < len(eff_values) else []
        lvl_tw = levels[elevel] if 0 <= elevel < len(levels) else None

        combos.append(
            {
                "combo_id": i,
                "name_tw": name_tw or None,
                "name_en": lex.get(name_tw) or (name_tw if looks_english(name_tw) else None),
                "effect_tw": eff_tw,
                "effect_en": lex.get(eff_tw) if eff_tw else None,
                "level_tw": lvl_tw,
                "level_en": COMBO_LEVEL_EN.get(lvl_tw) or (lex.get(lvl_tw) if lvl_tw else None),
                "level_idx": elevel,
                "value": vals[elevel] if 0 <= elevel < len(vals) else None,
                "size": len(members),
                "members": members,
                "requirement_tw": reqs.get((r[col["requirement"]] or "").strip()),
            }
        )

    log(
        f"[world] {len(combos)} cat combos: "
        f"{sum(1 for c in combos if c['name_en'])} with an English name, "
        f"{sum(1 for c in combos if c['effect_en'])} with an English effect"
    )
    return combos


def parse_maps(lex) -> dict:
    header, rows = read_tsv("map.tsv")
    col = {n: i for i, n in enumerate(header)}
    out: dict[str, Any] = {}
    for r in rows:
        mid = b36((r[col["id"]] or "").strip())
        if mid is None:
            continue
        name_tw = (r[col["name_tw"]] or "").strip()
        out[str(mid)] = {
            "map_id": mid,
            "name_tw": name_tw or None,
            "name_en": lex.get(name_tw),
            "name_jp": (r[col["name_jp"]] or "").strip() or None,
            "stars": [x for x in (r[col["stars"]] or "").split(",") if x],
        }
    log(f"[world] {len(out)} maps, {sum(1 for m in out.values() if m['name_en'])} translated")
    return out


def parse_stages(lex) -> tuple[dict, list[dict]]:
    header, rows = read_tsv("stage.tsv")
    col = {n: i for i, n in enumerate(header)}
    stages: dict[str, Any] = {}
    spawns: list[dict] = []

    for r in rows:
        sid = b36((r[col["id"]] or "").strip())
        if sid is None:
            continue

        def s(k: str) -> str:
            return (r[col[k]] or "").strip()

        name_tw = s("name_tw")
        stages[str(sid)] = {
            "stage_id": sid,
            # The map is packed into the stage id; the last three digits are the
            # stage's index within its map.
            "map_id": sid // 1000,
            "stage_index": sid % 1000,
            "name_tw": name_tw or None,
            "name_en": lex.get(name_tw),
            "name_jp": s("name_jp") or None,
            "xp": b36(s("xp")),
            "energy": b36(s("energy")),
            "base_hp": b10(s("health")),
            "length": b10(s("len")),
            "difficulty": float(s("difficulty")) if s("difficulty") else None,
            "max_enemies": b10(s("max")),
            "background": b10(s("bg")),
        }

        for idx, line in enumerate(s("enemy_lines").split("|")):
            fields = line.split(",")
            if not fields or not fields[0]:
                continue
            eid = b36(fields[0])
            if eid is None:
                continue
            mag_raw = fields[7] if len(fields) > 7 and fields[7] else DEFAULT_MAG
            hp_raw, _, atk_raw = mag_raw.partition("+") if "+" in mag_raw else (
                mag_raw, "", mag_raw
            )
            spawns.append(
                {
                    "stage_id": sid,
                    "enemy_id": eid,
                    "line_index": idx,
                    "mag_hp": b36(hp_raw, 100),
                    "mag_atk": b36(atk_raw, 100),
                }
            )

    log(
        f"[world] {len(stages)} stages, "
        f"{sum(1 for x in stages.values() if x['name_en'])} translated, "
        f"{len(spawns)} enemy spawn rows"
    )
    return stages, spawns


def main() -> None:
    trait_name, ability_name, immune_name = load_names()
    lex = build_lexicon("tenemy.tsv", "tcombo.tsv", "tstage.tsv", "tterm.tsv", "titem.tsv")
    log(f"[world] translation lexicon: {len(lex)} entries")

    enemies = parse_enemies(trait_name, ability_name, immune_name, lex)
    combos = parse_combos(lex)
    maps = parse_maps(lex)
    stages, spawns = parse_stages(lex)

    write_json(
        PARSED / "world.json",
        {
            "enemies": enemies,
            "combos": combos,
            "maps": maps,
            "stages": stages,
            "stage_enemies": spawns,
        },
    )
    log(f"[world] wrote {PARSED / 'world.json'}")


if __name__ == "__main__":
    main()
