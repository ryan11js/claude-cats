"""Derive English names for battlecatsinfo's trait / ability / immunity codes.

battlecatsinfo stores these as numeric codes named only in Traditional Chinese.
The Miraheze wiki names the same things in English as free text. Rather than
hand-guess the mapping (and quietly mislabel something), we derive it: for every
code, collect the set of (unit, form) rows carrying it, and find the English label
whose own set of rows matches. Agreement between two independently maintained
sources is the evidence.

Encodings decoded from the data (see scratch analysis of catstat.tsv):
  trait      integer bitmask
  immunity   integer bitmask, indexes units_scheme.json "immunes"
  ability    pipe-separated records "<id>@<p>!<p>..." or "<id>&<p>!..."
             e.g. "30@30|13@100!2" = ability 30 at 30, ability 13 at 100 with param 2
  long_distance_1/2  present => Long Distance; negative ld2 => Omni Strike

Output: parsed/mappings.json
"""

from __future__ import annotations

import json
import re
from collections import defaultdict

from common import PARSED, RAW, log, write_json

DATA = RAW / "bcinfo" / "data"
FORM_ORDER = ["normal", "evolved", "true", "ultra"]

ABILITY_RE = re.compile(r"^(\d+)\s*[@&]\s*(.*)$")


def read_tsv(name: str) -> tuple[list[str], list[list[str]]]:
    lines = (DATA / name).read_text(encoding="utf-8").splitlines()
    return lines[0].split("\t"), [ln.split("\t") for ln in lines[1:]]


def parse_ability_field(raw: str) -> dict[int, list[int]]:
    """'30@30|13@100!2' -> {30: [30], 13: [100, 2]}"""
    out: dict[int, list[int]] = {}
    for rec in (raw or "").split("|"):
        rec = rec.strip()
        if not rec:
            continue
        m = ABILITY_RE.match(rec)
        if not m:
            if rec.isdigit():
                out[int(rec)] = []
            continue
        aid = int(m.group(1))
        params = [int(x) for x in m.group(2).split("!") if x.strip().lstrip("-").isdigit()]
        out[aid] = params
    return out


def load_bcinfo_forms() -> dict[tuple[int, str], dict]:
    header, rows = read_tsv("catstat.tsv")
    col = {n: i for i, n in enumerate(header)}
    per_unit: dict[int, list[list[str]]] = defaultdict(list)
    for r in rows:
        if len(r) <= col["ability"]:
            r = r + [""] * (len(header) - len(r))
        per_unit[int(r[col["id"]])].append(r)

    out: dict[tuple[int, str], dict] = {}
    for uid, frows in per_unit.items():
        for idx, r in enumerate(frows[: len(FORM_ORDER)]):
            def s(k: str) -> str:
                return (r[col[k]] or "").strip()

            def n(k: str) -> int:
                try:
                    return int(s(k) or 0)
                except ValueError:
                    return 0

            ld1, ld2 = s("long_distance_1"), s("long_distance_2")
            out[(uid, FORM_ORDER[idx])] = {
                "trait": n("trait"),
                "immunity": n("immunity"),
                "abilities": parse_ability_field(s("ability")),
                "ld1": int(ld1) if ld1.lstrip("-").isdigit() else None,
                "ld2": int(ld2) if ld2.lstrip("-").isdigit() else None,
            }
    return out


def features_for(row: dict) -> set[str]:
    """Every discrete, nameable property of one (unit, form) row."""
    f: set[str] = set()
    for b in range(24):
        if row["trait"] >> b & 1:
            f.add(f"trait:{b}")
    for b in range(12):
        if row["immunity"] >> b & 1:
            f.add(f"immune:{b}")
    for aid in row["abilities"]:
        f.add(f"ability:{aid}")
    if row["ld1"] is not None:
        f.add("ld:any")
        # The attack band runs from ld1 to ld1+ld2. If any part of it falls
        # behind the unit, that is Omni Strike rather than plain Long Distance.
        if min(row["ld1"], row["ld1"] + (row["ld2"] or 0)) < 0:
            f.add("ld:omni")
        else:
            f.add("ld:long")
    return f


def align(feature_rows: dict[str, set], label_rows: dict[str, set]) -> dict:
    """Greedy matching scored by containment rather than Jaccard.

    Jaccard punishes a correct mapping when one source is simply more complete
    than the other - which is exactly the situation here (battlecatsinfo tracks
    immunities the wiki has not written up yet). Containment measures whether one
    set is a subset of the other, so a correct-but-asymmetric mapping scores high
    and the asymmetry is reported separately as a data-quality signal.
    """
    pairs = []
    for feat, fr in feature_rows.items():
        for lab, lr in label_rows.items():
            inter = len(fr & lr)
            if not inter:
                continue
            # How much of the smaller set is explained by the larger one.
            containment = inter / min(len(fr), len(lr))
            jac = inter / len(fr | lr)
            pairs.append((containment, jac, feat, lab))
    pairs.sort(reverse=True)

    used_f: set[str] = set()
    used_l: set[str] = set()
    out: dict[str, dict] = {}
    for containment, jac, feat, lab in pairs:
        if feat in used_f or lab in used_l or containment < 0.9:
            continue
        used_f.add(feat)
        used_l.add(lab)
        fr, lr = feature_rows[feat], label_rows[lab]
        out[feat] = {
            "name": lab,
            "containment": round(containment, 4),
            "jaccard": round(jac, 4),
            "bcinfo_rows": len(fr),
            "wiki_rows": len(lr),
            "bcinfo_only": len(fr - lr),
            "wiki_only": len(lr - fr),
            "confident": containment >= 0.95,
        }
    return out


def main() -> None:
    wiki = json.loads((PARSED / "wiki_units.json").read_text(encoding="utf-8"))
    bc = load_bcinfo_forms()
    log(f"[derive] bcinfo {len(bc)} (unit,form) rows | wiki {len(wiki)} units")

    feature_rows: dict[str, set] = defaultdict(set)
    label_rows: dict[str, set] = defaultdict(set)
    overlap = 0

    for uid_s, u in wiki.items():
        uid = int(uid_s)
        for form, fd in u.get("forms", {}).items():
            key = (uid, form)
            row = bc.get(key)
            if row is None:
                continue
            overlap += 1
            for feat in features_for(row):
                feature_rows[feat].add(key)
            for t in fd.get("targets", []):
                if t:
                    label_rows[f"target:{t}"].add(key)
            for a in fd.get("abilities", []):
                if a:
                    label_rows[f"ability:{a}"].add(key)

    log(f"[derive] {overlap} rows present in BOTH sources")
    log(f"[derive] {len(feature_rows)} bcinfo features | {len(label_rows)} wiki labels")

    mapping = align(feature_rows, label_rows)

    groups = {"trait": [], "immune": [], "ability": [], "ld": []}
    for feat, info in mapping.items():
        groups[feat.split(":")[0]].append((feat, info))

    for gname in ["trait", "immune", "ld", "ability"]:
        items = sorted(groups[gname], key=lambda kv: (not kv[1]["confident"], kv[0]))
        conf = sum(1 for _, i in items if i["confident"])
        log(f"\n[derive] {gname.upper()}: {conf}/{len(items)} confident")
        for feat, info in items:
            flag = "OK" if info["confident"] else "??"
            gap = ""
            if info["bcinfo_only"]:
                gap += f"  +{info['bcinfo_only']} bcinfo-only"
            if info["wiki_only"]:
                gap += f"  +{info['wiki_only']} wiki-only"
            log(
                f"  {flag} {feat:<14} -> {info['name'].split(':', 1)[1]:<26} "
                f"cont={info['containment']:.3f} j={info['jaccard']:.3f}{gap}"
            )

    unmatched_f = sorted(set(feature_rows) - set(mapping))
    unmatched_l = sorted(set(label_rows) - {i["name"] for i in mapping.values()})
    log(f"\n[derive] unmatched bcinfo features ({len(unmatched_f)}): {unmatched_f[:20]}")
    log(f"[derive] unmatched wiki labels ({len(unmatched_l)}): {[x.split(':',1)[1] for x in unmatched_l[:20]]}")

    write_json(
        PARSED / "mappings.json",
        {
            "mapping": mapping,
            "rows_compared": overlap,
            "unmatched_bcinfo_features": unmatched_f,
            "unmatched_wiki_labels": unmatched_l,
            "note": (
                "Derived by aligning battlecatsinfo numeric codes with Miraheze English "
                "text across every (unit, form) row present in both. jaccard=1.0 means "
                "the two independently maintained sources agree exactly."
            ),
        },
    )
    log(f"\n[derive] wrote {PARSED / 'mappings.json'}")


if __name__ == "__main__":
    main()
