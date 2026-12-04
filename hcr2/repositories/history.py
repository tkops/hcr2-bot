from __future__ import annotations

from hcr2.db.connection import connect_db, connect_dict_db
from hcr2.models.quote import HistoryEvent


_COLUMNS = "e.id, e.day, e.year, e.text, e.source_url, e.active"


def upsert(event: HistoryEvent) -> None:
    with connect_db() as conn:
        conn.execute(
            """
            INSERT INTO history_event (id, day, year, text, source_url, active)
            VALUES (?, ?, ?, ?, ?, 1)
            ON CONFLICT(id) DO UPDATE SET
                day = excluded.day, year = excluded.year, text = excluded.text,
                source_url = excluded.source_url, active = 1
            """,
            (event.id, event.day, event.year, event.text, event.source_url),
        )


def all_events() -> dict[int, HistoryEvent]:
    with connect_dict_db() as conn:
        rows = conn.execute(f"SELECT {_COLUMNS} FROM history_event e").fetchall()
    return {row["id"]: _event(row) for row in rows}


def deactivate_except(keep_ids: set[int]) -> int:
    with connect_db() as conn:
        ids = [row[0] for row in conn.execute("SELECT id FROM history_event WHERE active = 1")]
        gone = [event_id for event_id in ids if event_id not in keep_ids]
        conn.executemany("UPDATE history_event SET active = 0 WHERE id = ?", [(event_id,) for event_id in gone])
    return len(gone)


def post_for(post_date: str) -> HistoryEvent | None:
    with connect_dict_db() as conn:
        row = conn.execute(
            f"SELECT {_COLUMNS} FROM history_post p JOIN history_event e ON e.id = p.event_id WHERE p.post_date = ?",
            (post_date,),
        ).fetchone()
    return _event(row) if row else None


def candidates(day: str) -> list[tuple[HistoryEvent, str | None]]:
    """Active events of a calendar day with the date each was last posted (None = never)."""
    with connect_dict_db() as conn:
        rows = conn.execute(
            f"""
            SELECT {_COLUMNS}, (SELECT MAX(post_date) FROM history_post p WHERE p.event_id = e.id) AS last_used
            FROM history_event e
            WHERE e.active = 1 AND e.day = ?
            """,
            (day,),
        ).fetchall()
    return [(_event(row), row["last_used"]) for row in rows]


def record_pick(post_date: str, event_id: int) -> None:
    with connect_db() as conn:
        conn.execute("INSERT INTO history_post (post_date, event_id) VALUES (?, ?)", (post_date, event_id))


def covered_days() -> set[str]:
    with connect_db() as conn:
        return {row[0] for row in conn.execute("SELECT DISTINCT day FROM history_event WHERE active = 1")}


def _event(row) -> HistoryEvent:
    return HistoryEvent(
        id=row["id"],
        day=row["day"],
        year=row["year"],
        text=row["text"],
        source_url=row["source_url"],
        active=bool(row["active"]),
    )
