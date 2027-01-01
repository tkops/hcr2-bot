-- Internal battle: small teams of four inside the team, one draw per team event.
--
-- The draw is stored, not recomputed: a player who joins mid-event or a later change
-- to the ratings must not reshuffle teams that are already racing. The standings are
-- not stored at all - they are summed from matchscore, so there is one truth.
--
-- `rating` and `source` keep what the draw was based on (the player's distance to the
-- match median, taken from the previous team event or, without a row there, from her
-- last matches), so "why was my team so strong?" can be answered later with the
-- numbers of that day rather than today's.
--
-- ON DELETE CASCADE throughout, like praise: this is bookkeeping about a draw, not
-- result data. The scores it is measured by live in matchscore and stay guarded there.
BEGIN;

CREATE TABLE IF NOT EXISTS battle (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    teamevent_id INTEGER NOT NULL UNIQUE,
    basis_teamevent_id INTEGER,
    created_at TEXT DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (teamevent_id) REFERENCES teamevent(id) ON DELETE CASCADE,
    FOREIGN KEY (basis_teamevent_id) REFERENCES teamevent(id) ON DELETE SET NULL
);

CREATE TABLE IF NOT EXISTS battle_team (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    battle_id INTEGER NOT NULL,
    number INTEGER NOT NULL,
    name TEXT NOT NULL,
    strength REAL NOT NULL,
    UNIQUE (battle_id, number),
    FOREIGN KEY (battle_id) REFERENCES battle(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS battle_member (
    battle_team_id INTEGER NOT NULL,
    player_id INTEGER NOT NULL,
    pot INTEGER NOT NULL,
    rating REAL NOT NULL,
    source TEXT NOT NULL CHECK (source IN ('event', 'form')),
    PRIMARY KEY (battle_team_id, player_id),
    FOREIGN KEY (battle_team_id) REFERENCES battle_team(id) ON DELETE CASCADE,
    FOREIGN KEY (player_id) REFERENCES players(id) ON DELETE CASCADE
);

-- Drawn into the field but left over when the field does not split into fours.
CREATE TABLE IF NOT EXISTS battle_sitout (
    battle_id INTEGER NOT NULL,
    player_id INTEGER NOT NULL,
    rating REAL NOT NULL,
    source TEXT NOT NULL CHECK (source IN ('event', 'form')),
    PRIMARY KEY (battle_id, player_id),
    FOREIGN KEY (battle_id) REFERENCES battle(id) ON DELETE CASCADE,
    FOREIGN KEY (player_id) REFERENCES players(id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_battle_member_player ON battle_member(player_id);

COMMIT;
