# Claude Cats

A local SQLite database of Battle Cats unit data, tier ratings and strategy text, plus
the scrapers that build it. Point an LLM at it and you get answers computed from real
game data instead of recalled from training.

Current build: 876 units, 2,163 forms, 1,054 talents, 788 enemies, 6,292 stages with
62,194 enemy spawns, 263 cat combos, 805 tier ratings, 200 dated tier changes and
10,078 prose sections. Game version 15.6 (JP) / 15.5 (TW).

## Why

`battlecats.miraheze.org` and `battle-cats.fandom.com` both block AI crawlers, so models
answer Battle Cats questions from stale training data. Units get put in the wrong
category, tier placements are years out of date, and Ultra Forms added after the cutoff
don't exist as far as the model is concerned.

The blocks turn out to be aimed at crawler user agents and datacenter IP ranges, not at
the sites in general. Requests from a normal desktop get HTTP 200 from every source here.
The same requests from Anthropic's servers get 403 (Miraheze) and 402 (Fandom). So the
scrapers run locally and need no proxy, no Cloudflare solver and no headless browser.

## Setup

Needs Python 3.10 or newer, and git.

```powershell
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
.venv\Scripts\python.exe scripts\update.py
```

The first run clones battlecatsinfo and pulls about 16,700 wiki articles. Expect 8 to 10
minutes. After that `update.py` is incremental and takes roughly 30 seconds, because the
wikis are diffed by revision ID and the tier list by content hash.

```powershell
.venv\Scripts\python.exe scripts\query.py "SELECT name_en, rarity FROM unit LIMIT 5"
.venv\Scripts\python.exe scripts\query.py --schema
python tools\inventory\serve.py
.venv\Scripts\python.exe tools	ierlist\serve.py
```

## Sources

| Source | Used for | License |
|---|---|---|
| [battlecatsinfo](https://github.com/battlecatsinfo/battlecatsinfo.github.io) | every number: per-form stats, talents, evolution material costs, level and XP curves | MIT |
| [Miraheze wiki](https://battlecats.miraheze.org) | unit strategy text, 8,801 articles | CC BY-SA 4.0 |
| [Fandom wiki](https://battle-cats.fandom.com) | stage guides, 5,846 sections and 690k words, including 4-crown SoL and UL | CC BY-SA |
| [battlecatstierlist.com](https://www.battlecatstierlist.com/) | tier ratings, 25 methodology pages, dated changelog | XSkull, all rights reserved |

Fandom's article HTML sits behind a Cloudflare managed challenge but its `api.php` does
not, so that wiki is read through the API only.

Miraheze is the live wiki. It has 8,801 articles and 335 active editors against Fandom's
7,939 and 58, which is why unit write-ups come from Miraheze and only stage guides come
from Fandom.

## Why tier deltas are the useful part

XSkull's methodology page says outright that "Investment is NOT accounted for when
ranking and evaluating units". Everything on his site is rated at max level with all
forms and talents unlocked. His tiers are ceilings.

He does rate each form state separately, though:

```
Windy            B
Windy (UF)       S
```

That gap is a measurement of what the Ultra Form is worth. Join it to the real catfruit
cost from battlecatsinfo and to what you actually own, and you can answer a question none
of the three sources answers alone.

```powershell
.venv\Scripts\python.exe scripts\query.py "SELECT name_en, base_tier, variant_tier, tiers_gained FROM investment_delta WHERE to_variant='ultra' AND scope='cumulative' ORDER BY tiers_gained DESC LIMIT 5"
```

```
name_en           | base | with_uf | gain
------------------+------+---------+-----
Cat Clan Heroes   | D-   | S+      | 14
Mighty Kat-A-Pult | E    | S-      | 14
Mizli             | D    | S+      | 13
Dioramos          | C    | SS      | 11
Thundia           | C-   | S+      | 11
```

Ratings are keyed by `(unit_id, variant, scope, banner_slug)`. Filter on `scope`, or a
unit rated on both the cumulative list and its banner page will appear twice.

## Layout

```
raw/        fetched bytes, one manifest per source for incremental updates
parsed/     normalised JSON, including the derived ID-to-name tables
db/         bc.sqlite, with FTS5 over all prose
user/       your inventory, corrections and alias rulings; these override the sources
scripts/    fetch_* then parse_*/derive_* then load_db then verify, driven by update.py
tools/      the inventory checklist and the tier list maker (both local web UIs)
tier_lists/ one folder per tier list: tierlist.json, the rendered PNG, descriptions.md
```

`raw/`, `parsed/` and `db/` are gitignored. The repository holds the pipeline, not the
scraped content, partly for size and mostly because republishing XSkull's write-ups is
not something to do without asking him.

## ID-to-name tables are derived, not translated by hand

battlecatsinfo stores traits, abilities, immunities, items and talents as integer codes,
and names them only in Traditional Chinese. Rather than translate them and hope, each code
was matched against the wiki's English text across every row present in both sources.
A pairing was only accepted when a second field corroborated it: item quantities for
evolution materials, NP costs for talents.

| Codes | Result |
|---|---|
| 10 traits | exact agreement on all 2,140 shared rows |
| 38 abilities | exact agreement |
| 11 immunities | full containment, wiki is a strict subset |
| 30 evolution items | 28 at 100%, 2 at 98% |
| 61 talent types | 48 from wiki alignment, 13 from pattern translation |

Scores per entry are in `parsed/mappings.json`, `parsed/items.json` and
`parsed/talents.json`.

Two findings fell out of this. Trait bit 2 is Dark, not Black, which is what a hand
translation would probably have guessed. And the wiki omits about 490 immunity entries
that battlecatsinfo has, with no case anywhere of the wiki listing one battlecatsinfo
lacks, so the wiki is incomplete there rather than in conflict.

`titem.tsv` also turned out to be unusable as an item lookup above the catfruit range:
its row order matches item IDs for IDs 30 to 44 and diverges after that. The Behemoth
Stone and Gem names in the database come from the quantity alignment instead.

The translation files are not column-consistent either. `tcombo.tsv` has Traditional
Chinese in column 0 for its first 27 rows and Japanese in column 0 after that, despite
a `jp tw en kr` header. So the English field is detected per row by checking which one
is mostly ASCII, rather than read from a fixed index.

Stage data is partly base 36. `stage.id`, `stage.xp`, `stage.energy` and `map.id` are
base 36 while the other numeric columns are base 10, and `enemy_lines` holds the enemy
id in base 36 with the stage magnification in field 7, sometimes as `hp+atk`. All of
that is taken from battlecatsinfo's `js/stage.js` rather than inferred.

## Verification

`scripts/verify.py` runs after every load and blocks the database swap on failure. It
checks row-count floors, orphaned joins, duplicate keys, impossible stat values, that
FTS5 matches the `doc` table, and that at least 90% of tier ratings resolve to a unit.
Cross-source disagreements are reported as warnings rather than failures, since those are
usually a finding about a source rather than a bug in the pipeline.

Running `update.py` twice in a row should fetch almost nothing the second time and change
no row counts.

## What still needs a human

- `user/inventory.yaml`, filled in by `python tools/inventory/serve.py`. Without it,
  investment advice can only be generic.
- `user/corrections.md`. The comparison metrics `dps_per_1k_cost`, `dps_x_range`,
  `bulk_per_1k_cost`, `cost_per_second` and `dpv` are guesses, flagged
  `heuristic-needs-review` in the `metric_doc` table. `dps`, `bulk`, the level
  multiplier and the XP curves are ported from battlecatsinfo's own JavaScript and are
  not guesses.
- `user/aliases.yaml`. XSkull uses short names ("Balrog" for Lesser Demon Cat) and
  occasional typos ("Nypmh"). 96.5% resolve automatically from the Miraheze links on his
  unit cards; the rest are listed in `user/unresolved_units.md` and currently all
  resolved by hand.

## Not affiliated with PONOS

The Battle Cats is PONOS's game. This is a personal research tool, kept local, with a
source URL recorded per row.
