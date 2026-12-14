# Claude Cats

Local Battle Cats database. The wikis block AI crawlers, so anything recalled from
training data about this game is likely wrong: units in the wrong category, tier
placements years stale, recent Ultra Forms missing entirely.

**Query `db/bc.sqlite` before answering. Do not answer from memory.**

## Running a query

```powershell
.venv\Scripts\python.exe scripts\query.py "SELECT ..."
.venv\Scripts\python.exe scripts\query.py --schema
```

Rebuild (incremental, about 30 seconds when nothing upstream changed):

```powershell
.venv\Scripts\python.exe scripts\update.py
.venv\Scripts\python.exe scripts\update.py --no-fetch
```

## Which source owns which fact

| Data | Source | Why that one |
|---|---|---|
| stats, talents, evolution costs, level and XP curves | battlecatsinfo (MIT), v15.6 | actual game data, not transcribed by hand |
| unit strategy text | Miraheze (CC BY-SA 4.0) | live wiki, 335 active editors |
| stage guides, 4-crown SoL and UL | Fandom (CC BY-SA), API only | retains stage-level strategy Miraheze lacks |
| tier ratings and methodology | battlecatstierlist.com (XSkull) | the analysis layer |
| what the user owns | `user/inventory.yaml` | makes answers specific to their account |

Anything in `user/` beats every source. If `user/corrections.md` or `user/aliases.yaml`
disagrees with the database, the user is right. Say that you are using their value.

## Two things that change how you query

**A unit has several ratings, not one.** `rating` is keyed by
`(unit_id, variant, scope, banner_slug)`, with `variant` in
`base | true | ultra | ultra_talent`. Windy is B as base and S with the Ultra Form. Also
filter `scope`: `cumulative` is the cross-banner list, `banner` is the per-gacha-set page,
and a unit appears in both.

**XSkull excludes investment cost on purpose.** From his methodology: "Investment is NOT
accounted for when ranking and evaluating units". Everything is judged at max level with
all forms and talents, anchored on content from Uncanny Legends upward, with a stated bias
toward offence. So his tiers say how high a unit can get, not whether getting it there is
worth doing. For that, join his tier delta to `evolution_material` for the cost and to
`user/inventory.yaml` for the starting point.

The `investment_delta` view already computes `tiers_gained` between a unit's `base` row
and its `ultra` or `ultra_talent` row. Filter it by `scope`.

## Schema notes

- `unit`, one row per unit. `has_true_form`, `has_ultra_form`, `has_talents` and
  `has_ultra_talent` are precomputed.
- `unit_form`, one row per (unit, form). Timings are **frames at 30 fps**; columns ending
  `_s` are seconds. `icon_path` is the form's icon (`u/{id}/{form_idx}`, or
  `s/{egg}/{form_idx}` for Ancient Egg forms).
- `unit_group`: how a unit is obtained. `kind='category'` for non-Ubers, using XSkull's
  non-Uber menu (Normal, Crazed, Li'l, Brainwashed, Mythic, Purchasable Specials, Gacha
  Rares, Gacha Super Rares, Advent Cats, Ancient Eggs) plus extras. `kind='banner'` for
  Ubers and Legends: the gacha set. Merged from XSkull's pages, battlecatsinfo's gacha
  data and Miraheze tags; `source` says which agreed. A unit can be in several.
- `unit_form_trait`, `unit_form_ability`, `unit_form_immunity`: normalised, so "everything
  that slows Aliens" is a single join.
- `talent`, per unit and slot, with `kind` and `np_cost_total`.
- `evolution` and `evolution_material`: XP plus exact catfruit and Behemoth Stone counts
  for `to_form` in (`true`, `ultra`). This is the cost side of any investment question.
- `rating` and `rating_change`. `tier_rank` runs 1 (SSS) to 23 (F-), so **lower is
  better**. Order by `tier_rank`, never by the `tier` string. `page_order` is the
  position on XSkull's page. `rating_change` has dated moves with XSkull's written
  reasoning.
- `doc` plus `doc_fts`, 10,141 prose sections:

```sql
SELECT d.source, d.title, d.section,
       snippet(doc_fts, 2, '[', ']', ' ... ', 20) AS excerpt
FROM doc_fts JOIN doc d ON d.doc_id = doc_fts.rowid
WHERE doc_fts MATCH 'ultra form AND behemoth' LIMIT 10;
```

- `enemy`, 788 rows, with `enemy_trait`, `enemy_ability` and `enemy_immunity`
  normalised the same way as the unit tables. `dps` is at magnification 100.
- `map` (1,287) and `stage` (6,292). battlecatsinfo packs the map into the stage id,
  so `stage_id / 1000` is the map and `stage_id % 1000` is the index within it.
- `stage_enemy`, 62,194 rows, one per spawn group, with `mag_hp` and `mag_atk` as
  percentages. **Enemy stats in the `enemy` table are unmagnified.** A stage can list
  the same enemy several times at different magnifications, which is why `line_index`
  is part of the key.
- `cat_combo` (263) and `cat_combo_member`. `value` is the size of the effect at that
  combo's `level_en` (Sm / M / L / XL, or Remove / Grant).
- `metric_doc` explains every derived metric and whether it is trustworthy. Check it
  before relying on one.

## Views

- `investment_delta`, tiers gained from base to an invested variant. Filter `scope`.
- `my_next_investment`, steps still available on owned units, with cost in the right
  currency per step: catfruit and XP for a form, NP for talents.
- `my_talents`, every talent on an owned unit with its NP cost and effect text.
- `my_np_outstanding`, NP still to spend per owned unit, split by talent kind.
- `my_trait_coverage`, owned units by the trait they target, using the best form the
  user has actually unlocked.
- `my_combos`, combos with counts rather than a filter. See the caveat below.
- `stage_roster`, a stage's spawn list with names and stats already multiplied by that
  stage's magnification.

**`user_unit` covers only the 207 units XSkull rates on his cumulative list.** Normal,
story and most Special units are absent from it even though the user almost certainly
owns them. So the absence of a row does not mean "not owned" for those. `my_combos`
handles this by reporting `recorded_owned`, `unrecorded` and `known_missing` instead of
filtering; `known_missing = 0` means nothing rated is missing, which is the useful
signal. Do not tell the user they cannot field a combo made of basic Cats.

## Derived metrics

Ported from battlecatsinfo's own JavaScript in `raw/bcinfo/logic/`, so they match what
the game and that site show: `dps`, `dps_at_max`, `level_multiplier`, `bulk`, `burst`.

Guesses awaiting the user's review, marked `heuristic-needs-review` in `metric_doc`:
`dps_per_1k_cost`, `dps_x_range`, `bulk_per_1k_cost`, `cost_per_second`, `dpv`. Say so
when an answer leans on one.

## Do not re-guess the name mappings

Trait, ability, immunity, item and talent names were derived by aligning battlecatsinfo's
integer codes against the wiki's English text, accepting a pairing only when quantities or
NP costs agreed. Results and per-entry scores are in `parsed/mappings.json`,
`parsed/items.json` and `parsed/talents.json`. Traits and abilities matched exactly across
all 2,140 shared rows.

If one looks wrong, check its agreement score and raise it with the user rather than
editing from memory.

Expected and already understood: the wiki under-reports immunities by roughly 490 entries.
battlecatsinfo is correct there.

## Reading `user/inventory.yaml`

Flags: `owned`, `true_form`, `ultra_form`, `talents`, `ultra_talents`, `boosted`. Units
the user does not own are absent from the file.

`level` comes with `level_source`:

- `implied`, derived from the flags by the user's convention: owned 30, boosted 50,
  ultra_form 60, highest applicable winning. Treat it as an assumption.
- `explicit`, typed by hand. Prefer it over any inference.

`boosted` is relative to what a unit can receive, not a fixed level. The user's
definition is in `user/corrections.md`. A boosted unit with no Ultra Form is finished. A
boosted unit with an unclaimed Ultra Form is not, and that gap is worth pointing out.

## Tier lists

The user is building their own tier lists, in XSkull's visual format but judged on
content he underweights (4-crown SoL, starred UL, particular advents). The maker is
`tools/tierlist/serve.py`, and each list lives in `tier_lists/<name>/`
(`tierlist.json` is the source; `render.py` writes the PNG and `descriptions.md`).
`tier_lists/README.md` has the conventions: tags `(UF)`, `(UT)`, `(TL)`, `(T)`, dimming,
and how to write descriptions. When drafting descriptions for the user, follow those
conventions and draw on the database, not memory.

## Lineups

The lineup builder is `tools/lineup/serve.py`. Sets live in `lineups/<name>/lineups.json`,
and `lineups/README.md` has the research behind them. Evaluate a lineup with
`tools/lineup/check.py` (or `engine.evaluate`) rather than reasoning about combos by
hand. It applies these rules:

- Combos read **page 1 (slots 1–5) only**. A member on page 2 does nothing.
- A combo member counts at `cat_combo_member.form_idx` **or any later form**.
- Same-effect combos add together.
- On 4-crown only Rare and Special cats deploy. Any other rarity can still sit on page 1 for
  its combo.
- `unit_form.cost` is the Chapter 1 price. The Organize screen and SoL charge 1.5×, less any
  Cost Down talent.
- The Nyanko Ranger combos (ids 249–253, 255) only buff Nyanko Rangers.

`my_combos` ignores both form and row, so use it for ownership, not for "is this combo live".

To plan a lineup for a stage, run `tools/lineup/plan.py "<stage>"` (`--crown`, `--ubers`)
rather than picking units by hand. For what a combo is worth, use `tools/lineup/combos.py`
(it reads your tier overrides in `lineups/_combo_tiers.json`). Both are heuristic, and
their weights are named constants at the top of each file.

Combo sizes are not one scale. Attack and Speed go 10/15/20/30%, Defense and every ability
boost 10/20/30/50%. Research is a flat cut off every recharge: 0.88 s per 10 points, down to
the 2 s floor. So its worth depends on the lineup: large on 4–10 s units, near zero on Ubers
or meatshields already at 2 s. The combo tier list never penalises Ubers, limited units or
ownership. `lineups/README.md` ("Meta combos") has the tables and the source.

## Answering

Cite `unit_id` and the source URL, and name which source a claim came from. Read
`user/inventory.yaml` before giving investment advice; if it is empty, say the answer is
generic and mention `python tools/inventory/serve.py`. Bring up `rating_change` when
recency is part of the question. Check `SELECT * FROM meta` and mention the game version
when staleness could matter: `tierlist_game_version` drifting from `game_version_jp` is
the signal.
