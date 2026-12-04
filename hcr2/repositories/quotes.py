from __future__ import annotations

from hcr2.db.connection import connect_db, connect_dict_db
from hcr2.models.quote import Quote, QuoteCategoryStats, QuotePost


_COLUMNS = "q.id, q.text, q.original, q.lang, q.author, q.author_info, q.source_url, q.translation, q.category, q.active"


def upsert(quote: Quote) -> None:
    with connect_db() as conn:
        conn.execute(
            """
            INSERT INTO quote (id, text, original, lang, author, author_info, source_url, translation, category, active)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 1)
            ON CONFLICT(id) DO UPDATE SET
                text = excluded.text, original = excluded.original, lang = excluded.lang,
                author = excluded.author, author_info = excluded.author_info,
                source_url = excluded.source_url, translation = excluded.translation,
                category = excluded.category, active = 1
            """,
            (
                quote.id, quote.text, quote.original, quote.lang, quote.author,
                quote.author_info, quote.source_url, quote.translation, quote.category,
            ),
        )


def all_quotes() -> dict[int, Quote]:
    with connect_dict_db() as conn:
        rows = conn.execute(f"SELECT {_COLUMNS} FROM quote q").fetchall()
    return {row["id"]: _quote(row) for row in rows}


def deactivate_except(keep_ids: set[int]) -> int:
    with connect_db() as conn:
        ids = [row[0] for row in conn.execute("SELECT id FROM quote WHERE active = 1")]
        gone = [quote_id for quote_id in ids if quote_id not in keep_ids]
        conn.executemany("UPDATE quote SET active = 0 WHERE id = ?", [(quote_id,) for quote_id in gone])
    return len(gone)


def post_for(post_date: str) -> QuotePost | None:
    with connect_dict_db() as conn:
        row = conn.execute(
            f"""
            SELECT {_COLUMNS}, p.post_date, p.posted_at,
                   (SELECT COUNT(*) FROM quote_post o WHERE o.quote_id = q.id AND o.post_date <= p.post_date) AS times
            FROM quote_post p JOIN quote q ON q.id = p.quote_id
            WHERE p.post_date = ?
            """,
            (post_date,),
        ).fetchone()
    if row is None:
        return None
    return QuotePost(post_date=row["post_date"], quote=_quote(row), posted_at=row["posted_at"], times_posted=row["times"])


def candidates(category: str | None = None) -> list[tuple[Quote, str | None]]:
    """Active quotes with the date they were last picked (None = never)."""
    sql = f"""
        SELECT {_COLUMNS}, (SELECT MAX(post_date) FROM quote_post p WHERE p.quote_id = q.id) AS last_used
        FROM quote q
        WHERE q.active = 1
    """
    params: tuple = ()
    if category is not None:
        sql += " AND q.category = ?"
        params = (category,)
    with connect_dict_db() as conn:
        rows = conn.execute(sql, params).fetchall()
    return [(_quote(row), row["last_used"]) for row in rows]


def record_pick(post_date: str, quote_id: int) -> None:
    with connect_db() as conn:
        conn.execute("INSERT INTO quote_post (post_date, quote_id) VALUES (?, ?)", (post_date, quote_id))


def mark_posted(post_date: str, posted_at: str) -> int:
    with connect_db() as conn:
        return conn.execute(
            "UPDATE quote_post SET posted_at = ? WHERE post_date = ? AND posted_at IS NULL",
            (posted_at, post_date),
        ).rowcount


def category_stats() -> list[QuoteCategoryStats]:
    with connect_dict_db() as conn:
        rows = conn.execute(
            """
            SELECT category, COUNT(*) AS active,
                   SUM(CASE WHEN NOT EXISTS (SELECT 1 FROM quote_post p WHERE p.quote_id = q.id)
                            THEN 1 ELSE 0 END) AS unused
            FROM quote q
            WHERE active = 1
            GROUP BY category
            ORDER BY category
            """
        ).fetchall()
    return [QuoteCategoryStats(row["category"], row["active"], int(row["unused"] or 0)) for row in rows]


def _quote(row) -> Quote:
    return Quote(
        id=row["id"],
        text=row["text"],
        original=row["original"],
        lang=row["lang"],
        author=row["author"],
        author_info=row["author_info"],
        source_url=row["source_url"],
        translation=row["translation"],
        category=row["category"],
        active=bool(row["active"]),
    )
