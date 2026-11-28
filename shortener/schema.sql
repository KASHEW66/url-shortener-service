CREATE TABLE IF NOT EXISTS links (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    code        TEXT    NOT NULL UNIQUE,
    target_url  TEXT    NOT NULL,
    created_at  TEXT    NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')),
    expires_at  TEXT,
    disabled    INTEGER NOT NULL DEFAULT 0,
    custom      INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS clicks (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    link_id     INTEGER NOT NULL REFERENCES links(id) ON DELETE CASCADE,
    clicked_at  TEXT    NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')),
    visitor     TEXT    NOT NULL,         -- salted hash of the IP, never the IP itself
    referrer    TEXT    NOT NULL DEFAULT '',
    device      TEXT    NOT NULL DEFAULT 'other'
);

CREATE INDEX IF NOT EXISTS idx_clicks_link ON clicks (link_id, clicked_at);
