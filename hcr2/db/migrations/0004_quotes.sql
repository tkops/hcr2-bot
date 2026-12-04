-- Quote of the day for the team chat.
--
-- The quotes themselves are versioned in data/quotes/*.json and copied in by
-- `quote sync`; the file is the source of truth, so `quote.id` is assigned there
-- and not by SQLite. That keeps an id stable across dev and prod, which have
-- separate databases, and lets a typo fix in the file keep the usage history.
-- A quote removed from the files is deactivated, never deleted.
CREATE TABLE IF NOT EXISTS quote (
    id INTEGER PRIMARY KEY,
    text TEXT NOT NULL,
    original TEXT,
    lang TEXT NOT NULL,
    author TEXT NOT NULL,
    author_info TEXT,
    source_url TEXT NOT NULL,
    translation TEXT NOT NULL CHECK(translation IN ('none', 'published', 'own')),
    category TEXT NOT NULL,
    active INTEGER NOT NULL DEFAULT 1 CHECK(active IN (0, 1)),
    created_at TEXT DEFAULT CURRENT_TIMESTAMP
);

-- One row per day, which is what makes the post idempotent: a bot restart on the
-- same day gets the same quote back and sees from posted_at that it already went
-- out. post_date is the local date, posted_at a UTC timestamp.
CREATE TABLE IF NOT EXISTS quote_post (
    post_date TEXT PRIMARY KEY,
    quote_id INTEGER NOT NULL,
    posted_at TEXT,
    FOREIGN KEY (quote_id) REFERENCES quote(id) ON DELETE RESTRICT
);

CREATE INDEX IF NOT EXISTS idx_quote_post_quote ON quote_post(quote_id);
