from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Quote:
    id: int
    text: str
    original: str | None
    lang: str
    author: str
    author_info: str | None
    source_url: str
    translation: str
    category: str
    active: bool = True


@dataclass(frozen=True)
class QuotePost:
    post_date: str
    quote: Quote
    posted_at: str | None
    times_posted: int


@dataclass(frozen=True)
class QuoteCategoryStats:
    category: str
    active: int
    unused: int


@dataclass(frozen=True)
class HistoryEvent:
    id: int
    day: str  # MM-DD
    year: int
    text: str
    source_url: str
    active: bool = True
