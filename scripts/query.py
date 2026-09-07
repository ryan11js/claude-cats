"""Run a SQL query against db/bc.sqlite and print an aligned table.

    python scripts/query.py "SELECT name_en, rarity FROM unit LIMIT 5"
    python scripts/query.py --file myquery.sql
    python scripts/query.py --schema
"""

from __future__ import annotations

import argparse
import sqlite3
import sys
from pathlib import Path

from common import DB


def render(rows: list[sqlite3.Row], max_width: int = 60) -> str:
    if not rows:
        return "(no rows)"
    cols = list(rows[0].keys())

    def cell(v) -> str:
        if v is None:
            return ""
        if isinstance(v, float):
            s = f"{v:,.2f}".rstrip("0").rstrip(".")
        elif isinstance(v, int):
            s = f"{v:,}"
        else:
            s = str(v).replace("\n", " ")
        return s if len(s) <= max_width else s[: max_width - 1] + "…"

    table = [cols] + [[cell(r[c]) for c in cols] for r in rows]
    widths = [max(len(row[i]) for row in table) for i in range(len(cols))]
    out = [
        " | ".join(h.ljust(widths[i]) for i, h in enumerate(table[0])),
        "-+-".join("-" * w for w in widths),
    ]
    for row in table[1:]:
        out.append(" | ".join(v.ljust(widths[i]) for i, v in enumerate(row)))
    out.append(f"({len(rows)} rows)")
    return "\n".join(out)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("sql", nargs="?", help="SQL to run")
    ap.add_argument("--file", type=Path, help="read SQL from a file")
    ap.add_argument("--schema", action="store_true", help="print the schema and exit")
    ap.add_argument("--db", type=Path, default=DB / "bc.sqlite")
    args = ap.parse_args()

    if not args.db.exists():
        print(f"No database at {args.db}. Run: python scripts/update.py", file=sys.stderr)
        sys.exit(1)

    con = sqlite3.connect(f"file:{args.db}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row

    if args.schema:
        for (sql,) in con.execute(
            "SELECT sql FROM sqlite_master WHERE sql IS NOT NULL ORDER BY type DESC, name"
        ):
            print(sql, ";\n", sep="")
        return

    sql = args.file.read_text(encoding="utf-8") if args.file else args.sql
    if not sql:
        ap.error("provide SQL, --file, or --schema")

    try:
        print(render(con.execute(sql).fetchall()))
    except sqlite3.Error as e:
        print(f"SQL error: {e}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
