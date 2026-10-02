-- agents（design/10-backend/20-agents.md §5 / §6；agents 段 0070–0079）
-- 1) events.kind 加 'inner_monologue'：SQLite 改不了 CHECK，只能重建表（迁移器在外键关闭下执行本文件）。
--    rowid 原样保留（events_fts 是 content='events' 的外部内容表，按 rowid 对齐）。
-- 2) agent_profiles（结构与元数据类）与 agent_traces（缓存与支撑类，可清空）。

PRAGMA legacy_alter_table = ON;

CREATE TABLE events_new (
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

INSERT INTO events_new(rowid, id, channel_id, sub_channel_id, act_id, seq, kind, author_kind, author_seat_id, text,
                       structured_json, audience_json, run_id, created_at)
SELECT rowid, id, channel_id, sub_channel_id, act_id, seq, kind, author_kind, author_seat_id, text,
       structured_json, audience_json, run_id, created_at
FROM events;

DROP TABLE events;
ALTER TABLE events_new RENAME TO events;

CREATE UNIQUE INDEX uq_events_act_seq ON events(act_id, seq);
CREATE INDEX idx_events_channel_act ON events(channel_id, act_id, seq);
CREATE INDEX idx_events_sub ON events(sub_channel_id);
CREATE INDEX idx_events_run ON events(run_id);

CREATE TRIGGER trg_events_ai_fts AFTER INSERT ON events BEGIN
    INSERT INTO events_fts(rowid, text) VALUES (NEW.rowid, NEW.text);
END;
CREATE TRIGGER trg_events_ad_fts AFTER DELETE ON events BEGIN
    INSERT INTO events_fts(events_fts, rowid, text) VALUES ('delete', OLD.rowid, OLD.text);
END;
CREATE TRIGGER trg_events_ai_audience AFTER INSERT ON events BEGIN
    INSERT INTO event_audience(event_id, seat_id) SELECT NEW.id, value FROM json_each(NEW.audience_json);
END;
CREATE TRIGGER trg_events_bu_immutable BEFORE UPDATE ON events BEGIN
    SELECT RAISE(ABORT, 'ERR:E_ACT_NOT_DRAFT:events');
END;
CREATE TRIGGER trg_events_bd_committed BEFORE DELETE ON events
    WHEN OLD.act_id IN (SELECT id FROM v_act_committed) BEGIN
    SELECT RAISE(ABORT, 'ERR:E_ACT_NOT_DRAFT:events');
END;

PRAGMA legacy_alter_table = OFF;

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
