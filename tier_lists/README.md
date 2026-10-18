# Tier lists

XSkull's lists judge every unit against late UL and ZL. That undersells units that carry
4-crown SoL, starred UL or particular advents. The lists in this folder copy his visual
format but are free to use a different yardstick. Each list says which content it is
judged on.

## Making one

```powershell
.venv\Scripts\python.exe tools\tierlist\serve.py
```

The maker opens at http://127.0.0.1:8732/.

The page is a small desktop. **Board**, **Pool**, **Inspector** and **Preview** are windows:

- Drag a title bar to the left or right edge to snap to that half, to a corner for a
  quarter, or to the top to maximise. After a half snap, Snap Assist offers the other
  windows for the empty half.
- Dragging a snapped window away restores its earlier size. Double-click a title bar to
  maximise or restore it.
- Edges that touch resize together, so tiled windows stay tiled. Edges are also magnetic.
  Hold Alt to move one edge alone.
- `Ctrl+Alt+arrows` snap the active window, the way Win+arrows do.
- The top bar's buttons work like a taskbar: click to focus, and click again to minimise.
- **Layout** has presets: classic, side by side, writing, checking against the render,
  and board only.

**The pool** holds every unit. To narrow it:

- **Rarity:** the rarity chips.
- **Banner:** Ubers and Legends, by base set, collab, seasonal or fest.
- **Category:** the non-Uber menu (Normal, Crazed, Li'l, Brainwashed, Mythic,
  Purchasable Specials, Gacha Rares, Gacha Super Rares, Advent Cats, Ancient Eggs),
  plus Killer Cats, Monthly Event Cats, Other Stage Drops and Collab & Event.
- **Search** (`/`): matches every form name and XSkull's short names.
- **Drop as:** the form a dropped unit takes.
  - **Highest**, the default, means True Form, or Evolved when there is none.
  - **First** follows XSkull's convention.
  - **+Ultra** uses the Ultra Form where there is one.
  - The pool shows the icons it will drop. Right-click a pool unit to override its form
    or to add it straight to a tier.

**Placing units**

- Drag a unit from the pool onto a tier, or onto a tier letter to add it at the end. The
  pool keeps it, so the same unit can be placed twice, for example Vigler and Vigler (UF).
- Drag between tiers to move a unit. Drag it back to the pool to remove it.
- Everything can be undone with `Ctrl+Z` and redone with `Ctrl+Y`.

**Right-click a placed unit** to set:

- which form's icon it shows;
- the talent box, which means Ultra Talents on a unit that has them and regular talents
  otherwise;
- its +/- standing within the tier;
- whether it is dimmed;
- which tier it sits in.

**Click a placed unit** to edit it in the Inspector: form, talents, standing, dim, display
name, tag and description. With a unit selected:

| Key | Action |
|---|---|
| `1`–`9` | move it to that tier |
| arrows | move it within the tier, or to the tier above or below |
| `+` / `-` | set its standing |
| `F` | next form (Shift+F for the previous one) |
| `T` | toggle talents |
| `D` | cycle dim: auto, on, off |
| `Ctrl+D` | duplicate |
| `Del` | remove |
| `Enter` | write its description |

**Right-click a tier letter** to recolour it, move it, sort it, or add and delete tiers.
Double-click a tier letter to rename it, and click the title to edit it.

**Text width.** Drag the bar on the board's right edge to wrap long tiers. Lines break
between names, never inside one, and continuation lines hang under the first name.

- While you drag, it shows the image size and snaps to *balanced*, the narrowest width
  whose text is no taller than the grid.
- Double-click the bar to go back to one line per tier.
- The width is saved as `layout.text_w`, and `render.py` wraps the same way.

**Saving and output**

- Everything autosaves to `tier_lists/<name>/tierlist.json`.
- **Render** writes `tierlist.png`, `descriptions.md` and `img/` next to it.
- The same files can be rendered without the browser:

  ```powershell
  .venv\Scripts\python.exe tools\tierlist\render.py <name>
  ```

**Icons** download on first use into `raw/icons/`. To fetch all of them up front (about
2,100 files, roughly 40 minutes, re-runs are incremental):

```powershell
.venv\Scripts\python.exe tools\tierlist\fetch_icons.py
```

## What a folder holds

| File | What it is |
|---|---|
| `tierlist.json` | The source. The tiers, each placement's form, talents, standing and dim, and per-unit names and descriptions. Safe to hand-edit. |
| `tierlist.png` | The image: the tier grid on the left, title and one line per tier on the right. |
| `descriptions.md` | Two cards per row (icon, write-up, icon, write-up), each with a link to the unit's Miraheze page. |
| `img/` | The icons the markdown uses, so the folder stands alone. |

## Conventions

**Tags in the list text**

| Tag | Meaning |
|---|---|
| `(UF)` | Ultra Form |
| `(UT)` | Ultra Talents, on a unit that has them |
| `(TL)` | Regular talents (Mythics, or Ubers without Ultra Talents) |
| `(T)` | True Form, as XSkull uses it, e.g. `Bahamut (T)` |

- These are derived from the placement.
- A tag typed in the maker overrides the derived one. Type `-` for no tag.
- Ultra Form and talents are exclusive: picking Ultra Form clears talents.

**Dimming** follows XSkull. A placement is shown at half brightness when the unit has an
Ultra Form or Ultra Talents but this placement uses neither, i.e. it is rated without the
investment. Units with nothing to invest in are never dimmed. Right-click a placement to
force dimming on or off.

**Icons.** XSkull's lists show the first form. The maker drops units in their highest
form unless **Drop as** is set to First.

- Ancient Eggs never show a first form: every egg's first form is the same generic egg,
  so they show their true form either way.
- Ultra Form placements show the Ultra Form icon. Its art is coloured in the game itself.

**Descriptions**

- Judge each unit in its best form: usually True Form, or Evolved when there is none.
- Write one description per form only when the forms play differently, as with the
  Dark Heroes and the Ultra Souls. Otherwise write one description.
- Ancient Eggs: describe the true form only. The egg forms do nothing.

**Look**

- Colours are TierMaker's palette. SSS and SS are gradients that run lighter toward the
  middle.
- The title is Lexend Medium and the tier lines are Atkinson Hyperlegible Next, the two
  fonts XSkull's site uses. Both are OFL, in `tools/tierlist/fonts/`.
- The tier letters are Arial.

## XSkull baselines

`*_xskull/` folders are imported from his site:

```powershell
.venv\Scripts\python.exe tools\tierlist\import_xskull.py advent-cats --title "Advent Cat Tier List"
```

- They carry his write-ups, so they are gitignored, like `raw/`.
- `reference.png` is a screenshot of his original. `compare.py` checks a render against it:

  ```powershell
  .venv\Scripts\python.exe tools\tierlist\compare.py advent_cats_xskull --scale 0.702
  ```

- His +/- marks exist only in his images, so imports start without them.
