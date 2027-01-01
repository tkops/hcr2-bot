"""Team event rules that are more than a SQL call.

The default week of `teamevent add` lives here. Without `--week` the command
takes the week after the newest event — and that is only right while the new
event is created in the week it starts. Events start on Friday and the last
match of the old one ends by Friday morning at the latest, so a new event is
always created in its own week. A default that lands elsewhere means the
database is not where the caller thinks it is: the event was already added by
hand (the default would then be the week after next), or events are missing
(the default would lie in the past). Both used to be written silently, so the
default is refused unless it is the current ISO week; `--week` still accepts
any week.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from typing import Optional

from hcr2.repositories import teamevents as teamevent_repo


@dataclass(frozen=True)
class DefaultWeek:
    iso_year: int
    iso_week: int
    current_year: int
    current_week: int

    @property
    def is_current(self) -> bool:
        return (self.iso_year, self.iso_week) == (self.current_year, self.current_week)


def today() -> date:
    """Local date; a seam for tests. Event weeks are local, like the Friday start."""
    return date.today()


def next_free_week(latest: Optional[tuple[int, int]], reference: date) -> tuple[int, int]:
    """The week after the newest event, or the week of `reference` if there is none."""
    if latest is None:
        iso_year, iso_week, _ = reference.isocalendar()
        return iso_year, iso_week

    latest_year, latest_week = latest
    next_monday = date.fromisocalendar(latest_year, latest_week, 1) + timedelta(days=7)
    iso_year, iso_week, _ = next_monday.isocalendar()
    return iso_year, iso_week


def default_week(reference: Optional[date] = None) -> DefaultWeek:
    reference = reference or today()
    iso_year, iso_week = next_free_week(teamevent_repo.latest_iso_week(), reference)
    current_year, current_week, _ = reference.isocalendar()
    return DefaultWeek(
        iso_year=iso_year,
        iso_week=iso_week,
        current_year=current_year,
        current_week=current_week,
    )
