---
name: battle-cats
description: Answer questions about The Battle Cats (units, stats, tier placements, counters, stage strategy, and whether an Ultra Form / True Form / Talent / Ultra Talent is worth buying) by querying the local database instead of recalling. Use whenever the conversation mentions Battle Cats units, ubers, catfruit, behemoth stones, talents, NP, tier lists, XSkull, gacha banners, or specific stages such as SoL, UL, ZL or Behemoth Culling.
---

# Battle Cats: query, do not recall

Both Battle Cats wikis block AI crawlers, so training data on this game is stale on unit
categories, tier placements and anything added recently. Query `db/bc.sqlite`. If the
database cannot answer, say so instead of filling the gap from memory.

`CLAUDE.md` in the project root has the full schema notes and the source table.

```powershell
.venv\Scripts\python.exe scripts\query.py "SELECT ..."
.venv\Scripts\python.exe scripts\query.py --schema
```

## Things that will produce a wrong answer if you miss them

`tier_rank` runs 1 (SSS) to 23 (F-). Lower is better. Order by `tier_rank`, not by the
`tier` text.

A unit has one rating per form state, not one rating. `variant` is
`base | true | ultra | ultra_talent`. It also has one per `scope`, `cumulative` and
`banner`. Filter `scope` or everything double-counts.

XSkull rates units at max level with everything unlocked and says so explicitly:
"Investment is NOT accounted for when ranking and evaluating units". His tiers are
ceilings. Whether reaching that ceiling is worth it needs his tier delta joined to real
costs and to what the user owns.

Timings are frames at 30 fps unless the column name ends in `_s`.

`dps_per_1k_cost`, `dps_x_range`, `bulk_per_1k_cost`, `cost_per_second` and `dpv` are
unreviewed guesses. Check `metric_doc.status` and flag it if an answer rests on one.

The wiki under-reports immunities. battlecatsinfo is authoritative for those.

## Investment questions

```sql
SELECT d.name_en, d.base_tier, d.variant_tier, d.tiers_gained,
       (SELECT group_concat(qty || 'x ' || item_name, ', ')
          FROM evolution_material m
         WHERE m.unit_id = d.unit_id AND m.to_form = 'ultra') AS cost
FROM investment_delta d
WHERE d.to_variant = 'ultra' AND d.scope = 'cumulative'
ORDER BY d.tiers_gained DESC;
```

Then narrow to what the user has. Read `user/inventory.yaml`, restrict to units with
`owned: true`, and note that `level` may be `implied` rather than stated. If the file is
empty, answer generally and say that it is general, pointing at
`python tools/inventory/serve.py`.

A unit the user owns with an unclaimed Ultra Form and a large `tiers_gained` is the shape
of a good recommendation. So is a cheap `evolution_material` list.

## Matchups and stages

`stage_roster` gives a stage's spawn list with stats already multiplied by that
stage's magnification. Enemy stats in the `enemy` table are unmagnified, so always go
through this view when discussing a specific stage.

```sql
SELECT enemy, mag_hp, hp_here, dps_here, range, traits, abilities
FROM stage_roster WHERE stage LIKE '%Door Opens%' ORDER BY hp_here DESC;
```

`my_trait_coverage` lists owned units by the trait they hit, using the best form the
user has unlocked. Use it for "what do I have for Relic stages".

`my_combos` reports `recorded_owned`, `unrecorded` and `known_missing` rather than
filtering. `user_unit` only covers the 207 rated units, so basic Cats are untracked
and a naive "all members owned" filter would wrongly rule out Cat Clan.
`known_missing = 0` is the signal that nothing rated is missing.

## Lineups and cat combos

For "build me a lineup" or "is this combo active", use `tools/lineup/check.py`.

```powershell
.venv\Scripts\python.exe tools\lineup\check.py --units 21,37,312,431:ultra --restriction 4crown --near
```

It encodes rules that are easy to get wrong from memory:

- Combos only count from **page 1**.
- A member counts at its form **or later**.
- Same-effect combos **add**.
- 4-crown deploys only Rare and Special cats, but any unit on page 1 still gives its combo.
- Saved sets, including the 4-crown SoL lineups, are in `lineups/`.

## How a unit is obtained

`unit_group` says which gacha banner an Uber or Legend is sold in, and which category a
non-Uber falls in (Advent Cats, Mythic Cats, Ancient Eggs, Gacha Rares and the rest of
XSkull's non-Uber menu). Use it for "is X an advent drop", "who else is in Dark Heroes"
or "list the Mythics" instead of recalling. A unit can sit in several groups.

```sql
SELECT g.name, u.unit_id, u.name_en, u.rarity
FROM unit_group g JOIN unit u USING (unit_id)
WHERE g.kind = 'banner' AND g.slug = 'dark-heroes';
```

## Strategy text

Stats describe what a unit does. The prose says whether it matters.

```sql
SELECT d.source, d.title, d.section,
       snippet(doc_fts, 2, '[', ']', ' ... ', 25) AS excerpt
FROM doc_fts JOIN doc d ON d.doc_id = doc_fts.rowid
WHERE doc_fts MATCH 'behemoth AND counter'
LIMIT 10;
```

`source` is `miraheze` for unit write-ups, `fandom` for stage guides including 4-crown
SoL and UL, `xskull` for per-unit verdicts and the methodology pages.

For "has this changed recently", query `rating_change`, which holds dated tier moves with
the reasoning XSkull wrote for each.

## Precedence

`user/corrections.md` and `user/aliases.yaml` outrank everything. Then battlecatsinfo for
numbers, Miraheze and Fandom for prose, XSkull for judgement.

Cite `unit_id` and the source URL. Name the source. If a unit's ratings are unresolved,
listed in `user/unresolved_units.md`, say so rather than guessing which unit was meant.
Mention the game version from `SELECT * FROM meta` when staleness could affect the answer.
