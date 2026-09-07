# Corrections

Anything in this file outranks every source: battlecatsinfo, both wikis, and XSkull.
Claude is instructed to prefer what is written here and to say when it is doing so.

Use it for a stale wiki page, a tier that does not match your experience, a unit filed
under the wrong category, or a metric that does not measure what the pipeline assumes.

Free-form. One item per bullet, and name the unit so it can be grepped.

## Unit corrections

<!-- e.g.
- Windy (unit 75): DB shows S with UF from the cumulative list, but on Floating-heavy
  ZL stages she is closer to A-. Reason: ...
-->

## Metric corrections

The comparison metrics in `unit_form` are first drafts. They are marked
`heuristic-needs-review` in the `metric_doc` table so answers can flag them.

| Metric | Formula | Open question |
|---|---|---|
| `dps_per_1k_cost` | `dps_at_max / cost * 1000` | Is raw cost the right denominator, or should it be weighted by recharge? |
| `dps_x_range` | `dps_at_max * range` | Does multiplying by range overrate long-range backliners? |
| `bulk_per_1k_cost` | `bulk / cost * 1000` | Is `hp / kb`, XSkull's "Bulk", the right survivability base? |
| `cost_per_second` | `cost / recharge_s` | Useful for spam pressure, or misleading? |
| `dpv` | `dps_at_max / recharge_s` | Does this capture damage per deployment cycle usefully? |

For contrast, these are ported from battlecatsinfo's own code and are not up for debate:
`dps` (`30 * attack / attack_frequency`), `level_multiplier`, `bulk` (`hp / kb`), `burst`,
and the XP curves.

<!-- Write your rulings here. What actually predicts a good unit? -->

## Terminology

Words you use that the sources do not, so queries and answers match your vocabulary.

<!-- e.g.
- nuker: high damage per hit, long recharge, used to delete one target.
- meatshield: cheap fast-recharge unit deployed only to absorb knockbacks.
-->

## "Boosted"

Defined by the user, 2026-09-06.

Boosted means the unit is invested in **relative to what that unit can actually receive**.
It is not a fixed level and not the same bar for every unit. In practice that means
Catseyes and/or plus levels, plus talents where the unit has them. The bar moves with how
meta the unit is and how replaceable it is.

The user's own examples:

- **Paris Cat** (Rare): boosted could mean max-talented Lv50, or Lv50+80 untalented, or
  just untalented Lv50, depending on how much the unit is being leaned on.
- **Courier Cat**: boosted is simply Lv50. Non-gacha unit, and its True Form has no
  talents, so there is nothing further to buy.
- **Kasa Jizo**: boosted normally means Ultra Form plus max talents, because that ceiling
  exists and the unit is worth taking there.

### Using this in answers

`boosted: true` means "as invested as it sensibly gets for its role", not a level number.

Do not infer a specific level from `boosted` alone. If a level matters, use the `level`
field when `level_source` is `explicit`, and otherwise treat it as an assumption or ask.

Read `boosted` against the unit's actual ceiling by joining `unit.has_talents`,
`has_ultra_talent`, `has_ultra_form` and `max_plus_level`, which say what was available to
buy in the first place. The useful question when recommending investment is what is left
to buy on a unit, not whether it is boosted.

## Level defaults

Set by the user, 2026-09-06. When a level is not typed in, the inventory tool derives one
from the flags: owned 30, boosted 50, ultra_form 60, highest applicable winning. Stored as
`level_source: implied`. A hand-typed level is stored as `explicit` and always wins.
