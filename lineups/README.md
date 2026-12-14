# Lineups

Ten-slot lineups with their cat combos, checked against the stage's restriction. Each set
is a folder: `lineups/<name>/lineups.json` is the source, and Render writes `lineups.md`
plus one battle-bar PNG per lineup in `img/`.

| Set | What it is |
|---|---|
| `4_crown_sol/` | Nine 4-crown Stories of Legend lineups: early, mid and late SoL, wave-immune, metal, zombie, alien, angel/floating, and a metal + wave hybrid. |
| `perfect_lineup_xskull/` | XSkull's Perfect Lineup v1.0 and v1.6, for reference. Gitignored, like the `*_xskull` tier lists. |

## The builder

```powershell
.venv\Scripts\python.exe tools\lineup\serve.py        # http://127.0.0.1:8733/
.venv\Scripts\python.exe tools\lineup\check.py 4_crown_sol --near
.venv\Scripts\python.exe tools\lineup\check.py --units 21,37,312,431:ultra --restriction 4crown
.venv\Scripts\python.exe tools\lineup\render.py 4_crown_sol
```

- **Board.** Page 1 and page 2 of the battle bar, with the Organize-screen price on each icon.
  - Click a slot, then a pool unit, to place it. You can also drag from the pool, or drag
    between slots to swap.
  - `F` cycles form, `T` toggles talents, `Del` clears the slot, and the arrow keys move the
    selection.
  - Right-click a slot to empty it.
- **Restriction.** The second dropdown sets the restriction. Units it forbids show a red
  COMBO tag: they can't be deployed but still power their combos.
- **Live combos.** Lists each active effect, totalled across combos.
- **Near.** Combos one or two changes away: a missing member, a member in too early a form,
  or a member stuck on page 2. Click a member to fix it.
- **Combo finder.** Pick an effect (Research Power, Starting Money and so on) to see every
  combo that gives it, biggest first.
  - **Add to page 1** fills in the missing members.
  - "Only combos whose members are all deployable" narrows it to free combos.
- **Pool filters.**
  - Rarity and "Targets: trait".
  - Roles: Deployable, Meatshield (≤375¢, ≤14s), Wave-immune (talents included), Metal
    (critical or Metal Killer), LD / Omni, CC, Has combos, and On my tier lists.
  - Sorted by your own tier lists by default.
- **Inspector.** Shows the selected slot's stats, kit, combos, role and note.
- **Saving.** Everything autosaves. Undo is `Ctrl+Z`.

## Stage planner

```powershell
.venv\Scripts\python.exe tools\lineup\plan.py "Rickety Coaster"              # highest crown
.venv\Scripts\python.exe tools\lineup\plan.py "Rickety Coaster" --crown 1 --ubers 4
.venv\Scripts\python.exe tools\lineup\plan.py 35001 --save stage_plans
```

The builder's **Plan stage** tab does the same: search a stage, pick the crown, set
**Uber carry**, and the plan is added to the set as a new lineup, with each slot's reason in
its note. `tools/lineup/planner.py` explains the method. In short:

- **Stage.** Each enemy at its spawn magnification times the crown's (`map.stars`), ranked
  by threat, sqrt(HP × DPS). The 4th crown applies the Rare + Special rule.
- **Ownership.** Every non-limited non-Uber counts as owned, in max form with talents at
  Lv50. Ubers and Legends come from `user/inventory.yaml`.
- **Uber carry.** The most Ubers and Legends the plan may deploy. Locked to 0 on 4-crown.
  An Uber past the cap can still sit on page 1 for a combo (Vigler for Cheating Heart?),
  without fighting.
- **Recharge.** Every recharge is the maxed-account one: the raw game value less the 264
  frames that Lv30 research and the treasure take off, down to the 2 s floor.
- **Picks.** Two meatshields first, then units added one at a time by what they add over
  the units already picked: trait multipliers, Metal only taking crits, outranging,
  crowd control and immunity to what the stage does. Your 4-crown tier placements break
  ties and protect units from being evicted for a combo.
- **Combos.** Every combo rated B or better on the combo tier list, with members you own,
  is tried best first. It goes in if its value beats the change in the lineup's score from
  the units it adds and evicts, by at least 2% when it evicts anyone. Research is valued on
  the planned lineup's own recharges. The plan's notes show that arithmetic for every combo,
  taken or skipped.
- Every weight is a named constant at the top of `planner.py`. They are judgment calls.

## Combo tier list

Open **Combo tiers** in the builder's top bar (`http://127.0.0.1:8733/combos`), or run
`python tools/lineup/combos.py` in the terminal. It is one list for all content.
`tools/lineup/combos.py` scores every combo on three things:

- **Effect value.** Sizes are game data (see [Meta combos](#meta-combos)). Attack is the
  reference: +10% is worth 1.0. Defense counts at 0.8. Research is the spawn-rate gain it
  gives the units in your saved lineups. Boosts to an ability count only when the lineup
  has that ability.
- **Dead slots.** Each member costs 1 minus its quality. Quality is the best of XSkull's
  rating and your own tier lists, and 0.3 for a unit nobody has rated.
- **Sharing.** A combo earns a bonus for members that also power other worthwhile combos.

Ubers and limited units count at their real strength. Ownership and restrictions never
lower a tier: "Owned only" is a filter, not a penalty. The planner checks both when it builds
a real lineup. **Meta** means S or better. Set your own tier on any combo; overrides are saved
in `lineups/_combo_tiers.json` and win over the computed tier.

## Rules the engine applies

All of these live in `tools/lineup/engine.py`, which the page, the renderer and the checker
share.

1. **Combos read page 1 only.**
   - Fandom's Cat Combo page: "When using a combination of certain Cats within the top
     row". Miraheze on Sakura: "by putting her in the first row, she will activate" it.
   - A member on page 2 does nothing, and the page flags it.
2. **A member counts at its form or any later one.** Rich Cat III's evolved form completes
   Itchy Riches. Its True Form completes both Itchy Riches and Offshore Accounts.
3. **Same-effect combos add.** Two Research Sm combos give +20%. ThanksFëanor's CatCombo
   guide: "Combos of the same type stack additively".
4. **4-crown deploys only Rare and Special.**
   - Fandom's Legend Stages page: "you can only deploy Special Cats and Rare Cats in
     4-Crown difficulty, although you can still have units of other rarities in your lineup,
     allowing you to use all the Cat Combos you want."
   - Normal, Super Rare, Uber and Legend Rare units can therefore sit on page 1 for combos.
     Miraheze names Titan, King Dragon, Ogre, Soap and Kotatsu as unusable there.
5. **Cost.**
   - The database holds the Chapter 1 price. The Organize screen and SoL charge Chapter 2,
     which is 1.5x (Gravicci: 2,940 becomes 4,410).
   - A Cost Down talent is counted at max level when talents are on. Balrog: 3,000¢ becomes
     2,250¢.
6. **Nyanko Ranger combos are scoped.**
   - Blue, Yellow, Green, Pink, Red and Gold Silver Strike only buff Nyanko Rangers.
     Miraheze, Fedora Cat: "This does not work for non-Ranger units".
   - Yellow Strike's wave immunity therefore does nothing for a normal lineup, and the
     engine reports these effects under their own name.

## Research behind the lineups

### XSkull's Perfect Lineup

**Sources.**
- Intro video, 2025-06-23: <https://www.youtube.com/watch?v=8gwZzGs01xY>
- v1.6 video, 2026-05-19: <https://www.youtube.com/watch?v=IEUlhw4oLrA>
- Version doc: <https://docs.google.com/document/d/1DIvUECJp8FMjD5ETI6CUmp_OIBsnFjUktfF4pxBRY18>
- His reasoning appears only as on-screen text, which was read from the video frames.

**What it is for.** In his words, "a lineup that can beat every non-restriction stage in the
game with only a few exceptions". He adds: "This lineup was not built for any restriction
stages."

**v1.0 roles**

| Slot | Unit | Role |
|---|---|---|
| Page 1 | Riceball, Jiangshi | Primary meatshields. Their deploys are staggered for a denser wall, and Jiangshi's lethal strike makes one deploy block twice. |
| Page 1 | Stone Cat | Spammable wall. "With the presence of research combos, Rock becomes an even more obvious pick." |
| Page 1 | Li'l King Dragon | Spam backliner, chosen partly for Tiny Ancient Hunt with Jiangshi. |
| Page 1 | Vigler | Midranger, and on page 1 for Cheating Heart? (Research M) with Riceball. |
| Page 2 | Cameraman | The metal answer through crit, "eliminating the need to waste a whole slot for one trait". |
| Page 2 | Balrog | The MVP. |
| Page 2 | Cosmo | A sniper. |
| Page 2 | Dark Phono | Control, which also covers the rusher role. |
| Page 2 | Lasvoss | Nuker. |

**v1.6.** He drops Dark Phono ("usefulness has expired") and calls six units essential:
Jiangshi, Kasa Jizo, Lunos, Staal, Dark Lunos and Luna. "The other 4 slots are free." No
combos remain in this version.

**Principles the 4-crown lineups carry over**

- **Kill fast.** "You can't lose if the enemies are dead."
- **Cheap spam keeps a lineup affordable.** "Units like LKD and Cameraman also make this
  lineup much cheaper, useful on any stage that tries to rush us down."
- **Compress roles.** One unit covering two jobs (Cameraman: floating plus metal; Jiangshi:
  two meatshields in one) frees a slot.
- **Spend page 1 on combos when they pay.** Research combos make walls like Stone Cat
  spammable.
- **Build around roles, not traits.** "Building lineups around one trait is a really bad idea
  because most stages have multiple traits… Build lineups around role/ stage archetypes."
  The trait lineups in `4_crown_sol/` are for chapters where one trait dominates. The
  early/mid/late lineups are the role-based defaults.

### Meta combos

**Effect sizes are game data, in four scales.** From battlecatsinfo's `combos_scheme.json`:

| Effect | Sm | M | L | XL |
|---|---|---|---|---|
| Unit Attack, Unit Speed | +10% | +15% | +20% | +30% |
| Unit Defense, every ability boost (Slow, Freeze, Resistant…) | +10% | +20% | +30% | +50% |
| Research Power | 10 | 20 | 30 | 50 |
| Starting Money | +300 | +500 | +1,000 | +2,000 |

**Research works differently.** It is not a percentage of anything. battlecatsinfo's
`unit.mjs` computes recharge as `max(60, cd − research − treasure − combo/10)` frames, and
the combo term is value × 26.4. So every Research combo takes a **flat** amount off every
unit's recharge: Sm 0.88 s, M 1.76 s, L 2.64 s, XL 4.4 s. A maxed account already takes 264
frames (8.8 s) off, so the 2 s floor is close for cheap units.

| Maxed recharge | Sm | M | L | XL |
|---|---|---|---|---|
| 3 s | +42% | +50% (floor) | +50% | +50% |
| 4 s | +28% | +79% | +100% (floor) | +100% |
| 6 s | +17% | +42% | +79% | +200% (floor) |
| 10 s | +10% | +21% | +36% | +79% |
| 30 s | +3% | +6% | +10% | +17% |
| 97 s (most Ubers) | +1% | +2% | +3% | +5% |

The figures are spawn-rate gains. Research makes 4–10 s walls and attackers spammable, which is
why it is the backbone of 4-crown spam lineups. It does almost nothing for a meatshield
already at 2 s or for an Uber carry. Over the 48 units fielded in these lineups, Sm is worth
+11% spawn rate, M +26%, L +42% and XL +65%. Over XSkull's top-rated units, mostly Ubers,
the same combos are worth +4/10/15/24%. The tier list values Research at 0.8× its
spawn-rate gain, because on money-bound stages faster recharge goes partly unused.

**What makes a combo meta**, in the order it matters:

1. A big effect on what you field. Research M or L on spam units, or Attack.
2. Few dead slots. Members you would field anyway make a combo free.
3. Members that pull double duty. Riceball sits in Cheating Heart? and Pork on Rice.

**The computed tiers, v16.0:**

| Tier | Combo | Effect | Members |
|---|---|---|---|
| SSS | Cheating Heart? | Research M | Riceball + Vigler |
| S | Tiny Ancient Hunt | Attack Sm | Jiangshi + Li'l King Dragon |
| S | Bad Guys | Research L | Schoolbus Nyandam + Radical Cat + Lasvoss |
| S | Sigh of Relief | Research M | Crazed Dragon + Kaolan Pasalan |
| A | Kimono Champs | Research L | Vengeful Cat + Awa-Odori Cat + Himeyuri |
| A | Love Me To Death | Attack Sm | Verbena alone |
| A | Biohazard, Bony Bone | Research Sm | Mr. + Zombie Cat; Skelecat + Necromancer |
| A | Bustin' Phantoms | Research Sm | Chunchun Haunters alone |
| A | Pork on Rice | Defense Sm | Riceball + Kai |
| A | Land-Air Assault | Attack M | Manic Flying Cat + Diabolosa |
| A | Brave Cutter | Attack Sm | Li'l Brave + Power Cutter |
| B | Mini-Saurus | Research Sm | Jurassic Cat + Li'l Mohawk |
| B | Little Warriors | Defense Sm | Cameraman + Li'l Eraser |

Bad Guys and Kimono Champs carry two weak members each, but Research L is big enough to pay
for them. Going Stones (Defense Sm) falls to C: Green Shell and Gravi are both mid units.

**Money.**
- Offshore Accounts plus Itchy Riches come from one Rich Cat III slot: +500 starting money
  and +1 worker level.
- Cat Transport is Courier plus Mighty Aethur: Worker Cat +2 with a member who is S on its own.
- Dark Contract (Starting Money L) takes three deployable members plus Vega.

**Trait boosts.** Primal Fear (Resistant M) is Cadaver BearCat, Cat Chief and Ravenous
Cherry. The Resistant effect only strengthens units that have the Resistant ability.

### 4-crown Stories of Legend

**Magnification.** Fandom gives ×3 at the start of SoL. The map data shows 300% through The
Scratching Post (ch. 14), 200% for Parthenon to Alcatraz, then a slide to 100% from Body & Soul
(ch. 27) on. Early 4-crown stages are proportionally the hardest.

**Enemy profile by chapter.** Counted from `stage_enemy`; SoL is maps 0–48.

| Chapters | Main threats |
|---|---|
| 1–17, The Legend Begins to Alcatraz | Traitless, Red and Dark peons, some Floating. |
| 18–33, Jail Break Tunnel to Axis of Evil | Angels (Gabriel, Mr. Angel) arrive. Aliens from Scars of War. Dark brawlers. Kory, Dober P.D, Pigeon de Sable and Berserkory waves. |
| 34–49, Suburbs of the Dead to Laboratory of Relics | Zombies (Suburbs of the Dead, Mouseyland, Walk of Fame, Windless Island). Metal: Sir Metal Seal at 22k–66k HP and Super Metal Hippoe (Quarantine Isles, Above & Below, Singularityville, Ends of the Earth). Aliens (Cutpurse Coast, Area 22, Beyond the Savannah). Wave-dense chapters: Mouseyland's Rickety Coaster has six wave attackers. |

**Deployable answers named in the wiki prose.**
- Mightycat line as the only Wave Shield.
- Redhead Muscled Yuki as the only alien freezer.
- Li'l King Dragon as "one of the best non-Mythic ranged attackers".
- Talented Dancer Cat and Mushroom Cat as wave-immune attackers.
- Mewtone as the backliner the 4-crown pool otherwise lacks.
- Doguemon as a tank that resists Relics.
- Kerihime, Nyamusu and Crazed Moneko as substitutes for Super Rares.

## Writing a lineup by hand

`lineups.json` is safe to edit:

```json
{"version": 1, "title": "...", "restriction": "4crown", "notes": "...",
 "lineups": [{"id": "l1a2b3c4", "name": "...", "purpose": "...", "notes": "...",
              "slots": [{"unit_id": 21, "form": "true", "talents": false,
                         "role": "meatshield", "note": "..."}, null, ...]}]}
```

`slots` has ten entries: 0–4 are page 1, 5–9 page 2. `form` is `normal`, `evolved`, `true` or
`ultra`. The restriction keys are in `engine.RESTRICTIONS`.
