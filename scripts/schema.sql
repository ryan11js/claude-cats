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
    np_cost_total INTEGER,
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
    source_url    TEXT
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

-- Documentation for the derived metrics, so answers can cite what they mean and
-- the definitions can be corrected in one place.
DROP TABLE IF EXISTS metric_doc;
CREATE TABLE metric_doc (
    metric      TEXT PRIMARY KEY,
    formula     TEXT,
    meaning     TEXT,
    status      TEXT   -- game-accurate | heuristic-needs-review
);
