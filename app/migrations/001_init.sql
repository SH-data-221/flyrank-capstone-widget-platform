-- 001: tenants, widgets, submissions
CREATE TABLE tenants (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    name          TEXT NOT NULL,
    api_key_hash  TEXT NOT NULL UNIQUE,
    created_at    TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now'))
);

CREATE TABLE widgets (
    id               TEXT PRIMARY KEY,                 -- public slug, e.g. w_3f9a1c2b
    tenant_id        INTEGER NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
    type             TEXT NOT NULL CHECK (type IN ('signup', 'contact')),
    title            TEXT NOT NULL,
    description      TEXT NOT NULL DEFAULT '',
    button_text      TEXT NOT NULL DEFAULT 'Submit',
    fields           TEXT NOT NULL,                    -- JSON list of {name, label, type, required, max_length}
    allowed_origins  TEXT NOT NULL DEFAULT '[]',       -- JSON list; empty = any origin
    display          TEXT NOT NULL DEFAULT '{}',       -- JSON: {theme, position}
    webhook_url      TEXT,
    version          INTEGER NOT NULL DEFAULT 1,       -- bumped on every update, part of the config ETag
    created_at       TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')),
    updated_at       TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now'))
);
CREATE INDEX idx_widgets_tenant ON widgets(tenant_id);

CREATE TABLE submissions (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    widget_id        TEXT NOT NULL REFERENCES widgets(id) ON DELETE CASCADE,
    tenant_id        INTEGER NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
    idempotency_key  TEXT NOT NULL,
    data             TEXT NOT NULL,                    -- JSON of validated fields only
    ip_hash          TEXT NOT NULL,
    origin           TEXT,
    country          TEXT,
    city             TEXT,
    geo_provider     TEXT,                             -- which provider answered, NULL if none did
    created_at       TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')),
    UNIQUE (widget_id, idempotency_key)
);
CREATE INDEX idx_submissions_tenant_created ON submissions(tenant_id, created_at);
CREATE INDEX idx_submissions_widget_created ON submissions(widget_id, created_at);
