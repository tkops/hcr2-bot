"""„Heute vor X Jahren“ - one positive event of the calendar day under the morning quote.

Not a quote category: an event fits exactly one day a year, so it would either
crowd out the quotes on every covered day or show up on the wrong one. It is a
second block in the same post instead, and a day without an event simply has none.

The collection is `data/history/*.json` (one file per month by convention), synced
together with the quotes. "Only positive events" is the skill's job first; the
check below is the rail behind it - an event mentioning war, death or disaster is
rejected however it got in, because a cheerful "Guten Morgen" over an air raid is
the one mistake this feature must not make.
"""
from __future__ import annotations

import json
import random
import re
from dataclasses import dataclass, field
from datetime import date, timedelta
from difflib import SequenceMatcher
from pathlib import Path

from hcr2.db.connection import REPO_ROOT
from hcr2.models.quote import HistoryEvent
from hcr2.repositories import history as history_repo


DATA_DIR = REPO_ROOT / "data" / "history"

MAX_TEXT_LEN = 280
SIMILARITY_THRESHOLD = 0.8
GAP_LOOKAHEAD_DAYS = 30

# Stems that are safe inside compounds ("Weltkrieg", "Bombenangriff").
_NEGATIVE_STEMS = (
    "krieg", "schlacht", "gefecht", "angriff", "anschlag", "attentat", "bomb", "massaker",
    "ermord", "hinrichtung", "getötet", "gestorben", "katastroph", "unglück", "absturz",
    "abgestürzt", "explosion", "erdbeben", "kapitul", "invasion", "erober", "putsch",
    "terror", "völkermord", "genozid", "holocaust", "nationalsozial", "verhaft", "sklave",
    "seuche", "epidemie", "pandemie", "militär", "truppen", "soldat", "waffe", "kreuzzug",
    "insolvenz", "konkurs", "apartheid", "explodi", "verletz", "erschoss",
)
# Short words that would hit harmless compounds as stems ("Brandenburg", "Todd").
_NEGATIVE_WORDS = ("tod", "tode", "todes", "tot", "tote", "toten", "stirbt", "starb", "mord", "opfer", "brand", "flut", "hitler")
_NEGATIVE_RE = re.compile(
    "|".join([re.escape(stem) for stem in _NEGATIVE_STEMS] + [rf"\b{re.escape(word)}\b" for word in _NEGATIVE_WORDS]),
    re.IGNORECASE,
)


@dataclass(frozen=True)
class HistoryCheck:
    events: list[HistoryEvent] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    next_id: int = 1
    present: bool = True

    @property
    def ok(self) -> bool:
        return not self.errors


def negative_word(text: str) -> str | None:
    match = _NEGATIVE_RE.search(text)
    return match.group(0) if match else None


def load_events(data_dir: Path | str | None = None, *, today: date | None = None) -> HistoryCheck:
    directory = Path(data_dir) if data_dir else DATA_DIR
    files = sorted(directory.glob("*.json")) if directory.is_dir() else []
    if not files:
        # Optional part of the post - no files is not an error.
        return HistoryCheck(present=False)

    this_year = (today or date.today()).year
    events: list[HistoryEvent] = []
    errors: list[str] = []
    for path in files:
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as e:
            errors.append(f"{path.name}: unreadable ({type(e).__name__}: {e})")
            continue
        if not isinstance(payload, list):
            errors.append(f"{path.name}: must be a JSON list of events")
            continue
        for index, raw in enumerate(payload, start=1):
            event, problems = _parse(raw, this_year)
            label = f"{path.name} #{index}" + (f" (id {raw.get('id')})" if isinstance(raw, dict) else "")
            errors.extend(f"{label}: {problem}" for problem in problems)
            if event is not None:
                events.append(event)

    seen_ids: dict[int, HistoryEvent] = {}
    by_day: dict[str, list[HistoryEvent]] = {}
    for event in events:
        if event.id in seen_ids:
            errors.append(f"history id {event.id} used twice")
        seen_ids[event.id] = event
        for other in by_day.get(event.day, []):
            if other.year == event.year and _similar(other.text, event.text):
                errors.append(f"history id {event.id} duplicates id {other.id} ({event.day}, {event.year})")
        by_day.setdefault(event.day, []).append(event)

    return HistoryCheck(events=events, errors=errors, next_id=max(seen_ids, default=0) + 1)


def sync(data_dir: Path | str | None = None) -> tuple[HistoryCheck, int, int]:
    """Returns the check plus (written, deactivated). Nothing is written when the check fails."""
    loaded = load_events(data_dir)
    if not loaded.ok or not loaded.present:
        return loaded, 0, 0
    stored = history_repo.all_events()
    written = 0
    for event in loaded.events:
        if stored.get(event.id) != event:
            history_repo.upsert(event)
            written += 1
    deactivated = history_repo.deactivate_except({event.id for event in loaded.events})
    return loaded, written, deactivated


def pick(day: date, *, rng: random.Random | None = None) -> HistoryEvent | None:
    """The event for `day`, picked once. Never posted first, then the longest unused."""
    post_date = day.isoformat()
    existing = history_repo.post_for(post_date)
    if existing is not None:
        return existing

    pool = [
        (event, last_used)
        for event, last_used in history_repo.candidates(day.strftime("%m-%d"))
        if event.year < day.year
    ]
    if not pool:
        return None
    rng = rng or random.Random()
    unused = [event for event, last_used in pool if last_used is None]
    if unused:
        choice = rng.choice(unused)
    else:
        choice = min(pool, key=lambda item: item[1])[0]
    history_repo.record_pick(post_date, choice.id)
    return choice


def gaps(start: date | None = None, days: int = GAP_LOOKAHEAD_DAYS) -> list[str]:
    """Upcoming calendar days without any event - what the skill should fill next."""
    start = start or date.today()
    covered = history_repo.covered_days()
    upcoming = [(start + timedelta(days=offset)).strftime("%m-%d") for offset in range(days)]
    return [day for day in upcoming if day not in covered]


def years_ago(event: HistoryEvent, day: date) -> int:
    return day.year - event.year


def _parse(raw, this_year: int) -> tuple[HistoryEvent | None, list[str]]:
    if not isinstance(raw, dict):
        return None, ["must be an object"]
    problems: list[str] = []

    event_id = raw.get("id")
    if not isinstance(event_id, int) or isinstance(event_id, bool) or event_id < 1:
        problems.append("id must be a positive whole number")

    day = raw.get("day") if isinstance(raw.get("day"), str) else ""
    try:
        # 2024 is a leap year, so 02-29 is a valid calendar day.
        date.fromisoformat(f"2024-{day}")
    except ValueError:
        problems.append("day must be MM-DD")

    year = raw.get("year")
    if not isinstance(year, int) or isinstance(year, bool) or not -3000 <= year <= this_year:
        problems.append(f"year must be a whole number up to {this_year}")

    text = raw.get("text").strip() if isinstance(raw.get("text"), str) else ""
    source = raw.get("source").strip() if isinstance(raw.get("source"), str) else ""
    if not text:
        problems.append("text is missing")
    elif len(text) > MAX_TEXT_LEN:
        problems.append(f"text longer than {MAX_TEXT_LEN} characters")
    else:
        word = negative_word(text)
        if word:
            problems.append(f"mentions '{word}' - only positive events belong in the morning post")
    if not re.match(r"^https?://\S+$", source):
        problems.append("source must be the URL the event was taken from")

    if problems:
        return None, problems
    return HistoryEvent(id=event_id, day=day, year=year, text=text, source_url=source), []


def _similar(left: str, right: str) -> bool:
    return SequenceMatcher(None, left.casefold(), right.casefold()).ratio() >= SIMILARITY_THRESHOLD
