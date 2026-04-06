-- Gary Database Schema v1.0

CREATE TABLE IF NOT EXISTS entries (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    type TEXT NOT NULL,
    title TEXT NOT NULL,
    body TEXT,
    structured TEXT,  -- JSON
    tags TEXT DEFAULT '[]',  -- JSON array, user-facing organizational tags
    sensitivity INTEGER NOT NULL DEFAULT 2,
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);

CREATE TABLE IF NOT EXISTS schedules (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    entry_id INTEGER NOT NULL,
    type TEXT NOT NULL,
    cron_expr TEXT,
    next_fire TEXT,  -- ISO 8601
    timezone TEXT,
    remind_before TEXT,
    synced_to TEXT,
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    FOREIGN KEY (entry_id) REFERENCES entries(id) ON DELETE CASCADE
);

-- Known tags: user-facing organizational vocabulary.
-- Tags are separate from entries.type (which is skill-assigned, drives extraction).
-- Tags are for the user's mental model; type is for gary's processing logic.
CREATE TABLE IF NOT EXISTS tags (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE,
    usage_count INTEGER NOT NULL DEFAULT 0,
    suggested_by TEXT NOT NULL DEFAULT 'llm',  -- 'llm' or 'user'
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);

-- Tracks tag suggestion accuracy: did the user accept, edit, or replace?
CREATE TABLE IF NOT EXISTS tag_corrections (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    entry_id INTEGER NOT NULL,
    suggested TEXT NOT NULL,  -- JSON array of LLM-suggested tags
    accepted TEXT NOT NULL,   -- JSON array of final tags after user input
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    FOREIGN KEY (entry_id) REFERENCES entries(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS rules (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    text TEXT NOT NULL,
    type TEXT NOT NULL,
    structured TEXT,  -- JSON
    sensitivity INTEGER NOT NULL DEFAULT 2,
    active INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);

CREATE TABLE IF NOT EXISTS undo_stack (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    action_type TEXT NOT NULL,
    inverse_sql TEXT,
    entry_snapshot TEXT,  -- JSON
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);

CREATE TABLE IF NOT EXISTS config (
    key TEXT PRIMARY KEY,
    value TEXT
);

CREATE TABLE IF NOT EXISTS relation_aliases (
    alias     TEXT PRIMARY KEY,
    canonical TEXT NOT NULL
);

-- Seed common aliases
INSERT OR IGNORE INTO relation_aliases (alias, canonical) VALUES
    ('attended', 'attended'),
    ('went_to', 'attended'),
    ('was_at', 'attended'),
    ('paid_with', 'paid_with'),
    ('purchased_with', 'paid_with'),
    ('charged_to', 'paid_with'),
    ('purchased_at', 'purchased_at'),
    ('bought_at', 'purchased_at'),
    ('purchased_for', 'purchased_for'),
    ('bought_for', 'purchased_for'),
    ('maintained', 'maintained'),
    ('serviced', 'maintained'),
    ('repaired', 'maintained'),
    ('belongs_to', 'belongs_to'),
    ('part_of', 'belongs_to'),
    ('related_to', 'related_to');

CREATE TABLE IF NOT EXISTS privacy_audit (
    id                INTEGER PRIMARY KEY AUTOINCREMENT,
    action            TEXT NOT NULL,
    provider          TEXT NOT NULL,
    sensitivity_level INTEGER NOT NULL DEFAULT 0,
    reason            TEXT,
    user_decision     TEXT NOT NULL,
    created_at        TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);

CREATE INDEX IF NOT EXISTS idx_privacy_audit_created ON privacy_audit(created_at);

-- Indexes
CREATE INDEX IF NOT EXISTS idx_entries_type ON entries(type);
CREATE INDEX IF NOT EXISTS idx_schedules_next_fire ON schedules(next_fire);
CREATE INDEX IF NOT EXISTS idx_schedules_entry_id ON schedules(entry_id);
CREATE INDEX IF NOT EXISTS idx_tags_name ON tags(name);
CREATE INDEX IF NOT EXISTS idx_tag_corrections_entry ON tag_corrections(entry_id);
