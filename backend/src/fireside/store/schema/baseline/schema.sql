CREATE TABLE agent_traces (
    id TEXT NOT NULL,
    role TEXT NOT NULL,
    purpose TEXT NOT NULL,
    outcome TEXT NOT NULL,
    started_at TEXT NOT NULL,
    ended_at TEXT NOT NULL,
    game_id TEXT,
    seat_id TEXT,
    tool_calls_json TEXT DEFAULT '[]' NOT NULL,
    output_json TEXT,
    messages_json TEXT,
    requests INTEGER DEFAULT 0 NOT NULL,
    tokens_in INTEGER DEFAULT 0 NOT NULL,
    tokens_out INTEGER DEFAULT 0 NOT NULL,
    cost_usd_micros INTEGER DEFAULT 0 NOT NULL,
    error TEXT,
    loop TEXT,
    requested_model TEXT,
    model TEXT,
    cost_unknown INTEGER DEFAULT 0 NOT NULL,
    CONSTRAINT pk_agent_traces PRIMARY KEY (id),
    CONSTRAINT ck_agent_traces_outcome CHECK (outcome IN ('ok','failed','cancelled')),
    CONSTRAINT ck_agent_traces_tool_calls_json CHECK (json_valid(tool_calls_json)),
    CONSTRAINT ck_agent_traces_output_json CHECK (output_json IS NULL OR json_valid(output_json)),
    CONSTRAINT ck_agent_traces_messages_json CHECK (messages_json IS NULL OR json_valid(messages_json))
);

CREATE INDEX idx_agent_traces_game ON agent_traces (game_id, started_at);

CREATE TABLE llm_usage (
    id TEXT NOT NULL,
    ts TEXT NOT NULL,
    purpose TEXT NOT NULL,
    provider TEXT NOT NULL,
    model TEXT NOT NULL,
    outcome TEXT NOT NULL,
    tokens_in INTEGER DEFAULT 0 NOT NULL,
    tokens_out INTEGER DEFAULT 0 NOT NULL,
    tokens_cache_read INTEGER DEFAULT 0 NOT NULL,
    cost_usd_micros INTEGER DEFAULT 0 NOT NULL,
    cost_unknown INTEGER DEFAULT 0 NOT NULL,
    latency_ms INTEGER DEFAULT 0 NOT NULL,
    world_id TEXT,
    game_id TEXT,
    seat_id TEXT,
    job_id TEXT,
    trace_id TEXT,
    CONSTRAINT pk_llm_usage PRIMARY KEY (id),
    CONSTRAINT ck_llm_usage_outcome CHECK (outcome IN ('ok','repaired','failed','cancelled'))
);

CREATE INDEX idx_usage_game_ts ON llm_usage (game_id, ts);

CREATE INDEX idx_usage_job ON llm_usage (job_id);

CREATE INDEX idx_usage_purpose_ts ON llm_usage (purpose, ts);

CREATE INDEX idx_usage_world_ts ON llm_usage (world_id, ts);

CREATE TABLE principals (
    id TEXT NOT NULL,
    kind TEXT NOT NULL,
    created_at TEXT NOT NULL,
    display_name TEXT DEFAULT '' NOT NULL,
    avatar_ref TEXT,
    CONSTRAINT pk_principals PRIMARY KEY (id),
    CONSTRAINT ck_principals_kind CHECK (kind IN ('owner','guest'))
);

CREATE UNIQUE INDEX uq_principals_owner ON principals (kind) WHERE kind = 'owner';

CREATE TABLE rule_snapshots (
    id TEXT NOT NULL,
    system TEXT NOT NULL,
    fingerprint TEXT NOT NULL,
    title TEXT NOT NULL,
    content_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    CONSTRAINT pk_rule_snapshots PRIMARY KEY (id),
    CONSTRAINT uq_rule_snapshots_fingerprint UNIQUE (fingerprint)
);

CREATE TABLE settings (
    "key" TEXT NOT NULL,
    value_json TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    CONSTRAINT pk_settings PRIMARY KEY ("key"),
    CONSTRAINT ck_settings_value_json CHECK (json_valid(value_json))
);

CREATE TABLE worlds (
    id TEXT NOT NULL,
    name TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    rules TEXT NOT NULL,
    description TEXT DEFAULT '' NOT NULL,
    kind TEXT DEFAULT 'world' NOT NULL,
    origin_kind TEXT DEFAULT 'blank' NOT NULL,
    origin_source_ref TEXT,
    license_note TEXT,
    file_tree_json TEXT DEFAULT '[]' NOT NULL,
    CONSTRAINT pk_worlds PRIMARY KEY (id),
    CONSTRAINT ck_worlds_kind CHECK (kind IN ('world','module','rule')),
    CONSTRAINT ck_worlds_origin_kind CHECK (origin_kind IN ('blank','sample','imported','forked'))
);

CREATE TABLE documents (
    id TEXT NOT NULL,
    container_id TEXT NOT NULL,
    name TEXT NOT NULL,
    doc_type TEXT NOT NULL,
    aliases_json TEXT NOT NULL,
    summary TEXT NOT NULL,
    avatar_ref TEXT,
    attributes_json TEXT NOT NULL,
    body_markdown TEXT NOT NULL,
    body_yjs BLOB NOT NULL,
    CONSTRAINT pk_documents PRIMARY KEY (id),
    CONSTRAINT fk_documents_container_id_worlds FOREIGN KEY(container_id) REFERENCES worlds (id) ON DELETE CASCADE
);

CREATE UNIQUE INDEX uq_document_name ON documents (container_id, name);

CREATE TABLE media_assets (
    id TEXT NOT NULL,
    kind TEXT NOT NULL,
    role TEXT NOT NULL,
    blob_ref TEXT NOT NULL,
    mime TEXT NOT NULL,
    size_bytes INTEGER NOT NULL,
    prov_kind TEXT NOT NULL,
    prov_json TEXT NOT NULL,
    data_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    world_id TEXT,
    status TEXT DEFAULT 'active' NOT NULL,
    CONSTRAINT pk_media_assets PRIMARY KEY (id),
    CONSTRAINT ck_media_assets_kind CHECK (kind IN ('image','audio')),
    CONSTRAINT ck_media_assets_role CHECK (role IN ('portrait','scene','cover','bgm','ambience','sfx','voice','reference','other')),
    CONSTRAINT ck_media_assets_prov_kind CHECK (prov_kind IN ('uploaded','generated','imported','sample')),
    CONSTRAINT ck_media_assets_prov_json CHECK (json_valid(prov_json)),
    CONSTRAINT ck_media_assets_status CHECK (status IN ('active','archived')),
    CONSTRAINT ck_media_assets_data_json CHECK (json_valid(data_json)),
    CONSTRAINT fk_media_assets_world_id_worlds FOREIGN KEY(world_id) REFERENCES worlds (id) ON DELETE SET NULL
);

CREATE INDEX idx_media_blob ON media_assets (world_id, blob_ref);

CREATE INDEX idx_media_world ON media_assets (world_id, kind, status);

CREATE TABLE modules (
    id TEXT NOT NULL,
    world_id TEXT NOT NULL,
    title TEXT NOT NULL,
    seed TEXT NOT NULL,
    cast_json TEXT NOT NULL,
    revision INTEGER NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    source_world_id TEXT,
    rules TEXT DEFAULT '' NOT NULL,
    CONSTRAINT pk_modules PRIMARY KEY (id),
    CONSTRAINT ck_modules_revision CHECK (revision >= 1),
    CONSTRAINT ck_modules_title CHECK (length(trim(title)) > 0),
    CONSTRAINT ck_modules_cast_json CHECK (json_valid(cast_json)),
    CONSTRAINT uq_modules_world_id UNIQUE (world_id),
    CONSTRAINT fk_modules_world_id_worlds FOREIGN KEY(world_id) REFERENCES worlds (id)
);

CREATE TABLE rules (
    system TEXT NOT NULL,
    world_id TEXT NOT NULL,
    title TEXT NOT NULL,
    doc_types_json TEXT NOT NULL,
    active_snapshot_id TEXT,
    CONSTRAINT pk_rules PRIMARY KEY (system),
    CONSTRAINT uq_rules_world_id UNIQUE (world_id),
    CONSTRAINT fk_rules_world_id_worlds FOREIGN KEY(world_id) REFERENCES worlds (id),
    CONSTRAINT fk_rules_active_snapshot_id_rule_snapshots FOREIGN KEY(active_snapshot_id) REFERENCES rule_snapshots (id)
);

CREATE TABLE authoring_sessions (
    id TEXT NOT NULL,
    world_id TEXT NOT NULL,
    module_id TEXT,
    title TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    CONSTRAINT pk_authoring_sessions PRIMARY KEY (id),
    CONSTRAINT fk_authoring_sessions_world_id_worlds FOREIGN KEY(world_id) REFERENCES worlds (id) ON DELETE CASCADE,
    CONSTRAINT fk_authoring_sessions_module_id_modules FOREIGN KEY(module_id) REFERENCES modules (id) ON DELETE CASCADE
);

CREATE INDEX ix_authoring_sessions_module_id ON authoring_sessions (module_id);

CREATE INDEX ix_authoring_sessions_world_id ON authoring_sessions (world_id);

CREATE TABLE module_versions (
    id TEXT NOT NULL,
    module_id TEXT NOT NULL,
    number INTEGER NOT NULL,
    label TEXT NOT NULL,
    fingerprint TEXT NOT NULL,
    content_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    CONSTRAINT pk_module_versions PRIMARY KEY (id),
    CONSTRAINT ck_module_versions_number CHECK (number >= 1),
    CONSTRAINT ck_module_versions_content_json CHECK (json_valid(content_json)),
    CONSTRAINT uq_module_versions_number UNIQUE (module_id, number),
    CONSTRAINT fk_module_versions_module_id_modules FOREIGN KEY(module_id) REFERENCES modules (id) ON DELETE CASCADE
);

CREATE TABLE sample_installs (
    name TEXT NOT NULL,
    module_id TEXT NOT NULL,
    module_version_id TEXT NOT NULL,
    version TEXT NOT NULL,
    installed_at TEXT NOT NULL,
    CONSTRAINT pk_sample_installs PRIMARY KEY (name),
    CONSTRAINT fk_sample_installs_module_id_modules FOREIGN KEY(module_id) REFERENCES modules (id) ON DELETE CASCADE
);

CREATE TABLE authoring_proposals (
    id TEXT NOT NULL,
    world_id TEXT NOT NULL,
    module_id TEXT,
    target_json TEXT,
    session_id TEXT,
    status TEXT NOT NULL,
    summary TEXT NOT NULL,
    operations_json TEXT NOT NULL,
    citations_json TEXT NOT NULL,
    base_revision TEXT NOT NULL,
    revision INTEGER NOT NULL,
    applied_operation_indexes_json TEXT NOT NULL,
    result_ids_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    resolved_at TEXT,
    CONSTRAINT pk_authoring_proposals PRIMARY KEY (id),
    CONSTRAINT ck_authoring_proposals_status CHECK (status IN ('pending','applied','rejected')),
    CONSTRAINT ck_authoring_proposals_revision CHECK (revision >= 0),
    CONSTRAINT ck_authoring_proposals_operations_json CHECK (json_valid(operations_json)),
    CONSTRAINT ck_authoring_proposals_citations_json CHECK (json_valid(citations_json)),
    CONSTRAINT ck_authoring_proposals_applied_operation_indexes_json CHECK (json_valid(applied_operation_indexes_json)),
    CONSTRAINT ck_authoring_proposals_result_ids_json CHECK (json_valid(result_ids_json)),
    CONSTRAINT ck_authoring_proposals_target_json CHECK (target_json IS NULL OR json_valid(target_json)),
    CONSTRAINT fk_authoring_proposals_world_id_worlds FOREIGN KEY(world_id) REFERENCES worlds (id) ON DELETE CASCADE,
    CONSTRAINT fk_authoring_proposals_module_id_modules FOREIGN KEY(module_id) REFERENCES modules (id) ON DELETE CASCADE,
    CONSTRAINT fk_authoring_proposals_session_id_authoring_sessions FOREIGN KEY(session_id) REFERENCES authoring_sessions (id) ON DELETE CASCADE
);

CREATE INDEX ix_authoring_proposals_module_id ON authoring_proposals (module_id);

CREATE INDEX ix_authoring_proposals_session_id ON authoring_proposals (session_id);

CREATE INDEX ix_authoring_proposals_world_id ON authoring_proposals (world_id);

CREATE TABLE games (
    id TEXT NOT NULL,
    module_id TEXT NOT NULL,
    module_version_id TEXT NOT NULL,
    title TEXT NOT NULL,
    rules TEXT NOT NULL,
    status TEXT NOT NULL,
    pace TEXT NOT NULL,
    scene_group TEXT NOT NULL,
    scenes TEXT NOT NULL,
    "plan" TEXT NOT NULL,
    pending_speakers_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    pending_roll_json TEXT,
    rule_snapshot_id TEXT,
    client_key TEXT,
    CONSTRAINT pk_games PRIMARY KEY (id),
    CONSTRAINT ck_games_status CHECK (status IN ('active','ended')),
    CONSTRAINT ck_games_pace CHECK (pace IN ('free','turns','paused')),
    CONSTRAINT ck_games_pending_speakers_json CHECK (json_valid(pending_speakers_json)),
    CONSTRAINT ck_games_pending_roll_json CHECK (pending_roll_json IS NULL OR json_valid(pending_roll_json)),
    CONSTRAINT fk_games_module_version_id_module_versions FOREIGN KEY(module_version_id) REFERENCES module_versions (id),
    CONSTRAINT fk_games_rule_snapshot_id_rule_snapshots FOREIGN KEY(rule_snapshot_id) REFERENCES rule_snapshots (id)
);

CREATE INDEX idx_games_module ON games (module_id);

CREATE UNIQUE INDEX uq_games_client_key ON games (client_key);

CREATE TABLE authoring_messages (
    id TEXT NOT NULL,
    session_id TEXT NOT NULL,
    role TEXT NOT NULL,
    content TEXT NOT NULL,
    proposal_id TEXT,
    citations_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    target_json TEXT,
    CONSTRAINT pk_authoring_messages PRIMARY KEY (id),
    CONSTRAINT ck_authoring_messages_role CHECK (role IN ('user','assistant')),
    CONSTRAINT ck_authoring_messages_citations_json CHECK (json_valid(citations_json)),
    CONSTRAINT ck_authoring_messages_target_json CHECK (target_json IS NULL OR json_valid(target_json)),
    CONSTRAINT fk_authoring_messages_session_id_authoring_sessions FOREIGN KEY(session_id) REFERENCES authoring_sessions (id) ON DELETE CASCADE,
    CONSTRAINT fk_authoring_messages_proposal_id_authoring_proposals FOREIGN KEY(proposal_id) REFERENCES authoring_proposals (id) ON DELETE SET NULL
);

CREATE INDEX ix_authoring_messages_session_id ON authoring_messages (session_id);

CREATE TABLE game_events (
    id TEXT NOT NULL,
    game_id TEXT NOT NULL,
    seq INTEGER NOT NULL,
    kind TEXT NOT NULL,
    text TEXT NOT NULL,
    visibility_json TEXT NOT NULL,
    detail_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    author_seat_id TEXT,
    client_key TEXT,
    CONSTRAINT pk_game_events PRIMARY KEY (id),
    CONSTRAINT ck_game_events_kind CHECK (kind IN ('narration','speech','action','roll','state','scene','whisper','reveal','system','note','ooc','calculation')),
    CONSTRAINT ck_game_events_seq CHECK (seq >= 1),
    CONSTRAINT ck_game_events_visibility_json CHECK (json_valid(visibility_json)),
    CONSTRAINT ck_game_events_detail_json CHECK (json_valid(detail_json)),
    CONSTRAINT uq_game_events_seq UNIQUE (game_id, seq),
    CONSTRAINT uq_game_events_client_key UNIQUE (game_id, client_key),
    CONSTRAINT fk_game_events_game_id_games FOREIGN KEY(game_id) REFERENCES games (id) ON DELETE CASCADE
);

CREATE TABLE game_state (
    game_id TEXT NOT NULL,
    seat_key TEXT NOT NULL,
    "key" TEXT NOT NULL,
    value TEXT,
    updated_at TEXT NOT NULL,
    CONSTRAINT pk_game_state PRIMARY KEY (game_id, seat_key, "key"),
    CONSTRAINT fk_game_state_game_id_games FOREIGN KEY(game_id) REFERENCES games (id) ON DELETE CASCADE
);

CREATE TABLE seats (
    id TEXT NOT NULL,
    game_id TEXT NOT NULL,
    role TEXT NOT NULL,
    name TEXT NOT NULL,
    aliases_json TEXT NOT NULL,
    summary TEXT NOT NULL,
    body_markdown TEXT NOT NULL,
    note TEXT NOT NULL,
    model_id TEXT,
    goal TEXT NOT NULL,
    occupant_kind TEXT NOT NULL,
    occupant_name TEXT NOT NULL,
    scene_group TEXT,
    sort_order INTEGER NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    entity_id TEXT,
    avatar_ref TEXT,
    occupant_principal_id TEXT,
    CONSTRAINT pk_seats PRIMARY KEY (id),
    CONSTRAINT ck_seats_role CHECK (role IN ('gm','player','npc')),
    CONSTRAINT ck_seats_occupant_kind CHECK (occupant_kind IN ('ai','human')),
    CONSTRAINT ck_seats_aliases_json CHECK (json_valid(aliases_json)),
    CONSTRAINT fk_seats_game_id_games FOREIGN KEY(game_id) REFERENCES games (id) ON DELETE CASCADE
);

CREATE INDEX idx_seats_game ON seats (game_id, sort_order);

CREATE INDEX idx_seats_principal ON seats (occupant_principal_id);

CREATE UNIQUE INDEX uq_seats_controller ON seats (game_id, occupant_principal_id);

CREATE UNIQUE INDEX uq_seats_game_gm ON seats (game_id) WHERE role = 'gm';

CREATE TABLE sessions (
    token_hash TEXT NOT NULL,
    principal_id TEXT NOT NULL,
    expires_at TEXT NOT NULL,
    created_at TEXT NOT NULL,
    game_id TEXT,
    CONSTRAINT pk_sessions PRIMARY KEY (token_hash),
    CONSTRAINT fk_sessions_principal_id_principals FOREIGN KEY(principal_id) REFERENCES principals (id),
    CONSTRAINT fk_sessions_game_id_games FOREIGN KEY(game_id) REFERENCES games (id) ON DELETE CASCADE
);

CREATE INDEX idx_sessions_principal ON sessions (principal_id);

CREATE TABLE game_knowledge (
    id TEXT NOT NULL,
    game_id TEXT NOT NULL,
    seat_id TEXT NOT NULL,
    title TEXT NOT NULL,
    source TEXT NOT NULL,
    text TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    entity_id TEXT,
    client_key TEXT,
    CONSTRAINT pk_game_knowledge PRIMARY KEY (id),
    CONSTRAINT ck_game_knowledge_source CHECK (source IN ('self','revealed')),
    CONSTRAINT fk_game_knowledge_game_id_games FOREIGN KEY(game_id) REFERENCES games (id) ON DELETE CASCADE,
    CONSTRAINT fk_game_knowledge_seat_id_seats FOREIGN KEY(seat_id) REFERENCES seats (id) ON DELETE CASCADE
);

CREATE INDEX idx_game_knowledge_seat ON game_knowledge (seat_id);

CREATE UNIQUE INDEX uq_game_knowledge_client_key ON game_knowledge (game_id, client_key);

CREATE TABLE invites (
    id TEXT NOT NULL,
    game_id TEXT NOT NULL,
    seat_id TEXT NOT NULL,
    token_hash TEXT NOT NULL,
    expires_at TEXT NOT NULL,
    created_at TEXT NOT NULL,
    claimed_by TEXT,
    claimed_at TEXT,
    CONSTRAINT pk_invites PRIMARY KEY (id),
    CONSTRAINT fk_invites_game_id_games FOREIGN KEY(game_id) REFERENCES games (id) ON DELETE CASCADE,
    CONSTRAINT fk_invites_seat_id_seats FOREIGN KEY(seat_id) REFERENCES seats (id) ON DELETE CASCADE,
    CONSTRAINT uq_invites_token_hash UNIQUE (token_hash),
    CONSTRAINT fk_invites_claimed_by_principals FOREIGN KEY(claimed_by) REFERENCES principals (id)
);

CREATE TABLE seat_agent_sessions (
    seat_id TEXT NOT NULL,
    model_id TEXT NOT NULL,
    last_synced_seq INTEGER NOT NULL,
    messages_json TEXT NOT NULL,
    CONSTRAINT pk_seat_agent_sessions PRIMARY KEY (seat_id),
    CONSTRAINT ck_seat_agent_sessions_last_synced_seq CHECK (last_synced_seq >= 0),
    CONSTRAINT fk_seat_agent_sessions_seat_id_seats FOREIGN KEY(seat_id) REFERENCES seats (id) ON DELETE CASCADE
);

CREATE VIRTUAL TABLE rule_document_fts USING fts5(snapshot_id UNINDEXED, path, name, body_markdown);

CREATE TRIGGER immutable_module_versions BEFORE UPDATE ON module_versions
BEGIN
    SELECT RAISE(ABORT, 'ERR:E_IMMUTABLE:module_versions');
END;

CREATE TRIGGER immutable_game_events BEFORE UPDATE ON game_events
BEGIN
    SELECT RAISE(ABORT, 'ERR:E_IMMUTABLE:game_events');
END;

CREATE TRIGGER immutable_rule_snapshots BEFORE UPDATE ON rule_snapshots
BEGIN
    SELECT RAISE(ABORT, 'ERR:E_IMMUTABLE:rule_snapshots');
END;

CREATE TRIGGER immutable_media_content
BEFORE UPDATE OF blob_ref, mime, size_bytes, kind, prov_kind, prov_json ON media_assets
BEGIN
    SELECT RAISE(ABORT, 'ERR:E_IMMUTABLE:media_assets');
END;
