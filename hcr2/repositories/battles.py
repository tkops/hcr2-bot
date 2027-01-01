from __future__ import annotations

from statistics import median

from hcr2.db.connection import connect_db, connect_dict_db
from hcr2.models.battle import (
    Battle,
    BattleCandidate,
    DrawnMember,
    DrawnTeam,
    RatedPlayer,
)

# Team events are ordered by their ISO week, not by id: an event added by hand
# later for an earlier week still sorts where it belongs.
_WEEK_KEY = "(te.iso_year * 100 + te.iso_week)"


def week_key(iso_year: int, iso_week: int) -> int:
    return iso_year * 100 + iso_week


def latest_teamevent_id() -> int | None:
    """The newest team event by week - the one a draw after the last match is for."""
    with connect_db() as conn:
        row = conn.execute(
            "SELECT id FROM teamevent te ORDER BY te.iso_year DESC, te.iso_week DESC, te.id DESC LIMIT 1"
        ).fetchone()
    return row[0] if row else None


def previous_event_with_matches(before_key: int) -> tuple[int, str] | None:
    with connect_db() as conn:
        row = conn.execute(
            f"""
            SELECT te.id, te.name
            FROM teamevent te
            WHERE {_WEEK_KEY} < ?
              AND EXISTS (SELECT 1 FROM match m WHERE m.teamevent_id = te.id)
            ORDER BY te.iso_year DESC, te.iso_week DESC, te.id DESC
            LIMIT 1
            """,
            (before_key,),
        ).fetchone()
    return (row[0], row[1]) if row else None


def candidates(before_key: int) -> list[BattleCandidate]:
    """The active PLTE roster with the matches each has driven before the event."""
    with connect_db() as conn:
        rows = conn.execute(
            f"""
            SELECT p.id, p.name, p.away_from, p.away_until,
                   (SELECT COUNT(*)
                    FROM matchscore ms
                    JOIN match m ON m.id = ms.match_id
                    JOIN teamevent te ON te.id = m.teamevent_id
                    WHERE ms.player_id = p.id AND ms.score > 0 AND {_WEEK_KEY} < ?) AS driven
            FROM players p
            WHERE p.active = 1 AND p.team = 'PLTE'
            ORDER BY p.id
            """,
            (before_key,),
        ).fetchall()
    return [
        BattleCandidate(player_id=r[0], name=r[1], away_from=r[2], away_until=r[3], driven=r[4])
        for r in rows
    ]


def match_medians(match_ids: set[int]) -> dict[int, float]:
    """Median of the driven scores per match - the yardstick every rating is measured by."""
    if not match_ids:
        return {}
    marks = ",".join("?" * len(match_ids))
    with connect_db() as conn:
        rows = conn.execute(
            f"SELECT match_id, score FROM matchscore WHERE score > 0 AND match_id IN ({marks})",
            tuple(match_ids),
        ).fetchall()
    by_match: dict[int, list[int]] = {}
    for match_id, score in rows:
        by_match.setdefault(match_id, []).append(score)
    return {match_id: median(scores) for match_id, scores in by_match.items()}


def driven_in_event(teamevent_id: int) -> dict[int, list[tuple[int, int]]]:
    """player_id -> [(match_id, score)] for every driven run of one team event."""
    with connect_db() as conn:
        rows = conn.execute(
            """
            SELECT ms.player_id, ms.match_id, ms.score
            FROM matchscore ms
            JOIN match m ON m.id = ms.match_id
            WHERE m.teamevent_id = ? AND ms.score > 0
            """,
            (teamevent_id,),
        ).fetchall()
    result: dict[int, list[tuple[int, int]]] = {}
    for player_id, match_id, score in rows:
        result.setdefault(player_id, []).append((match_id, score))
    return result


def recent_driven(player_id: int, before_key: int, limit: int) -> list[tuple[int, int]]:
    """[(match_id, score)] of the player's last driven matches before the event."""
    with connect_db() as conn:
        rows = conn.execute(
            f"""
            SELECT ms.match_id, ms.score
            FROM matchscore ms
            JOIN match m ON m.id = ms.match_id
            JOIN teamevent te ON te.id = m.teamevent_id
            WHERE ms.player_id = ? AND ms.score > 0 AND {_WEEK_KEY} < ?
            ORDER BY m.start DESC, m.id DESC
            LIMIT ?
            """,
            (player_id, before_key, limit),
        ).fetchall()
    return [(r[0], r[1]) for r in rows]


def battle_id_for_event(teamevent_id: int) -> int | None:
    with connect_db() as conn:
        row = conn.execute("SELECT id FROM battle WHERE teamevent_id = ?", (teamevent_id,)).fetchone()
    return row[0] if row else None


def first_battle_after(teamevent_id: int) -> tuple[int, str] | None:
    """(teamevent id, name) of the next battle after the given event, by week."""
    with connect_db() as conn:
        row = conn.execute(
            f"""
            SELECT te.id, te.name
            FROM battle b
            JOIN teamevent te ON te.id = b.teamevent_id
            JOIN teamevent this ON this.id = ?
            WHERE {_WEEK_KEY} > (this.iso_year * 100 + this.iso_week)
            ORDER BY te.iso_year, te.iso_week, te.id
            LIMIT 1
            """,
            (teamevent_id,),
        ).fetchone()
    return (row[0], row[1]) if row else None


def previous_battle_event(teamevent_id: int) -> int | None:
    """The battle before the given event's, by week."""
    with connect_db() as conn:
        row = conn.execute(
            f"""
            SELECT te.id
            FROM battle b
            JOIN teamevent te ON te.id = b.teamevent_id
            JOIN teamevent this ON this.id = ?
            WHERE {_WEEK_KEY} < (this.iso_year * 100 + this.iso_week)
            ORDER BY te.iso_year DESC, te.iso_week DESC, te.id DESC
            LIMIT 1
            """,
            (teamevent_id,),
        ).fetchone()
    return row[0] if row else None


def latest_battle_event() -> int | None:
    with connect_db() as conn:
        row = conn.execute(
            """
            SELECT b.teamevent_id
            FROM battle b JOIN teamevent te ON te.id = b.teamevent_id
            ORDER BY te.iso_year DESC, te.iso_week DESC, b.id DESC
            LIMIT 1
            """
        ).fetchone()
    return row[0] if row else None


def list_battles() -> list[tuple[int, int, str, int, int]]:
    """(battle_id, teamevent_id, event name, teams, matches) newest first."""
    with connect_db() as conn:
        return conn.execute(
            """
            SELECT b.id, te.id, te.name,
                   (SELECT COUNT(*) FROM battle_team bt WHERE bt.battle_id = b.id),
                   (SELECT COUNT(*) FROM match m WHERE m.teamevent_id = te.id)
            FROM battle b JOIN teamevent te ON te.id = b.teamevent_id
            ORDER BY te.iso_year DESC, te.iso_week DESC, b.id DESC
            """
        ).fetchall()


def name_last_used(*, exclude_teamevent_id: int | None = None) -> dict[str, int]:
    """Team name -> week key of the latest battle that used it."""
    with connect_db() as conn:
        rows = conn.execute(
            f"""
            SELECT bt.name, MAX({_WEEK_KEY})
            FROM battle_team bt
            JOIN battle b ON b.id = bt.battle_id
            JOIN teamevent te ON te.id = b.teamevent_id
            WHERE b.teamevent_id IS NOT ?
            GROUP BY bt.name
            """,
            (exclude_teamevent_id,),
        ).fetchall()
    return {name: key for name, key in rows}


def event_match_count(teamevent_id: int) -> int:
    with connect_db() as conn:
        return conn.execute(
            "SELECT COUNT(*) FROM match WHERE teamevent_id = ?", (teamevent_id,)
        ).fetchone()[0]


def save_battle(
    teamevent_id: int,
    basis_teamevent_id: int | None,
    teams: list[DrawnTeam],
    sitting_out: list[RatedPlayer],
    *,
    replace: bool = False,
) -> int:
    with connect_db() as conn:
        if replace:
            conn.execute("DELETE FROM battle WHERE teamevent_id = ?", (teamevent_id,))
        battle_id = conn.execute(
            "INSERT INTO battle (teamevent_id, basis_teamevent_id) VALUES (?, ?)",
            (teamevent_id, basis_teamevent_id),
        ).lastrowid
        for team in teams:
            team_id = conn.execute(
                "INSERT INTO battle_team (battle_id, number, name, strength) VALUES (?, ?, ?, ?)",
                (battle_id, team.number, team.name, team.strength),
            ).lastrowid
            conn.executemany(
                "INSERT INTO battle_member (battle_team_id, player_id, pot, rating, source) VALUES (?, ?, ?, ?, ?)",
                [(team_id, m.player_id, m.pot, m.rating, m.source) for m in team.members],
            )
        conn.executemany(
            "INSERT INTO battle_sitout (battle_id, player_id, rating, source) VALUES (?, ?, ?, ?)",
            [(battle_id, p.player_id, p.rating, p.source) for p in sitting_out],
        )
    return battle_id


def get_battle(teamevent_id: int) -> Battle | None:
    with connect_dict_db() as conn:
        head = conn.execute(
            """
            SELECT b.id, b.teamevent_id, te.name AS event_name, b.basis_teamevent_id,
                   basis.name AS basis_name, b.created_at
            FROM battle b
            JOIN teamevent te ON te.id = b.teamevent_id
            LEFT JOIN teamevent basis ON basis.id = b.basis_teamevent_id
            WHERE b.teamevent_id = ?
            """,
            (teamevent_id,),
        ).fetchone()
        if head is None:
            return None
        member_rows = conn.execute(
            """
            SELECT bt.number, bt.name AS team_name, bm.player_id, p.name, bm.pot, bm.rating, bm.source
            FROM battle_team bt
            JOIN battle_member bm ON bm.battle_team_id = bt.id
            JOIN players p ON p.id = bm.player_id
            WHERE bt.battle_id = ?
            ORDER BY bt.number, bm.pot, bm.rating DESC
            """,
            (head["id"],),
        ).fetchall()
        sitout_rows = conn.execute(
            """
            SELECT bs.player_id, p.name, bs.rating, bs.source
            FROM battle_sitout bs JOIN players p ON p.id = bs.player_id
            WHERE bs.battle_id = ?
            ORDER BY bs.rating DESC
            """,
            (head["id"],),
        ).fetchall()

    teams: dict[int, tuple[str, list[DrawnMember]]] = {}
    for r in member_rows:
        teams.setdefault(r["number"], (r["team_name"], []))[1].append(
            DrawnMember(player_id=r["player_id"], name=r["name"], pot=r["pot"], rating=r["rating"], source=r["source"])
        )
    return Battle(
        id=head["id"],
        teamevent_id=head["teamevent_id"],
        teamevent_name=head["event_name"],
        basis_teamevent_id=head["basis_teamevent_id"],
        basis_teamevent_name=head["basis_name"],
        created_at=head["created_at"],
        teams=tuple(
            DrawnTeam(number=number, name=name, members=tuple(members))
            for number, (name, members) in sorted(teams.items())
        ),
        sitting_out=tuple(
            RatedPlayer(player_id=r["player_id"], name=r["name"], rating=r["rating"], source=r["source"])
            for r in sitout_rows
        ),
    )


def event_matches(teamevent_id: int) -> list[tuple[int, str, str]]:
    """(match_id, start, opponent) of one team event in playing order."""
    with connect_db() as conn:
        return conn.execute(
            "SELECT id, start, opponent FROM match WHERE teamevent_id = ? ORDER BY start, id",
            (teamevent_id,),
        ).fetchall()


def scores_for(match_ids: list[int], player_ids: list[int]) -> dict[tuple[int, int], int]:
    """(match_id, player_id) -> score for every existing row."""
    if not match_ids or not player_ids:
        return {}
    with connect_db() as conn:
        rows = conn.execute(
            f"""
            SELECT match_id, player_id, score FROM matchscore
            WHERE match_id IN ({",".join("?" * len(match_ids))})
              AND player_id IN ({",".join("?" * len(player_ids))})
            """,
            (*match_ids, *player_ids),
        ).fetchall()
    return {(r[0], r[1]): r[2] for r in rows}
