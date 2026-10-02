-- Fireside 基线 schema（Alembic 修订 0001_baseline 执行本文件；位于 fireside_store/schema/）。
-- 由旧迁移 0001_init + 0040_import_export_indexes + 0070_agents 合并而来：表结构与 ORM 实体（fireside_store/entities）
-- 一一对应（测试 test_entities_match_schema 守护）；触发器、视图、FTS 只在这里定义。
-- 以后的 schema 变化一律写 Alembic 修订，不改本文件。

-- Fireside schema v1（design/10-backend/14-store.md §4.3–4.6）
-- 资产表：facts / fact_knowledge / fact_terminations / events / event_audience（INV-4）
-- 核心结构表用完整列（触发器依赖列）；作业 / 元数据表用 "索引列 + data_json"。
-- 触发器 RAISE 消息统一 'ERR:<CODE>:<table>'，由 UoW 转为 DomainError。

-- ============================================================ 元 / 设置
CREATE TABLE settings (
    key        TEXT PRIMARY KEY,
    value_json TEXT NOT NULL CHECK (json_valid(value_json)),
    updated_at TEXT NOT NULL
);

-- 删除世界时临时登记，放行 facts / fact_terminations 的删除触发器
CREATE TABLE _purge_worlds (world_id TEXT PRIMARY KEY);

-- ============================================================ world
CREATE TABLE worlds (
    id                TEXT PRIMARY KEY,
    name              TEXT NOT NULL,
    description       TEXT NOT NULL DEFAULT '',
    origin_kind       TEXT NOT NULL DEFAULT 'blank' CHECK (origin_kind IN ('blank','sample','imported','forked')),
    origin_source_ref TEXT,
    license_note      TEXT,
    created_at        TEXT NOT NULL,
    updated_at        TEXT NOT NULL
);

CREATE TABLE entities (
    id              TEXT PRIMARY KEY,
    world_id        TEXT NOT NULL REFERENCES worlds(id) ON DELETE CASCADE,
    kind            TEXT NOT NULL CHECK (kind IN ('character','place','item','faction','concept')),
    name            TEXT NOT NULL,
    aliases_json    TEXT NOT NULL DEFAULT '[]' CHECK (json_valid(aliases_json)),
    summary         TEXT NOT NULL DEFAULT '',
    attributes_json TEXT NOT NULL DEFAULT '{}' CHECK (json_valid(attributes_json)),
    avatar_ref      TEXT,
    status          TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active','archived')),
    created_at      TEXT NOT NULL,
    updated_at      TEXT NOT NULL
);
CREATE INDEX idx_entities_world_kind ON entities(world_id, kind);
CREATE INDEX idx_entities_world_name ON entities(world_id, name);

CREATE TABLE character_profiles (
    entity_id            TEXT PRIMARY KEY REFERENCES entities(id) ON DELETE CASCADE,
    persona              TEXT NOT NULL DEFAULT '',
    voice                TEXT NOT NULL DEFAULT '',
    motivation           TEXT NOT NULL DEFAULT '',
    initial_beliefs_json TEXT NOT NULL DEFAULT '[]' CHECK (json_valid(initial_beliefs_json)),
    play_notes           TEXT NOT NULL DEFAULT '',
    sheet_json           TEXT CHECK (sheet_json IS NULL OR json_valid(sheet_json)),
    updated_at           TEXT NOT NULL
);

CREATE TABLE facts (
    id                         TEXT PRIMARY KEY,
    world_id                   TEXT NOT NULL REFERENCES worlds(id),
    layer                      TEXT NOT NULL CHECK (layer IN ('world','channel')),
    channel_id                 TEXT,
    born_act_id                TEXT,
    statement                  TEXT NOT NULL,
    statement_hash             TEXT NOT NULL,
    structured_json            TEXT CHECK (structured_json IS NULL OR json_valid(structured_json)),
    subject_id                 TEXT GENERATED ALWAYS AS (json_extract(structured_json, '$.subject')) VIRTUAL,
    predicate                  TEXT GENERATED ALWAYS AS (json_extract(structured_json, '$.predicate')) VIRTUAL,
    object_id                  TEXT GENERATED ALWAYS AS (
                                   CASE WHEN json_type(structured_json, '$.object') = 'text'
                                        THEN json_extract(structured_json, '$.object') END) VIRTUAL,
    object_literal             TEXT GENERATED ALWAYS AS (json_extract(structured_json, '$.object.literal')) VIRTUAL,
    knowledge_scope            TEXT NOT NULL CHECK (knowledge_scope IN ('common','secret')),
    presentation               TEXT NOT NULL CHECK (presentation IN ('boxed','gm_notes')),
    prov_kind                  TEXT NOT NULL CHECK (prov_kind IN ('import','handwritten','driver','adopted','picked','promoted','revision')),
    prov_author_role           TEXT NOT NULL CHECK (prov_author_role IN ('driver','seat','system','importer')),
    prov_source_event_ids_json TEXT NOT NULL DEFAULT '[]' CHECK (json_valid(prov_source_event_ids_json)),
    prov_source_fact_id        TEXT,
    prov_source_candidate_id   TEXT,
    prov_import_job_id         TEXT,
    prov_import_source_id      TEXT,
    revision_of                TEXT,
    tags_json                  TEXT NOT NULL DEFAULT '[]' CHECK (json_valid(tags_json)),
    created_at                 TEXT NOT NULL,
    CHECK (layer = 'world' OR channel_id IS NOT NULL),
    CHECK (layer = 'world' OR born_act_id IS NOT NULL),
    CHECK (layer = 'channel' OR channel_id IS NULL)
);
CREATE INDEX idx_facts_world_layer ON facts(world_id, layer);
CREATE INDEX idx_facts_channel_born ON facts(channel_id, born_act_id);
CREATE INDEX idx_facts_subject_pred ON facts(subject_id, predicate);
CREATE INDEX idx_facts_hash ON facts(world_id, statement_hash);
CREATE INDEX idx_facts_revision_of ON facts(revision_of);
CREATE INDEX idx_facts_import_source ON facts(world_id, prov_import_source_id);
CREATE INDEX idx_facts_born ON facts(born_act_id);

CREATE TABLE fact_knowledge (
    fact_id   TEXT NOT NULL REFERENCES facts(id) ON DELETE CASCADE,
    entity_id TEXT NOT NULL,
    PRIMARY KEY (fact_id, entity_id)
);
CREATE INDEX idx_fact_knowledge_entity ON fact_knowledge(entity_id);

CREATE TABLE fact_terminations (
    id         TEXT PRIMARY KEY,
    fact_id    TEXT NOT NULL REFERENCES facts(id) ON DELETE CASCADE,
    act_id     TEXT,
    cause      TEXT NOT NULL CHECK (cause IN ('event','resolution','revision','retract')),
    cause_ref  TEXT,
    note       TEXT,
    created_at TEXT NOT NULL
);
CREATE INDEX idx_fact_terminations_fact ON fact_terminations(fact_id);
CREATE INDEX idx_fact_terminations_act ON fact_terminations(act_id);

CREATE TABLE fact_references (
    fact_id  TEXT NOT NULL,
    act_id   TEXT NOT NULL,
    source   TEXT NOT NULL CHECK (source IN ('summary','mention')),
    event_id TEXT,
    PRIMARY KEY (fact_id, act_id, source)
);
CREATE INDEX idx_fact_references_act ON fact_references(act_id);

-- ============================================================ channel
CREATE TABLE channels (
    id               TEXT PRIMARY KEY,
    world_id         TEXT NOT NULL REFERENCES worlds(id),
    title            TEXT NOT NULL,
    status           TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active','completed','archived')),
    permissions_json TEXT NOT NULL CHECK (json_valid(permissions_json)),
    settings_json    TEXT NOT NULL DEFAULT '{}' CHECK (json_valid(settings_json)),
    created_at       TEXT NOT NULL,
    updated_at       TEXT NOT NULL
);
CREATE INDEX idx_channels_world ON channels(world_id);

CREATE TABLE seats (
    id            TEXT PRIMARY KEY,
    channel_id    TEXT NOT NULL REFERENCES channels(id),
    entity_id     TEXT,
    role          TEXT NOT NULL CHECK (role IN ('character','driver')),
    occupant_kind TEXT NOT NULL CHECK (occupant_kind IN ('agent','human','vacant')),
    occupant_json TEXT NOT NULL DEFAULT '{}' CHECK (json_valid(occupant_json)),
    sort_order    INTEGER NOT NULL,
    created_at    TEXT NOT NULL,
    updated_at    TEXT NOT NULL,
    CHECK ((role = 'driver') = (entity_id IS NULL))
);
CREATE UNIQUE INDEX uq_seats_driver ON seats(channel_id) WHERE role = 'driver';
CREATE UNIQUE INDEX uq_seats_entity ON seats(channel_id, entity_id) WHERE entity_id IS NOT NULL;
CREATE INDEX idx_seats_channel ON seats(channel_id, sort_order);

-- ============================================================ timeline
CREATE TABLE timelines (
    channel_id      TEXT PRIMARY KEY REFERENCES channels(id),
    canon_branch_id TEXT,
    root_act_id     TEXT
);

CREATE TABLE branches (
    id                 TEXT PRIMARY KEY,
    channel_id         TEXT NOT NULL REFERENCES channels(id),
    name               TEXT NOT NULL,
    tip_act_id         TEXT,
    forked_from_act_id TEXT,
    draft_act_id       TEXT UNIQUE,
    status             TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active','abandoned')),
    created_at         TEXT NOT NULL,
    updated_at         TEXT NOT NULL
);
CREATE INDEX idx_branches_channel ON branches(channel_id);

CREATE TABLE acts (
    id            TEXT PRIMARY KEY,
    channel_id    TEXT NOT NULL REFERENCES channels(id),
    parent_act_id TEXT REFERENCES acts(id),
    depth         INTEGER NOT NULL,
    branch_id     TEXT NOT NULL REFERENCES branches(id),
    status        TEXT NOT NULL CHECK (status IN ('draft','committed','discarded')),
    title         TEXT,
    scene_json    TEXT CHECK (scene_json IS NULL OR json_valid(scene_json)),
    created_at    TEXT NOT NULL,
    committed_at  TEXT
);
CREATE INDEX idx_acts_channel ON acts(channel_id);
CREATE INDEX idx_acts_parent ON acts(parent_act_id);
CREATE INDEX idx_acts_branch_status ON acts(branch_id, status);
CREATE UNIQUE INDEX uq_acts_branch_draft ON acts(branch_id) WHERE status = 'draft';

CREATE VIEW v_act_committed AS SELECT id FROM acts WHERE status = 'committed';

-- ============================================================ channel（续：依赖 acts）
CREATE TABLE sub_channels (
    id               TEXT PRIMARY KEY,
    channel_id       TEXT NOT NULL REFERENCES channels(id),
    act_id           TEXT NOT NULL REFERENCES acts(id),
    kind             TEXT NOT NULL CHECK (kind IN ('private','director','adjudication','ooc')),
    status           TEXT NOT NULL CHECK (status IN ('open','closed')),
    opened_by        TEXT NOT NULL CHECK (opened_by IN ('driver','agent_request')),
    cue_level        TEXT NOT NULL DEFAULT 'none' CHECK (cue_level IN ('none','observable_cue')),
    place_hint       TEXT,
    summary_event_id TEXT,
    run_id           TEXT,
    created_at       TEXT NOT NULL,
    closed_at        TEXT
);
CREATE INDEX idx_sub_channels_act ON sub_channels(act_id, status);

CREATE TABLE sub_channel_members (
    sub_channel_id TEXT NOT NULL REFERENCES sub_channels(id) ON DELETE CASCADE,
    seat_id        TEXT NOT NULL REFERENCES seats(id),
    PRIMARY KEY (sub_channel_id, seat_id)
);

CREATE TABLE events (
    id              TEXT PRIMARY KEY,
    channel_id      TEXT NOT NULL REFERENCES channels(id),
    sub_channel_id  TEXT REFERENCES sub_channels(id),
    act_id          TEXT NOT NULL REFERENCES acts(id),
    seq             INTEGER NOT NULL,
    kind            TEXT NOT NULL CHECK (kind IN ('narration','speech','action','direction_note','degraded_summary',
                                                  'adjudication_process','adjudication_result','ooc','system','request',
                                                  'inner_monologue')),
    author_kind     TEXT NOT NULL CHECK (author_kind IN ('seat','driver','system')),
    author_seat_id  TEXT REFERENCES seats(id),
    text            TEXT NOT NULL,
    structured_json TEXT CHECK (structured_json IS NULL OR json_valid(structured_json)),
    audience_json   TEXT NOT NULL CHECK (json_valid(audience_json) AND json_array_length(audience_json) > 0),
    run_id          TEXT,
    created_at      TEXT NOT NULL,
    CHECK ((author_kind = 'seat') = (author_seat_id IS NOT NULL)),
    CHECK (kind != 'inner_monologue' OR (author_kind = 'seat' AND json_array_length(audience_json) = 1
                                          AND json_extract(audience_json, '$[0]') = author_seat_id))
);
CREATE UNIQUE INDEX uq_events_act_seq ON events(act_id, seq);
CREATE INDEX idx_events_channel_act ON events(channel_id, act_id, seq);
CREATE INDEX idx_events_sub ON events(sub_channel_id);
CREATE INDEX idx_events_run ON events(run_id);

CREATE TABLE event_audience (
    event_id TEXT NOT NULL REFERENCES events(id) ON DELETE CASCADE,
    seat_id  TEXT NOT NULL REFERENCES seats(id),
    PRIMARY KEY (event_id, seat_id)
);
CREATE INDEX idx_event_audience_seat ON event_audience(seat_id);

-- ============================================================ rehearsal
CREATE TABLE act_records (
    act_id                TEXT PRIMARY KEY REFERENCES acts(id),
    kind                  TEXT NOT NULL DEFAULT 'rehearsal' CHECK (kind IN ('rehearsal','tidy')),
    direction_json        TEXT CHECK (direction_json IS NULL OR json_valid(direction_json)),
    present_seat_ids_json TEXT NOT NULL DEFAULT '[]' CHECK (json_valid(present_seat_ids_json)),
    plan_json             TEXT CHECK (plan_json IS NULL OR json_valid(plan_json)),
    summary_json          TEXT CHECK (summary_json IS NULL OR json_valid(summary_json)),
    usage_json            TEXT NOT NULL DEFAULT '{}' CHECK (json_valid(usage_json)),
    is_key_act            INTEGER NOT NULL DEFAULT 0,
    updated_at            TEXT NOT NULL
);

CREATE TABLE runs (
    id           TEXT PRIMARY KEY,
    act_id       TEXT NOT NULL REFERENCES acts(id),
    channel_id   TEXT NOT NULL,
    branch_id    TEXT NOT NULL REFERENCES branches(id),
    status       TEXT NOT NULL CHECK (status IN ('queued','running','awaiting_human','succeeded','failed','cancelled')),
    plan_json    TEXT NOT NULL CHECK (json_valid(plan_json)),
    cursor_json  TEXT,
    awaiting_json TEXT,
    first_seq    INTEGER,
    last_seq     INTEGER,
    usage_json   TEXT NOT NULL DEFAULT '{}',
    error_json   TEXT,
    started_at   TEXT,
    ended_at     TEXT,
    created_at   TEXT NOT NULL
);
CREATE INDEX idx_runs_branch_status ON runs(branch_id, status);
CREATE INDEX idx_runs_act ON runs(act_id);
CREATE UNIQUE INDEX uq_runs_branch_active ON runs(branch_id) WHERE status IN ('queued','running','awaiting_human');

CREATE TABLE advance_tasks (
    id         TEXT PRIMARY KEY,
    branch_id  TEXT NOT NULL,
    channel_id TEXT NOT NULL,
    status     TEXT NOT NULL CHECK (status IN ('queued','running','succeeded','failed','cancelled')),
    data_json  TEXT NOT NULL CHECK (json_valid(data_json)),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX idx_advance_tasks_branch ON advance_tasks(branch_id, status);

-- ============================================================ curation / insight（元数据）
CREATE TABLE fact_candidates (
    id                    TEXT PRIMARY KEY,
    act_id                TEXT NOT NULL REFERENCES acts(id),
    channel_id            TEXT NOT NULL,
    status                TEXT NOT NULL CHECK (status IN ('pending','adopted','discarded','conflicted')),
    materialize_in_act_id TEXT,
    materialized_fact_id  TEXT,
    data_json             TEXT NOT NULL CHECK (json_valid(data_json)),
    created_at            TEXT NOT NULL,
    decided_at            TEXT
);
CREATE INDEX idx_candidates_act ON fact_candidates(act_id, status);
CREATE INDEX idx_candidates_materialize ON fact_candidates(materialize_in_act_id);

CREATE TABLE conflicts (
    id                          TEXT PRIMARY KEY,
    channel_id                  TEXT NOT NULL,
    act_id                      TEXT NOT NULL REFERENCES acts(id),
    candidate_id                TEXT NOT NULL REFERENCES fact_candidates(id) ON DELETE CASCADE,
    existing_fact_id            TEXT NOT NULL,
    kind                        TEXT NOT NULL CHECK (kind IN ('structural','semantic')),
    status                      TEXT NOT NULL CHECK (status IN ('open','resolved')),
    materialize_in_act_id       TEXT,
    materialized_termination_id TEXT,
    data_json                   TEXT NOT NULL CHECK (json_valid(data_json)),
    created_at                  TEXT NOT NULL,
    resolved_at                 TEXT
);
CREATE INDEX idx_conflicts_channel ON conflicts(channel_id, status);
CREATE INDEX idx_conflicts_candidate ON conflicts(candidate_id);

CREATE TABLE annotations (
    id         TEXT PRIMARY KEY,
    channel_id TEXT NOT NULL,
    act_id     TEXT NOT NULL REFERENCES acts(id),
    kind       TEXT NOT NULL CHECK (kind IN ('thread','note')),
    status     TEXT NOT NULL CHECK (status IN ('open','resolved')),
    data_json  TEXT NOT NULL CHECK (json_valid(data_json)),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX idx_annotations_channel ON annotations(channel_id, status);

CREATE TABLE reminders (
    id         TEXT PRIMARY KEY,
    channel_id TEXT NOT NULL,
    act_id     TEXT NOT NULL REFERENCES acts(id),
    timing     TEXT NOT NULL CHECK (timing IN ('pre','post')),
    kind       TEXT NOT NULL CHECK (kind IN ('co_presence_relation','suspended_item','open_thread','related_history')),
    dedup_key  TEXT NOT NULL,
    status     TEXT NOT NULL CHECK (status IN ('shown','dismissed','used')),
    data_json  TEXT NOT NULL CHECK (json_valid(data_json)),
    created_at TEXT NOT NULL
);
CREATE INDEX idx_reminders_act ON reminders(act_id, timing);
CREATE UNIQUE INDEX uq_reminders_dedup ON reminders(act_id, dedup_key);

-- ============================================================ llm 账本与缓存（无外键：账本在被引用对象删除后仍保留）
CREATE TABLE llm_usage (
    id              TEXT PRIMARY KEY,
    ts              TEXT NOT NULL,
    purpose         TEXT NOT NULL,
    provider        TEXT NOT NULL,
    model           TEXT NOT NULL,
    modality        TEXT NOT NULL DEFAULT 'text' CHECK (modality IN ('text','embedding','image','audio')),
    tokens_in       INTEGER NOT NULL DEFAULT 0,
    tokens_out      INTEGER NOT NULL DEFAULT 0,
    units           INTEGER NOT NULL DEFAULT 0,
    unit_kind       TEXT NOT NULL DEFAULT 'tokens' CHECK (unit_kind IN ('tokens','image','second','character','request')),
    cost_usd_micros INTEGER NOT NULL DEFAULT 0,
    cost_unknown    INTEGER NOT NULL DEFAULT 0,
    outcome         TEXT NOT NULL CHECK (outcome IN ('ok','repaired','failed','cancelled')),
    latency_ms      INTEGER NOT NULL DEFAULT 0,
    world_id        TEXT,
    channel_id      TEXT,
    branch_id       TEXT,
    act_id          TEXT,
    run_id          TEXT,
    seat_id         TEXT,
    job_id          TEXT,
    trace_id        TEXT
);
CREATE INDEX idx_usage_channel_ts ON llm_usage(channel_id, ts);
CREATE INDEX idx_usage_world_ts ON llm_usage(world_id, ts);
CREATE INDEX idx_usage_act ON llm_usage(act_id);
CREATE INDEX idx_usage_run ON llm_usage(run_id);
CREATE INDEX idx_usage_job ON llm_usage(job_id);
CREATE INDEX idx_usage_purpose_ts ON llm_usage(purpose, ts);

CREATE TABLE distill_cache (
    cache_key  TEXT PRIMARY KEY,
    act_id     TEXT,
    text       TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE INDEX idx_distill_cache_act ON distill_cache(act_id);

CREATE TABLE monologue_cache (
    cache_key  TEXT PRIMARY KEY,
    act_id     TEXT,
    text       TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE embedding_cache (
    text_hash  TEXT NOT NULL,
    model      TEXT NOT NULL,
    dim        INTEGER NOT NULL,
    vector     BLOB NOT NULL,
    created_at TEXT NOT NULL,
    PRIMARY KEY (text_hash, model)
);

CREATE TABLE derived_cache (
    cache_key    TEXT PRIMARY KEY,
    kind         TEXT NOT NULL,
    tip_act_id   TEXT,
    payload_json TEXT NOT NULL,
    created_at   TEXT NOT NULL
);
CREATE INDEX idx_derived_cache_kind ON derived_cache(kind, tip_act_id);

-- ============================================================ 素材与附件（V-4a 第四类）
CREATE TABLE media_assets (
    id         TEXT PRIMARY KEY,
    world_id   TEXT REFERENCES worlds(id) ON DELETE CASCADE,
    kind       TEXT NOT NULL CHECK (kind IN ('image','audio')),
    role       TEXT NOT NULL CHECK (role IN ('portrait','scene','cover','bgm','ambience','sfx','voice','reference','other')),
    blob_ref   TEXT NOT NULL,
    mime       TEXT NOT NULL,
    size_bytes INTEGER NOT NULL,
    prov_kind  TEXT NOT NULL CHECK (prov_kind IN ('uploaded','generated','imported','sample')),
    prov_json  TEXT NOT NULL CHECK (json_valid(prov_json)),
    status     TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active','archived')),
    data_json  TEXT NOT NULL CHECK (json_valid(data_json)),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX idx_media_world ON media_assets(world_id, kind, status);
CREATE INDEX idx_media_blob ON media_assets(world_id, blob_ref);

CREATE TABLE media_bindings (
    id              TEXT PRIMARY KEY,
    asset_id        TEXT NOT NULL REFERENCES media_assets(id) ON DELETE CASCADE,
    world_id        TEXT NOT NULL REFERENCES worlds(id) ON DELETE CASCADE,
    target_kind     TEXT NOT NULL CHECK (target_kind IN ('world','entity','channel','act','fact')),
    target_id       TEXT NOT NULL,
    slot            TEXT NOT NULL CHECK (slot IN ('cover','scene','bgm','ambience','gallery','illustration')),
    knowledge_scope TEXT CHECK (knowledge_scope IS NULL OR knowledge_scope IN ('common','secret')),
    sort_order      INTEGER NOT NULL DEFAULT 0,
    created_at      TEXT NOT NULL,
    updated_at      TEXT NOT NULL,
    CHECK ((target_kind = 'fact') = (knowledge_scope IS NULL)),
    CHECK ((slot = 'illustration') = (target_kind = 'fact'))
);
CREATE UNIQUE INDEX uq_media_bindings_slot ON media_bindings(target_kind, target_id, slot)
    WHERE slot NOT IN ('gallery','illustration');
CREATE INDEX idx_media_bindings_target ON media_bindings(target_kind, target_id);
CREATE INDEX idx_media_bindings_asset ON media_bindings(asset_id);

CREATE TABLE media_binding_knowledge (
    binding_id TEXT NOT NULL REFERENCES media_bindings(id) ON DELETE CASCADE,
    entity_id  TEXT NOT NULL,
    PRIMARY KEY (binding_id, entity_id)
);

CREATE TABLE media_style_presets (
    id         TEXT PRIMARY KEY,
    world_id   TEXT NOT NULL REFERENCES worlds(id) ON DELETE CASCADE,
    name       TEXT NOT NULL,
    is_default INTEGER NOT NULL DEFAULT 0,
    data_json  TEXT NOT NULL CHECK (json_valid(data_json)),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE UNIQUE INDEX uq_style_default ON media_style_presets(world_id) WHERE is_default = 1;

CREATE TABLE media_generations (
    id         TEXT PRIMARY KEY,
    world_id   TEXT NOT NULL REFERENCES worlds(id) ON DELETE CASCADE,
    status     TEXT NOT NULL CHECK (status IN ('queued','running','succeeded','failed','cancelled')),
    data_json  TEXT NOT NULL CHECK (json_valid(data_json)),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX idx_generations_world ON media_generations(world_id, status);

-- ============================================================ 作业 / 访问
CREATE TABLE exports (
    id         TEXT PRIMARY KEY,
    kind       TEXT NOT NULL CHECK (kind IN ('module','script')),
    status     TEXT NOT NULL CHECK (status IN ('queued','rendering','ready','failed')),
    data_json  TEXT NOT NULL CHECK (json_valid(data_json)),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE imports (
    id         TEXT PRIMARY KEY,
    kind       TEXT NOT NULL CHECK (kind IN ('module','rulebook','script')),
    status     TEXT NOT NULL CHECK (status IN ('uploaded','parsing','proposed','accepting','done','failed')),
    world_id   TEXT,
    data_json  TEXT NOT NULL CHECK (json_valid(data_json)),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE import_items (
    id         TEXT PRIMARY KEY,
    job_id     TEXT NOT NULL REFERENCES imports(id) ON DELETE CASCADE,
    kind       TEXT NOT NULL CHECK (kind IN ('entity','fact')),
    status     TEXT NOT NULL CHECK (status IN ('proposed','accepted','rejected','conflicted')),
    dedupe_key TEXT,
    source_id  TEXT,
    data_json  TEXT NOT NULL CHECK (json_valid(data_json)),
    created_at TEXT NOT NULL
);
CREATE INDEX idx_import_items_job ON import_items(job_id, status);

CREATE TABLE import_chunks (
    job_id    TEXT NOT NULL REFERENCES imports(id) ON DELETE CASCADE,
    idx       INTEGER NOT NULL,
    status    TEXT NOT NULL CHECK (status IN ('pending','done','failed')),
    data_json TEXT NOT NULL CHECK (json_valid(data_json)),
    PRIMARY KEY (job_id, idx)
);

CREATE TABLE principals (
    id           TEXT PRIMARY KEY,
    kind         TEXT NOT NULL CHECK (kind IN ('owner','guest')),
    display_name TEXT NOT NULL DEFAULT '',
    avatar_ref   TEXT,
    created_at   TEXT NOT NULL
);
CREATE UNIQUE INDEX uq_principals_owner ON principals(kind) WHERE kind = 'owner';

CREATE TABLE sessions (
    token_hash    TEXT PRIMARY KEY,
    principal_id  TEXT NOT NULL REFERENCES principals(id),
    bound_seat_id TEXT,
    expires_at    TEXT NOT NULL,
    created_at    TEXT NOT NULL
);
CREATE INDEX idx_sessions_principal ON sessions(principal_id);

CREATE TABLE invites (
    id         TEXT PRIMARY KEY,
    channel_id TEXT NOT NULL REFERENCES channels(id),
    seat_id    TEXT NOT NULL REFERENCES seats(id),
    token_hash TEXT NOT NULL UNIQUE,
    expires_at TEXT NOT NULL,
    claimed_by TEXT REFERENCES principals(id),
    claimed_at TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE sample_installs (
    name         TEXT NOT NULL,
    version      TEXT NOT NULL,
    world_id     TEXT NOT NULL,
    channel_id   TEXT,
    branch_id    TEXT,
    act_id       TEXT,
    installed_at TEXT NOT NULL,
    PRIMARY KEY (name, world_id)
);

-- ============================================================ 全文检索（trigram：中文无需分词）
CREATE VIRTUAL TABLE facts_fts USING fts5(statement, content='facts', content_rowid='rowid', tokenize='trigram');
CREATE VIRTUAL TABLE events_fts USING fts5(text, content='events', content_rowid='rowid', tokenize='trigram');

CREATE TRIGGER trg_facts_ai_fts AFTER INSERT ON facts BEGIN
    INSERT INTO facts_fts(rowid, statement) VALUES (NEW.rowid, NEW.statement);
END;
CREATE TRIGGER trg_facts_ad_fts AFTER DELETE ON facts BEGIN
    INSERT INTO facts_fts(facts_fts, rowid, statement) VALUES ('delete', OLD.rowid, OLD.statement);
END;
CREATE TRIGGER trg_events_ai_fts AFTER INSERT ON events BEGIN
    INSERT INTO events_fts(rowid, text) VALUES (NEW.rowid, NEW.text);
END;
CREATE TRIGGER trg_events_ad_fts AFTER DELETE ON events BEGIN
    INSERT INTO events_fts(events_fts, rowid, text) VALUES ('delete', OLD.rowid, OLD.text);
END;

-- ============================================================ 受众快照派生（INV-1，§4.5）
CREATE TRIGGER trg_events_ai_audience AFTER INSERT ON events BEGIN
    INSERT INTO event_audience(event_id, seat_id) SELECT NEW.id, value FROM json_each(NEW.audience_json);
END;

-- ============================================================ 不可变触发器（INV-6，§4.4）
CREATE TRIGGER trg_events_bu_immutable BEFORE UPDATE ON events BEGIN
    SELECT RAISE(ABORT, 'ERR:E_ACT_NOT_DRAFT:events');
END;
CREATE TRIGGER trg_events_bd_committed BEFORE DELETE ON events
    WHEN OLD.act_id IN (SELECT id FROM v_act_committed) BEGIN
    SELECT RAISE(ABORT, 'ERR:E_ACT_NOT_DRAFT:events');
END;
CREATE TRIGGER trg_event_audience_bu BEFORE UPDATE ON event_audience BEGIN
    SELECT RAISE(ABORT, 'ERR:E_ACT_NOT_DRAFT:event_audience');
END;
CREATE TRIGGER trg_event_audience_bd_committed BEFORE DELETE ON event_audience
    WHEN (SELECT act_id FROM events WHERE id = OLD.event_id) IN (SELECT id FROM v_act_committed) BEGIN
    SELECT RAISE(ABORT, 'ERR:E_ACT_NOT_DRAFT:event_audience');
END;

-- ActRecord：定稿后只有 is_key_act 可变
CREATE TRIGGER trg_act_records_bu_committed
    BEFORE UPDATE OF kind, direction_json, present_seat_ids_json, plan_json, summary_json, usage_json ON act_records
    WHEN OLD.act_id IN (SELECT id FROM v_act_committed) BEGIN
    SELECT RAISE(ABORT, 'ERR:E_ACT_NOT_DRAFT:act_records');
END;

CREATE TRIGGER trg_acts_bu_structure BEFORE UPDATE OF parent_act_id, depth, channel_id ON acts BEGIN
    SELECT RAISE(ABORT, 'ERR:E_IMMUTABLE:acts');
END;
CREATE TRIGGER trg_acts_bu_committed BEFORE UPDATE ON acts WHEN OLD.status = 'committed' BEGIN
    SELECT RAISE(ABORT, 'ERR:E_ACT_NOT_DRAFT:acts');
END;
CREATE TRIGGER trg_acts_bd_committed BEFORE DELETE ON acts WHEN OLD.status = 'committed' BEGIN
    SELECT RAISE(ABORT, 'ERR:E_ACT_NOT_DRAFT:acts');
END;

CREATE TRIGGER trg_sub_channels_bu_committed BEFORE UPDATE ON sub_channels
    WHEN OLD.act_id IN (SELECT id FROM v_act_committed) BEGIN
    SELECT RAISE(ABORT, 'ERR:E_ACT_NOT_DRAFT:sub_channels');
END;
CREATE TRIGGER trg_sub_channels_bd_committed BEFORE DELETE ON sub_channels
    WHEN OLD.act_id IN (SELECT id FROM v_act_committed) BEGIN
    SELECT RAISE(ABORT, 'ERR:E_ACT_NOT_DRAFT:sub_channels');
END;
CREATE TRIGGER trg_sub_channel_members_bd_committed BEFORE DELETE ON sub_channel_members
    WHEN (SELECT act_id FROM sub_channels WHERE id = OLD.sub_channel_id) IN (SELECT id FROM v_act_committed) BEGIN
    SELECT RAISE(ABORT, 'ERR:E_ACT_NOT_DRAFT:sub_channel_members');
END;

-- facts：只有 knowledge_scope / presentation / tags_json 可改
CREATE TRIGGER trg_facts_bu_content
    BEFORE UPDATE OF world_id, statement, statement_hash, structured_json, layer, channel_id, born_act_id,
                     prov_kind, prov_author_role, prov_source_event_ids_json, prov_source_fact_id,
                     prov_source_candidate_id, prov_import_job_id, prov_import_source_id, revision_of ON facts BEGIN
    SELECT RAISE(ABORT, 'ERR:E_IMMUTABLE:facts');
END;
CREATE TRIGGER trg_facts_bd BEFORE DELETE ON facts
    WHEN (OLD.born_act_id IS NULL OR OLD.born_act_id IN (SELECT id FROM v_act_committed))
     AND OLD.world_id NOT IN (SELECT world_id FROM _purge_worlds) BEGIN
    SELECT RAISE(ABORT, 'ERR:E_IMMUTABLE:facts');
END;
CREATE TRIGGER trg_fact_terminations_bu BEFORE UPDATE ON fact_terminations BEGIN
    SELECT RAISE(ABORT, 'ERR:E_IMMUTABLE:fact_terminations');
END;
CREATE TRIGGER trg_fact_terminations_bd BEFORE DELETE ON fact_terminations
    WHEN (OLD.act_id IS NULL OR OLD.act_id IN (SELECT id FROM v_act_committed))
     AND (SELECT world_id FROM facts WHERE id = OLD.fact_id) NOT IN (SELECT world_id FROM _purge_worlds) BEGIN
    SELECT RAISE(ABORT, 'ERR:E_IMMUTABLE:fact_terminations');
END;

-- 素材：出处与内容不可改
CREATE TRIGGER trg_media_assets_bu_provenance
    BEFORE UPDATE OF blob_ref, mime, size_bytes, kind, prov_kind, prov_json, world_id ON media_assets BEGIN
    SELECT RAISE(ABORT, 'ERR:E_IMMUTABLE:media_assets');
END;

-- tip 只能前移到 parent == 旧 tip 的幕
CREATE TRIGGER trg_branches_bu_tip_backward BEFORE UPDATE OF tip_act_id ON branches
    WHEN NEW.tip_act_id IS NOT NULL AND OLD.tip_act_id IS NOT NULL
     AND NEW.tip_act_id IS NOT OLD.tip_act_id
     AND (SELECT parent_act_id FROM acts WHERE id = NEW.tip_act_id) IS NOT OLD.tip_act_id BEGIN
    SELECT RAISE(ABORT, 'ERR:E_TIP_MOVED:branches');
END;

-- ============================================================ 0040：导出 / 导入作业索引
CREATE INDEX IF NOT EXISTS idx_exports_status ON exports(status, created_at);
CREATE INDEX IF NOT EXISTS idx_imports_status ON imports(status, created_at);
CREATE INDEX IF NOT EXISTS idx_imports_world ON imports(world_id);
CREATE INDEX IF NOT EXISTS idx_import_items_dedupe ON import_items(job_id, dedupe_key);
CREATE INDEX IF NOT EXISTS idx_import_chunks_status ON import_chunks(job_id, status, idx);

-- ============================================================ Agent 档案（剧本级配置，不随分支变化）
CREATE TABLE agent_profiles (
    id              TEXT PRIMARY KEY,
    channel_id      TEXT NOT NULL REFERENCES channels(id) ON DELETE CASCADE,
    role            TEXT NOT NULL CHECK (role IN ('actor','director','narrator','summarizer','direction_assistant','driver')),
    seat_id         TEXT REFERENCES seats(id) ON DELETE CASCADE,
    worldview       TEXT NOT NULL DEFAULT '',
    style           TEXT NOT NULL DEFAULT '',
    instructions    TEXT NOT NULL DEFAULT '',
    tools_json      TEXT NOT NULL DEFAULT '[]' CHECK (json_valid(tools_json) AND json_type(tools_json) = 'array'),
    monologue_json  TEXT NOT NULL CHECK (json_valid(monologue_json)),
    max_tool_calls  INTEGER NOT NULL DEFAULT 4 CHECK (max_tool_calls BETWEEN 0 AND 16),
    version         INTEGER NOT NULL DEFAULT 1 CHECK (version >= 1),
    created_at      TEXT NOT NULL,
    updated_at      TEXT NOT NULL,
    CHECK ((role = 'actor') = (seat_id IS NOT NULL))
);
CREATE UNIQUE INDEX uq_agent_profiles_seat ON agent_profiles(channel_id, seat_id) WHERE seat_id IS NOT NULL;
CREATE UNIQUE INDEX uq_agent_profiles_role ON agent_profiles(channel_id, role) WHERE seat_id IS NULL;

-- ============================================================ Agent 调用记录（无外键：与账本同理，被引用对象删除后仍可查）
CREATE TABLE agent_traces (
    id                    TEXT PRIMARY KEY,
    profile_id            TEXT,
    profile_version       INTEGER,
    channel_id            TEXT,
    role                  TEXT NOT NULL,
    seat_id               TEXT,
    run_id                TEXT,
    act_id                TEXT,
    purpose               TEXT NOT NULL,
    outcome               TEXT NOT NULL CHECK (outcome IN ('ok','failed','cancelled')),
    dry_run               INTEGER NOT NULL DEFAULT 0 CHECK (dry_run IN (0, 1)),
    tool_calls_json       TEXT NOT NULL DEFAULT '[]' CHECK (json_valid(tool_calls_json)),
    inner_monologues_json TEXT NOT NULL DEFAULT '[]' CHECK (json_valid(inner_monologues_json)),
    output_json           TEXT CHECK (output_json IS NULL OR json_valid(output_json)),
    messages_json         TEXT CHECK (messages_json IS NULL OR json_valid(messages_json)),
    requests              INTEGER NOT NULL DEFAULT 0,
    tokens_in             INTEGER NOT NULL DEFAULT 0,
    tokens_out            INTEGER NOT NULL DEFAULT 0,
    cost_usd_micros       INTEGER NOT NULL DEFAULT 0,
    error                 TEXT,
    started_at            TEXT NOT NULL,
    ended_at              TEXT NOT NULL
);
CREATE INDEX idx_agent_traces_channel ON agent_traces(channel_id, started_at);
CREATE INDEX idx_agent_traces_run ON agent_traces(run_id);
CREATE INDEX idx_agent_traces_act ON agent_traces(act_id);
