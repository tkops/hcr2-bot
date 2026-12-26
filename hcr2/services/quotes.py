"""Quote of the day for the team chat.

The collection lives in `data/quotes/*.json` and is versioned in git, the usage in
the database. That split is what gets new quotes to prod: the skill that collects
them runs in the dev checkout, whose database the prod bot never sees, so the
files travel with the deploy and `sync` copies them into whichever database the
caller uses. Ids are assigned in the files for the same reason - they have to be
the same in both databases.

Duplicates are a property of the collection, so `check_collection` finds them
there, before anything is committed: exactly (normalised text) and fuzzily (the
same quote in a second translation). The fuzzy pass is quadratic and only runs in
`check`; `sync` runs daily from the bot and does the cheap part.
"""
from __future__ import annotations

import json
import random
import re
import unicodedata
from dataclasses import dataclass, field
from datetime import date
from difflib import SequenceMatcher
from pathlib import Path

from hcr2.db.connection import REPO_ROOT
from hcr2.models.quote import HistoryEvent, Quote, QuoteCategoryStats, QuotePost
from hcr2.repositories import quotes as quote_repo
from hcr2.services import history as history_service
from hcr2.timestamps import utc_now


DATA_DIR = REPO_ROOT / "data" / "quotes"

CATEGORIES = ("humor", "motivation", "weisheit", "teamgeist", "sport", "chucknorris")
# Jokes *about* someone, not quotes *by* them: posted without an author line, since
# "— Chuck Norris" under an anonymous internet joke would be a false attribution.
JOKE_CATEGORIES = ("chucknorris",)
TRANSLATIONS = ("none", "published", "own")

# Monday wants a push into the week, Wednesday is Chuck Norris day, Friday a laugh;
# the other days take anything.
# A preference, not a rule: an exhausted category falls back to the whole pool.
WEEKDAY_CATEGORY = {0: "motivation", 2: "chucknorris", 4: "humor"}
# The other direction, and this one is a rule: a category listed here stays out of the
# draw on every other weekday. Without it the jokes, a third of the unused pool, turned
# up on the free days as well. Only when nothing else exists at all do they step in.
CATEGORY_ONLY_ON = {"chucknorris": 2}

MAX_TEXT_LEN = 350
SIMILARITY_THRESHOLD = 0.85
# Below this many unused quotes the leaders get a weekly reminder to refill.
LOW_STOCK = 14
# ...and likewise when a day this far ahead has no "Heute vor X Jahren" event.
HISTORY_REMINDER_DAYS = 14
REMINDER_WEEKDAY = 0
# Once everything has been posted, quotes come back - but only from the least
# recently used quarter, so a repeat is at least most of a cycle old.
RECYCLE_SHARE = 0.25

_QUOTE_MARKS = "\"'„“”‚‘’«»"


@dataclass(frozen=True)
class CollectionEntry:
    file: str
    quote: Quote


@dataclass(frozen=True)
class CheckResult:
    entries: list[CollectionEntry] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    next_id: int = 1
    history: history_service.HistoryCheck = field(default_factory=history_service.HistoryCheck)

    @property
    def ok(self) -> bool:
        return not self.errors and self.history.ok


@dataclass(frozen=True)
class SyncResult:
    status: str
    added: int = 0
    updated: int = 0
    unchanged: int = 0
    deactivated: int = 0
    errors: list[str] = field(default_factory=list)
    history_written: int = 0
    history_deactivated: int = 0


@dataclass(frozen=True)
class TodayResult:
    status: str  # "PICKED", "EXISTING", "EMPTY"
    post: QuotePost | None = None
    recycled: bool = False
    event: HistoryEvent | None = None


@dataclass(frozen=True)
class StockResult:
    unused: int
    active: int
    everyday_unused: int  # without CATEGORY_ONLY_ON: what the other days can draw from
    categories: list[QuoteCategoryStats]
    remind: bool
    history_gaps: list[str] = field(default_factory=list)


def normalize(text: str) -> str:
    """Case, accents, punctuation and spacing do not make a quote a different one."""
    decomposed = unicodedata.normalize("NFKD", text.casefold())
    letters = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    return " ".join(re.sub(r"[^\w\s]", " ", letters).split())


def load_collection(data_dir: Path | str | None = None) -> CheckResult:
    """Reads and validates every file; structural problems and exact duplicates."""
    directory = Path(data_dir) if data_dir else DATA_DIR
    entries: list[CollectionEntry] = []
    errors: list[str] = []

    files = sorted(directory.glob("*.json")) if directory.is_dir() else []
    if not files:
        return CheckResult(errors=[f"no quote files in {directory}"])

    for path in files:
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as e:
            errors.append(f"{path.name}: unreadable ({type(e).__name__}: {e})")
            continue
        if not isinstance(payload, list):
            errors.append(f"{path.name}: must be a JSON list of quotes")
            continue
        for index, raw in enumerate(payload, start=1):
            quote, problems = _parse_entry(raw)
            label = f"{path.name} #{index}" + (f" (id {raw.get('id')})" if isinstance(raw, dict) else "")
            errors.extend(f"{label}: {problem}" for problem in problems)
            if quote is not None:
                entries.append(CollectionEntry(path.name, quote))

    seen_ids: dict[int, str] = {}
    seen_texts: dict[str, int] = {}
    for entry in entries:
        quote = entry.quote
        if quote.id in seen_ids:
            errors.append(f"id {quote.id} used twice ({seen_ids[quote.id]} and {entry.file})")
        seen_ids[quote.id] = entry.file
        for text in _texts(quote):
            key = normalize(text)
            other = seen_texts.get(key)
            if other is not None and other != quote.id:
                errors.append(f"id {quote.id} duplicates id {other}: {text[:60]}")
            seen_texts.setdefault(key, quote.id)

    next_id = max(seen_ids, default=0) + 1
    return CheckResult(entries=entries, errors=errors, next_id=next_id)


def check_collection(data_dir: Path | str | None = None, history_dir: Path | str | None = None) -> CheckResult:
    """`load_collection` plus the fuzzy pass: the same quote in another wording."""
    loaded = load_collection(data_dir)
    errors = list(loaded.errors)
    keyed = [(entry.quote.id, normalize(text)) for entry in loaded.entries for text in _texts(entry.quote)]
    for i, (left_id, left) in enumerate(keyed):
        for right_id, right in keyed[i + 1:]:
            if left_id == right_id or left == right:
                continue
            if _similar(left, right):
                errors.append(f"id {right_id} looks like id {left_id} in other words: {right[:60]}")
    return CheckResult(
        entries=loaded.entries, errors=errors, next_id=loaded.next_id, history=history_service.load_events(history_dir)
    )


def sync(data_dir: Path | str | None = None, history_dir: Path | str | None = None) -> SyncResult:
    """Quotes and events independently: a broken event file must not stop the quotes."""
    history, history_written, history_deactivated = history_service.sync(history_dir)
    history_errors = list(history.errors)
    loaded = load_collection(data_dir)
    if not loaded.ok:
        return SyncResult(status="ERRORS", errors=loaded.errors + history_errors,
                          history_written=history_written, history_deactivated=history_deactivated)

    stored = quote_repo.all_quotes()
    added = updated = unchanged = 0
    for entry in loaded.entries:
        current = stored.get(entry.quote.id)
        if current == entry.quote:
            unchanged += 1
            continue
        quote_repo.upsert(entry.quote)
        if current is None:
            added += 1
        else:
            updated += 1

    deactivated = quote_repo.deactivate_except({entry.quote.id for entry in loaded.entries})
    return SyncResult(
        status="ERRORS" if history_errors else "SYNCED",
        added=added,
        updated=updated,
        unchanged=unchanged,
        deactivated=deactivated,
        errors=history_errors,
        history_written=history_written,
        history_deactivated=history_deactivated,
    )


def today(day: date | None = None, *, rng: random.Random | None = None) -> TodayResult:
    """The quote for `day`, picked once and then the same for the rest of the day."""
    day = day or date.today()
    post_date = day.isoformat()
    existing = quote_repo.post_for(post_date)
    if existing is not None:
        return TodayResult(
            status="EXISTING",
            post=existing,
            recycled=existing.times_posted > 1,
            event=history_service.pick(day, rng=rng),
        )

    pool = quote_repo.candidates()
    if not pool:
        return TodayResult(status="EMPTY")

    # Before the unused/recycled split: a used-up everyday pool repeats its own quotes
    # rather than falling back to jokes that belong to another day.
    pool = [item for item in pool if _allowed_on(item[0], day)] or pool

    rng = rng or random.Random()
    preferred = WEEKDAY_CATEGORY.get(day.weekday())
    unused = [quote for quote, last_used in pool if last_used is None]
    recycled = not unused
    if recycled:
        by_age = sorted(pool, key=lambda item: item[1])
        size = max(1, int(len(by_age) * RECYCLE_SHARE))
        choices = [quote for quote, _ in by_age[:size]]
    else:
        choices = unused

    in_category = [quote for quote in choices if quote.category == preferred]
    choice = rng.choice(in_category or choices)
    quote_repo.record_pick(post_date, choice.id)
    return TodayResult(
        status="PICKED",
        post=quote_repo.post_for(post_date),
        recycled=recycled,
        event=history_service.pick(day, rng=rng),
    )


def _allowed_on(quote: Quote, day: date) -> bool:
    return CATEGORY_ONLY_ON.get(quote.category, day.weekday()) == day.weekday()


def mark_posted(day: date | None = None) -> bool:
    day = day or date.today()
    return quote_repo.mark_posted(day.isoformat(), utc_now()) > 0


def stock(day: date | None = None) -> StockResult:
    day = day or date.today()
    categories = quote_repo.category_stats()
    unused = sum(row.unused for row in categories)
    everyday_unused = sum(row.unused for row in categories if row.category not in CATEGORY_ONLY_ON)
    history_gaps = history_service.gaps(day, HISTORY_REMINDER_DAYS)
    return StockResult(
        unused=unused,
        active=sum(row.active for row in categories),
        everyday_unused=everyday_unused,
        categories=categories,
        remind=day.weekday() == REMINDER_WEEKDAY and (everyday_unused <= LOW_STOCK or bool(history_gaps)),
        history_gaps=history_gaps,
    )


def _parse_entry(raw) -> tuple[Quote | None, list[str]]:
    if not isinstance(raw, dict):
        return None, ["must be an object"]

    problems: list[str] = []
    quote_id = raw.get("id")
    if not isinstance(quote_id, int) or isinstance(quote_id, bool) or quote_id < 1:
        problems.append("id must be a positive whole number")

    text = _text(raw.get("text"))
    original = _text(raw.get("original")) or None
    author = _text(raw.get("author"))
    author_info = _text(raw.get("author_info")) or None
    source = _text(raw.get("source"))
    lang = _text(raw.get("lang")).lower()
    translation = _text(raw.get("translation")) or ("none" if lang == "de" else "")
    category = _text(raw.get("category")).lower()

    if not text:
        problems.append("text is missing")
    for name, value in (("text", text), ("original", original or "")):
        if len(value) > MAX_TEXT_LEN:
            problems.append(f"{name} longer than {MAX_TEXT_LEN} characters - the post has to stay short")
    for name, value in (("text", text), ("original", original or "")):
        if value and (value[0] in _QUOTE_MARKS and value[-1] in _QUOTE_MARKS):
            problems.append(f"{name} without surrounding quotation marks - the post adds them")
    if not author:
        problems.append("author is missing - an unattributed line is not a quote")
    if not re.match(r"^https?://\S+$", source):
        problems.append("source must be the URL the quote was taken from")
    if not re.fullmatch(r"[a-z]{2}", lang):
        problems.append("lang must be a two-letter language code")
    if category not in CATEGORIES:
        problems.append(f"category must be one of {', '.join(CATEGORIES)}")
    if translation not in TRANSLATIONS:
        problems.append(f"translation must be one of {', '.join(TRANSLATIONS)}")
    elif lang == "de" and (translation != "none" or original):
        problems.append("a German quote has no original and no translation")
    elif lang and lang != "de" and (translation == "none" or not original):
        problems.append("a translated quote needs the original text and translation published|own")

    if problems:
        return None, problems
    return (
        Quote(
            id=quote_id,
            text=text,
            original=original,
            lang=lang,
            author=author,
            author_info=author_info,
            source_url=source,
            translation=translation,
            category=category,
        ),
        [],
    )


def _text(value) -> str:
    return value.strip() if isinstance(value, str) else ""


def _texts(quote: Quote) -> list[str]:
    return [quote.text] + ([quote.original] if quote.original else [])


def _similar(left: str, right: str) -> bool:
    matcher = SequenceMatcher(None, left, right, autojunk=False)
    if matcher.real_quick_ratio() < SIMILARITY_THRESHOLD or matcher.quick_ratio() < SIMILARITY_THRESHOLD:
        return False
    return matcher.ratio() >= SIMILARITY_THRESHOLD
