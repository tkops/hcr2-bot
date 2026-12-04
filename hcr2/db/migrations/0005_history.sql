-- "Heute vor X Jahren" for the morning post: one positive event tied to a calendar day.
--
-- Like the quotes, the events are versioned in data/history/*.json and copied in by
-- `quote sync`, so the id comes from the file. `day` is MM-DD; an event belongs to
-- that day every year. A separate post table rather than a column on quote_post
-- keeps this migration free of ALTER TABLE, which has no IF NOT EXISTS.
CREATE TABLE IF NOT EXISTS history_event (
    id INTEGER PRIMARY KEY,
    day TEXT NOT NULL CHECK(length(day) = 5),
    year INTEGER NOT NULL,
    text TEXT NOT NULL,
    source_url TEXT NOT NULL,
    active INTEGER NOT NULL DEFAULT 1 CHECK(active IN (0, 1)),
    created_at TEXT DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS idx_history_event_day ON history_event(day);

CREATE TABLE IF NOT EXISTS history_post (
    post_date TEXT PRIMARY KEY,
    event_id INTEGER NOT NULL,
    FOREIGN KEY (event_id) REFERENCES history_event(id) ON DELETE RESTRICT
);
