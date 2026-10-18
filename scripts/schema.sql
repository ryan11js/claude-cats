-- Claude Cats schema.
--
-- Source of truth per column group:
--   numbers  -> battlecatsinfo (MIT), game v15.6
--   prose    -> Miraheze (CC BY-SA 4.0) and Fandom (CC BY-SA)
--   ratings  -> battlecatstierlist.com (XSkull), stored for personal use
--
-- Every derived metric lives in unit_form and is documented in metric_doc so a
-- query never has to guess what a column means.

PRAGMA foreign_keys = ON;

DROP TABLE IF EXISTS meta;
CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT);

DROP TABLE IF EXISTS unit;
CREATE TABLE unit (
    unit_id          INTEGER PRIMARY KEY,
    name_en          TEXT,
    name_fandom      TEXT,
    wiki_title       TEXT,
    wiki_url         TEXT,
    rarity           TEXT,
    rarity_idx       INTEGER,
    form_count       INTEGER,
    max_base_level   INTEGER,
    max_plus_level   INTEGER,
    max_total_level  INTEGER,
    orb_count        INTEGER,
    is_limited       INTEGER,
    version_added    TEXT,
    xp_to_max_base   INTEGER,
    has_true_form    INTEGER,
    has_ultra_form   INTEGER,
    has_talents      INTEGER,
    has_ultra_talent INTEGER
);
CREATE INDEX idx_unit_rarity ON unit(rarity);
CREATE INDEX idx_unit_name ON unit(name_en);

DROP TABLE IF EXISTS unit_form;
CREATE TABLE unit_form (
    unit_id              INTEGER NOT NULL REFERENCES unit(unit_id),
    form                 TEXT NOT NULL,     -- normal | evolved | true | ultra
    form_idx             INTEGER NOT NULL,  -- 0..3, for ordering
    form_name            TEXT,
    -- Deploy-slot icon on battlecatsinfo: https://battlecatsinfo.github.io/img/{icon_path}.png
    -- 'u/{unit_id}/{form_idx}', or 's/{egg_id}/{form_idx}' for Ancient Egg forms.
    icon_path            TEXT,

    -- Raw game values (level 1 unless noted). Timings are in frames at 30 fps.
    hp                   INTEGER,
    attack_power         INTEGER,
    attack_hits          INTEGER,
    attack_frequency_f   INTEGER,
    attack_frequency_s   REAL,
    foreswing_f          INTEGER,
    backswing_f          INTEGER,
    range                INTEGER,
    speed                INTEGER,
    knockbacks           INTEGER,
    cost                 INTEGER,
    recharge_f           INTEGER,
    recharge_s           REAL,
    attack_type          TEXT,
    ld_start             INTEGER,
    ld_range             INTEGER,

    -- Level-scaled to the unit's max level (base + plus).
    level_multiplier     REAL,
    hp_at_max            INTEGER,
    attack_at_max        INTEGER,
    dps                  REAL,   -- 30 * attack / attack_frequency, level 1
    dps_at_max           REAL,   -- same, level-scaled

    -- Derived comparison metrics. See metric_doc; these are the ones to argue about.
    dps_per_1k_cost      REAL,
    dps_x_range          REAL,
    bulk                 REAL,   -- hp_at_max / knockbacks (XSkull's "Bulk")
    bulk_per_1k_cost     REAL,
    cost_per_second      REAL,   -- cost / recharge_s, spam pressure
    burst                INTEGER,-- damage landed per attack cycle at max level
    dpv                  REAL,   -- damage per second per second of recharge

    PRIMARY KEY (unit_id, form)
);
CREATE INDEX idx_form_dps ON unit_form(dps_at_max);
CREATE INDEX idx_form_cost ON unit_form(cost);
CREATE INDEX idx_form_range ON unit_form(range);

DROP TABLE IF EXISTS unit_form_trait;
CREATE TABLE unit_form_trait (
    unit_id INTEGER NOT NULL,
    form    TEXT NOT NULL,
    trait   TEXT NOT NULL,
    PRIMARY KEY (unit_id, form, trait)
);
CREATE INDEX idx_trait ON unit_form_trait(trait);

DROP TABLE IF EXISTS unit_form_ability;
CREATE TABLE unit_form_ability (
    unit_id INTEGER NOT NULL,
    form    TEXT NOT NULL,
    ability TEXT NOT NULL,
    params  TEXT,
    PRIMARY KEY (unit_id, form, ability)
);
CREATE INDEX idx_ability ON unit_form_ability(ability);

DROP TABLE IF EXISTS unit_form_immunity;
CREATE TABLE unit_form_immunity (
    unit_id   INTEGER NOT NULL,
    form      TEXT NOT NULL,
    immunity  TEXT NOT NULL,
    PRIMARY KEY (unit_id, form, immunity)
);
CREATE INDEX idx_immunity ON unit_form_immunity(immunity);

DROP TABLE IF EXISTS talent;
CREATE TABLE talent (
    unit_id       INTEGER NOT NULL REFERENCES unit(unit_id),
    slot          INTEGER NOT NULL,
    type_id       INTEGER,
    name          TEXT,
    name_source   TEXT,          -- wiki-aligned | translated
    kind          TEXT,          -- talent | ultra_talent
    max_level     INTEGER,
    np_cost_total INTEGER,       -- to take it from unlocked to max level
    np_cost_first INTEGER,       -- just to unlock it at level 1
    np_cost_curve TEXT,          -- JSON array, NP per level
    effect        TEXT,          -- the wiki's sentence, e.g. "Adds 5% attack power at 33% health..."
    wiki_label    TEXT,          -- what the wiki called it on this unit's page
    params        TEXT,          -- JSON, battlecatsinfo's raw 8-slot value array
    PRIMARY KEY (unit_id, slot)
);
CREATE INDEX idx_talent_name ON talent(name);
CREATE INDEX idx_talent_kind ON talent(kind);

DROP TABLE IF EXISTS evolution;
CREATE TABLE evolution (
    unit_id INTEGER NOT NULL REFERENCES unit(unit_id),
    to_form TEXT NOT NULL,   -- true | ultra
    xp_cost INTEGER,
    PRIMARY KEY (unit_id, to_form)
);

DROP TABLE IF EXISTS evolution_material;
CREATE TABLE evolution_material (
    unit_id   INTEGER NOT NULL,
    to_form   TEXT NOT NULL,
    item_id   INTEGER NOT NULL,
    item_name TEXT,
    qty       INTEGER,
    PRIMARY KEY (unit_id, to_form, item_id)
);
CREATE INDEX idx_evomat_item ON evolution_material(item_name);

-- Enemies. Same stat shape and the same trait/ability/immunity bit layout as cat
-- units, which is checkable: Doge's trait mask is 256 and bit 8 is Traitless.
DROP TABLE IF EXISTS enemy;
CREATE TABLE enemy (
    enemy_id           INTEGER PRIMARY KEY,
    name_en            TEXT,
    name_tw            TEXT,
    hp                 INTEGER,
    attack_power       INTEGER,
    attack_hits        INTEGER,
    attack_frequency_f INTEGER,
    attack_frequency_s REAL,
    foreswing_f        INTEGER,
    backswing_f        INTEGER,
    range              INTEGER,
    speed              INTEGER,
    knockbacks         INTEGER,
    attack_type        TEXT,
    money              INTEGER,   -- money dropped on kill
    is_starred_alien   INTEGER,
    ld_start           INTEGER,
    ld_range           INTEGER,
    dps                REAL       -- 30 * attack / attack_frequency, magnification 100
);
CREATE INDEX idx_enemy_name ON enemy(name_en);
CREATE INDEX idx_enemy_hp ON enemy(hp);

DROP TABLE IF EXISTS enemy_trait;
CREATE TABLE enemy_trait (
    enemy_id INTEGER NOT NULL, trait TEXT NOT NULL, PRIMARY KEY (enemy_id, trait)
);
CREATE INDEX idx_etrait ON enemy_trait(trait);

DROP TABLE IF EXISTS enemy_ability;
CREATE TABLE enemy_ability (
    enemy_id INTEGER NOT NULL, ability TEXT NOT NULL, PRIMARY KEY (enemy_id, ability)
);
CREATE INDEX idx_eability ON enemy_ability(ability);

DROP TABLE IF EXISTS enemy_immunity;
CREATE TABLE enemy_immunity (
    enemy_id INTEGER NOT NULL, immunity TEXT NOT NULL, PRIMARY KEY (enemy_id, immunity)
);
CREATE INDEX idx_eimmunity ON enemy_immunity(immunity);

-- Maps and stages. battlecatsinfo packs the map into the stage id: the last
-- three digits are the stage's index within its map.
DROP TABLE IF EXISTS map;
CREATE TABLE map (
    map_id  INTEGER PRIMARY KEY,
    name_en TEXT,
    name_tw TEXT,
    stars   TEXT   -- JSON array of star multipliers
);

DROP TABLE IF EXISTS stage;
CREATE TABLE stage (
    stage_id    INTEGER PRIMARY KEY,
    map_id      INTEGER,
    stage_index INTEGER,
    name_en     TEXT,
    name_tw     TEXT,
    xp          INTEGER,
    energy      INTEGER,
    base_hp     INTEGER,
    length      INTEGER,
    difficulty  REAL,
    max_enemies INTEGER
);
CREATE INDEX idx_stage_map ON stage(map_id);
CREATE INDEX idx_stage_name ON stage(name_en);

-- One row per spawn group. A stage can list the same enemy several times at
-- different magnifications, so line_index is part of the key.
DROP TABLE IF EXISTS stage_enemy;
CREATE TABLE stage_enemy (
    stage_id   INTEGER NOT NULL,
    enemy_id   INTEGER NOT NULL,
    line_index INTEGER NOT NULL,
    mag_hp     INTEGER,   -- percent; 100 is the enemy's base stats
    mag_atk    INTEGER,
    PRIMARY KEY (stage_id, line_index)
);
CREATE INDEX idx_se_enemy ON stage_enemy(enemy_id);
CREATE INDEX idx_se_stage ON stage_enemy(stage_id);

-- Cat combos (Nyancombos).
DROP TABLE IF EXISTS cat_combo;
CREATE TABLE cat_combo (
    combo_id   INTEGER PRIMARY KEY,
    name_en    TEXT,
    name_tw    TEXT,
    effect_en  TEXT,     -- e.g. "Unit Attack"
    effect_tw  TEXT,
    level_en   TEXT,     -- Sm / M / L / XL, or Remove / Grant
    level_idx  INTEGER,
    value      INTEGER,  -- the numeric size of the effect at that level
    size       INTEGER   -- how many units the combo needs
);
CREATE INDEX idx_combo_effect ON cat_combo(effect_en);

DROP TABLE IF EXISTS cat_combo_member;
CREATE TABLE cat_combo_member (
    combo_id INTEGER NOT NULL REFERENCES cat_combo(combo_id),
    unit_id  INTEGER NOT NULL,
    form_idx INTEGER NOT NULL,
    PRIMARY KEY (combo_id, unit_id, form_idx)
);
CREATE INDEX idx_combo_member_unit ON cat_combo_member(unit_id);

-- Prose corpus. One row per (source, page, section) so a query can pull just the
-- Ultra Form discussion rather than a whole article.
DROP TABLE IF EXISTS doc;
CREATE TABLE doc (
    doc_id   INTEGER PRIMARY KEY,
    source   TEXT NOT NULL,      -- miraheze | fandom | xskull
    unit_id  INTEGER,            -- null for stage guides / methodology
    title    TEXT,
    section  TEXT,
    url      TEXT,
    license  TEXT,
    body     TEXT
);
CREATE INDEX idx_doc_unit ON doc(unit_id);
CREATE INDEX idx_doc_source ON doc(source);
CREATE INDEX idx_doc_section ON doc(section);

DROP TABLE IF EXISTS doc_fts;
CREATE VIRTUAL TABLE doc_fts USING fts5(
    title, section, body,
    content='doc', content_rowid='doc_id', tokenize='porter unicode61'
);

-- XSkull's ratings. A unit is rated once per form/talent state, so the key is
-- (unit_id, variant, scope, banner_slug) - never unit_id alone. The tier gap
-- between a unit's base row and its ultra / ultra_talent row is what an
-- investment actually buys, which is the question his own methodology
-- deliberately excludes ("Investment is NOT accounted for when ranking").
DROP TABLE IF EXISTS rating;
CREATE TABLE rating (
    unit_id       INTEGER REFERENCES unit(unit_id),
    display_name  TEXT NOT NULL,
    variant       TEXT NOT NULL,   -- base | true | ultra | ultra_talent
    variant_label TEXT,            -- e.g. "Pre-UF" when he rates the un-invested state
    scope         TEXT NOT NULL,   -- cumulative | banner
    banner_slug   TEXT,
    tier          TEXT NOT NULL,
    tier_rank     INTEGER NOT NULL,-- 1 = SSS .. 23 = F-
    resolved_by   TEXT,
    source_url    TEXT,
    page_order    INTEGER          -- position on that page, 0-based, top tier first
);
CREATE INDEX idx_rating_unit ON rating(unit_id);
CREATE INDEX idx_rating_rank ON rating(tier_rank);
CREATE INDEX idx_rating_scope ON rating(scope);
CREATE UNIQUE INDEX idx_rating_key
    ON rating(COALESCE(unit_id,-1), display_name, variant, scope, COALESCE(banner_slug,''));

DROP TABLE IF EXISTS rating_change;
CREATE TABLE rating_change (
    unit_id      INTEGER REFERENCES unit(unit_id),
    display_name TEXT NOT NULL,
    variant      TEXT,
    changed_on   TEXT NOT NULL,
    from_tier    TEXT,
    to_tier      TEXT,
    from_rank    INTEGER,
    to_rank      INTEGER,
    direction    TEXT,   -- up | down (up = better tier)
    reasoning    TEXT
);
CREATE INDEX idx_change_unit ON rating_change(unit_id);
CREATE INDEX idx_change_date ON rating_change(changed_on);

-- How a unit is obtained. Non-Ubers get a category from the menu of XSkull's
-- non-Uber lists (Normal Cats ... Ancient Eggs, plus a few extras); Ubers and
-- Legend Rares get the gacha banner(s) they are sold in. One unit can be in
-- several groups. `source` lists every source that agreed (xskull, bcinfo,
-- miraheze, rarity, fallback). Built by scripts/parse_groups.py.
DROP TABLE IF EXISTS unit_group;
CREATE TABLE unit_group (
    unit_id  INTEGER NOT NULL REFERENCES unit(unit_id),
    kind     TEXT NOT NULL,   -- category | banner
    slug     TEXT NOT NULL,   -- advent-cats, dark-heroes, pool-hatsune-miku ...
    name     TEXT NOT NULL,   -- display name
    section  TEXT,            -- category: menu | extra; banner: base | collab | seasonal | misc | other
    sort     INTEGER,         -- display order of the group itself
    source   TEXT NOT NULL,
    PRIMARY KEY (unit_id, kind, slug)
);
CREATE INDEX idx_group_slug ON unit_group(kind, slug);

-- Convenience view: what each investment step buys, in tiers gained.
DROP VIEW IF EXISTS investment_delta;
CREATE VIEW investment_delta AS
SELECT
    b.unit_id,
    u.name_en,
    u.rarity,
    v.variant           AS to_variant,
    b.scope             AS scope,
    b.tier              AS base_tier,
    v.tier              AS variant_tier,
    b.tier_rank - v.tier_rank AS tiers_gained,
    v.banner_slug
FROM rating b
JOIN rating v
  ON v.unit_id = b.unit_id
 AND v.scope = b.scope
 AND COALESCE(v.banner_slug,'') = COALESCE(b.banner_slug,'')
 AND v.variant <> 'base'
JOIN unit u ON u.unit_id = b.unit_id
WHERE b.variant = 'base';

-- What the user owns, loaded from user/inventory.yaml. Units absent from that file
-- are absent here, so "not owned" is the absence of a row.
DROP TABLE IF EXISTS user_unit;
CREATE TABLE user_unit (
    unit_id       INTEGER PRIMARY KEY REFERENCES unit(unit_id),
    owned         INTEGER NOT NULL DEFAULT 1,
    true_form     INTEGER NOT NULL DEFAULT 0,
    ultra_form    INTEGER NOT NULL DEFAULT 0,
    talents       INTEGER NOT NULL DEFAULT 0,
    ultra_talents INTEGER NOT NULL DEFAULT 0,
    boosted       INTEGER NOT NULL DEFAULT 0,
    level         INTEGER,
    level_source  TEXT     -- implied | explicit; implied is a guess from the flags
);

-- Everything still available to buy on a unit the user already owns, with what
-- XSkull's ratings say it is worth and what it costs in materials.
--
-- tiers_gained is the drop in tier_rank between the unit's base rating and its
-- rating in the invested state, on the cumulative list. Positive means better.
DROP VIEW IF EXISTS my_next_investment;
CREATE VIEW my_next_investment AS
SELECT
    u.unit_id,
    COALESCE(rb.display_name, u.name_en)          AS unit,
    u.rarity,
    d.to_variant                                  AS step,
    rb.tier                                       AS tier_now,
    rv.tier                                       AS tier_after,
    rb.tier_rank - rv.tier_rank                   AS tiers_gained,
    -- Cost is in different currencies depending on the step: catfruit and XP for a
    -- form evolution, NP for talents.
    CASE WHEN d.to_variant IN ('ultra', 'true') THEN e.xp_cost END AS xp_cost,
    CASE WHEN d.to_variant IN ('ultra', 'true') THEN
        (SELECT group_concat(m.qty || 'x ' || m.item_name, ', ')
           FROM evolution_material m
          WHERE m.unit_id = u.unit_id AND m.to_form = d.to_variant)
    END AS materials,
    CASE WHEN d.to_variant = 'ultra_talent' THEN
        (SELECT SUM(t.np_cost_total) FROM talent t
          WHERE t.unit_id = u.unit_id AND t.kind = 'ultra_talent')
    END AS np_cost,
    uu.level,
    uu.boosted
FROM user_unit uu
JOIN unit u   ON u.unit_id = uu.unit_id
JOIN rating rb ON rb.unit_id = u.unit_id AND rb.variant = 'base'
              AND rb.scope = 'cumulative'
JOIN rating rv ON rv.unit_id = u.unit_id AND rv.scope = 'cumulative'
              AND rv.variant <> 'base'
JOIN investment_delta d ON d.unit_id = u.unit_id AND d.to_variant = rv.variant
                       AND d.scope = 'cumulative'
LEFT JOIN evolution e ON e.unit_id = u.unit_id AND e.to_form = d.to_variant
WHERE uu.owned = 1
  -- only steps not already taken
  AND ((rv.variant = 'ultra'        AND uu.ultra_form = 0)
    OR (rv.variant = 'ultra_talent' AND uu.ultra_talents = 0)
    OR (rv.variant = 'true'         AND uu.true_form = 0));

-- Every talent on a unit the user owns, with what it does and what it costs.
-- orb_slots is how many Talent Orbs the unit can equip, which XSkull treats as
-- part of a unit's ceiling (see his /methodology/talent-orbs page in doc).
DROP VIEW IF EXISTS my_talents;
CREATE VIEW my_talents AS
SELECT
    u.unit_id,
    COALESCE((SELECT display_name FROM rating r
               WHERE r.unit_id = u.unit_id AND r.scope = 'cumulative'
                 AND r.variant = 'base' LIMIT 1), u.name_en) AS unit,
    u.rarity,
    u.orb_count       AS orb_slots,
    t.slot,
    t.kind,
    t.name            AS talent,
    t.max_level,
    t.np_cost_first,
    t.np_cost_total,
    t.effect,
    uu.talents        AS talents_bought,
    uu.ultra_talents  AS ultra_talents_bought,
    uu.level,
    uu.boosted
FROM user_unit uu
JOIN unit u   ON u.unit_id = uu.unit_id
JOIN talent t ON t.unit_id = u.unit_id
WHERE uu.owned = 1;

-- Total NP outstanding per owned unit, split by talent kind, for the steps the
-- user has not bought yet.
DROP VIEW IF EXISTS my_np_outstanding;
CREATE VIEW my_np_outstanding AS
SELECT
    u.unit_id,
    COALESCE((SELECT display_name FROM rating r
               WHERE r.unit_id = u.unit_id AND r.scope = 'cumulative'
                 AND r.variant = 'base' LIMIT 1), u.name_en) AS unit,
    u.rarity,
    u.orb_count AS orb_slots,
    SUM(CASE WHEN t.kind = 'talent'       THEN t.np_cost_total ELSE 0 END) AS np_talents,
    SUM(CASE WHEN t.kind = 'ultra_talent' THEN t.np_cost_total ELSE 0 END) AS np_ultra_talents,
    SUM(t.np_cost_total) AS np_total,
    MAX(uu.talents)       AS talents_bought,
    MAX(uu.ultra_talents) AS ultra_talents_bought
FROM user_unit uu
JOIN unit u   ON u.unit_id = uu.unit_id
JOIN talent t ON t.unit_id = u.unit_id
WHERE uu.owned = 1
GROUP BY u.unit_id;

-- A stage's spawn list with names and effective stats at that stage's
-- magnification, which is what actually matters when planning a lineup.
DROP VIEW IF EXISTS stage_roster;
CREATE VIEW stage_roster AS
SELECT
    s.stage_id,
    s.name_en           AS stage,
    m.name_en           AS map,
    s.difficulty,
    s.base_hp,
    e.enemy_id,
    e.name_en           AS enemy,
    se.mag_hp,
    se.mag_atk,
    CAST(e.hp  * se.mag_hp  / 100.0 AS INTEGER) AS hp_here,
    CAST(e.dps * se.mag_atk / 100.0 AS INTEGER) AS dps_here,
    e.range,
    e.attack_type,
    (SELECT group_concat(t.trait, ', ') FROM enemy_trait t
      WHERE t.enemy_id = e.enemy_id)   AS traits,
    (SELECT group_concat(a.ability, ', ') FROM enemy_ability a
      WHERE a.enemy_id = e.enemy_id)   AS abilities
FROM stage_enemy se
JOIN stage s ON s.stage_id = se.stage_id
JOIN enemy e ON e.enemy_id = se.enemy_id
LEFT JOIN map m ON m.map_id = s.map_id;

-- Which of the user's owned units hit which trait, and how hard. Filter by trait
-- to answer "what do I have for Relic stages".
DROP VIEW IF EXISTS my_trait_coverage;
CREATE VIEW my_trait_coverage AS
SELECT
    t.trait,
    u.unit_id,
    COALESCE((SELECT display_name FROM rating r
               WHERE r.unit_id = u.unit_id AND r.scope = 'cumulative'
                 AND r.variant = 'base' LIMIT 1), u.name_en) AS unit,
    u.rarity,
    f.form,
    f.cost,
    f.range,
    ROUND(f.dps_at_max) AS dps_at_max,
    f.attack_type,
    (SELECT group_concat(a.ability, ', ') FROM unit_form_ability a
      WHERE a.unit_id = f.unit_id AND a.form = f.form) AS abilities,
    uu.level,
    uu.boosted,
    (SELECT tier FROM rating r WHERE r.unit_id = u.unit_id
       AND r.scope = 'cumulative' ORDER BY r.tier_rank LIMIT 1) AS best_tier
FROM user_unit uu
JOIN unit u ON u.unit_id = uu.unit_id
JOIN unit_form f ON f.unit_id = u.unit_id
JOIN unit_form_trait t ON t.unit_id = f.unit_id AND t.form = f.form
WHERE uu.owned = 1
  -- the best form the user actually has unlocked
  AND f.form = CASE
        WHEN uu.ultra_form = 1 AND EXISTS (SELECT 1 FROM unit_form x
             WHERE x.unit_id = u.unit_id AND x.form = 'ultra') THEN 'ultra'
        WHEN uu.true_form = 1 AND EXISTS (SELECT 1 FROM unit_form x
             WHERE x.unit_id = u.unit_id AND x.form = 'true') THEN 'true'
        ELSE 'evolved' END;

-- Cat combos with how much of each the user can field.
--
-- This deliberately does not filter to fully-owned combos. user_unit only covers
-- the 207 units XSkull rates on his cumulative list, so Normal and story units
-- are absent from it even though everyone has them. Filtering on "every member
-- owned" would wrongly report Cat Clan as unavailable. Instead the counts are
-- exposed: recorded_owned counts members confirmed in the inventory, and
-- unrecorded counts members that are simply not tracked, most of which the user
-- probably does own.
DROP VIEW IF EXISTS my_combos;
CREATE VIEW my_combos AS
SELECT
    c.combo_id,
    c.name_en   AS combo,
    c.effect_en AS effect,
    c.level_en  AS size_class,
    c.value,
    c.size,
    (SELECT COUNT(*) FROM cat_combo_member cm
      WHERE cm.combo_id = c.combo_id
        AND cm.unit_id IN (SELECT unit_id FROM user_unit WHERE owned = 1)
    ) AS recorded_owned,
    (SELECT COUNT(*) FROM cat_combo_member cm
      WHERE cm.combo_id = c.combo_id
        AND cm.unit_id NOT IN (SELECT unit_id FROM user_unit)
        AND cm.unit_id NOT IN (SELECT unit_id FROM rating WHERE scope = 'cumulative')
    ) AS unrecorded,
    (SELECT COUNT(*) FROM cat_combo_member cm
      WHERE cm.combo_id = c.combo_id
        AND cm.unit_id NOT IN (SELECT unit_id FROM user_unit)
        AND cm.unit_id IN (SELECT unit_id FROM rating WHERE scope = 'cumulative')
    ) AS known_missing,
    (SELECT group_concat(COALESCE(u2.name_en, 'unit ' || cm2.unit_id), ', ')
       FROM cat_combo_member cm2 LEFT JOIN unit u2 ON u2.unit_id = cm2.unit_id
      WHERE cm2.combo_id = c.combo_id) AS members
FROM cat_combo c
WHERE c.size > 0;

-- Documentation for the derived metrics, so answers can cite what they mean and
-- the definitions can be corrected in one place.
DROP TABLE IF EXISTS metric_doc;
CREATE TABLE metric_doc (
    metric      TEXT PRIMARY KEY,
    formula     TEXT,
    meaning     TEXT,
    status      TEXT   -- game-accurate | heuristic-needs-review
);
