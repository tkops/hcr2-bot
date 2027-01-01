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

from hcr2.models.teamevent import EventTransition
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


def _same_name(a: str, b: str) -> bool:
    return " ".join(a.casefold().split()) == " ".join(b.casefold().split())


def finish_event(
    teamevent_id: int, match_id: int, next_name: str, *, dry_run: bool = False
) -> EventTransition | None:
    """Mark `match_id` as the last match of its event and make sure the next one exists.

    The next event's week is the closed event's week plus one - not "today": the
    results may be entered days later, and the event that follows is fixed by the one
    that ended. An event already sitting in that week is reused (added by hand, or a
    second apply of the same reading); its name is not overwritten, the caller reports
    a mismatch instead.
    """
    closed = teamevent_repo.get_teamevent(teamevent_id)
    if closed is None:
        return None
    following = date.fromisocalendar(closed.iso_year, closed.iso_week, 1) + timedelta(days=7)
    next_year, next_week, _ = following.isocalendar()
    existing = teamevent_repo.event_at_week(next_year, next_week)
    next_name = next_name.strip()

    def transition(next_id, status):
        return EventTransition(
            closed_id=closed.id,
            closed_name=closed.name,
            next_id=next_id,
            next_name=next_name,
            next_year=next_year,
            next_week=next_week,
            next_status=status,
            existing_name=existing.name if existing and not _same_name(existing.name, next_name) else "",
        )

    if dry_run:
        return transition(existing.id if existing else None, "would_reuse" if existing else "would_create")

    teamevent_repo.set_closed_by(closed.id, match_id)
    if existing is not None:
        return transition(existing.id, "reused")
    new_id, _ = teamevent_repo.add_teamevent(
        name=next_name,
        iso_year=next_year,
        iso_week=next_week,
        # The defaults of `teamevent add`, not the closed event's values: a 5-track
        # event must not silently make the next one a 5-track event too.
        tracks=4,
        max_score_per_track=15000,
        vehicle_ids=[],
    )
    return transition(new_id, "created")


def reopen_if_closed_by(teamevent_id: int, match_id: int) -> bool:
    """A reading that says "more to come" takes back an earlier "this was the last"."""
    if teamevent_repo.get_closed_by(teamevent_id) != match_id:
        return False
    teamevent_repo.set_closed_by(teamevent_id, None)
    return True


def later_match_in_event(teamevent_id: int, match_id: int) -> int | None:
    return teamevent_repo.later_match_in_event(teamevent_id, match_id)


def closed_by(teamevent_id: int) -> int | None:
    return teamevent_repo.get_closed_by(teamevent_id)
