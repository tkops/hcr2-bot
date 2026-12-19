-- Who was named in a team-chat recap, per match.
--
-- The recap praises a few players after every match, and without a memory of it the
-- same strong drivers are named every time. With this the fact sheet can say who has
-- not been named for a while, so that over a month almost everybody gets a mention.
--
-- Written only after the text was actually posted (`match recap --praised`), so a
-- discarded draft does not count. ON DELETE CASCADE, unlike matchscore: this is
-- bookkeeping about a post, not result data - it means nothing without its match.
CREATE TABLE IF NOT EXISTS praise (
    match_id INTEGER NOT NULL,
    player_id INTEGER NOT NULL,
    created_at TEXT DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (match_id, player_id),
    FOREIGN KEY (match_id) REFERENCES match(id) ON DELETE CASCADE,
    FOREIGN KEY (player_id) REFERENCES players(id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_praise_player ON praise(player_id);
