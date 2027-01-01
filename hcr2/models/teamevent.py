from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class TeamEvent:
    id: int
    name: str
    iso_year: int
    iso_week: int
    tracks: int
    max_score_per_track: int


@dataclass(frozen=True)
class TeamEventVehicle:
    id: int
    name: str



@dataclass(frozen=True)
class EventTransition:
    """What finishing a team event did, or would do in a dry run.

    `next_status`: "created" / "reused" (the next week's event already existed) or,
    in a dry run, "would_create" / "would_reuse". `existing_name` is set when a reused
    event carries a different name than the one read from the recording.
    """

    closed_id: int
    closed_name: str
    next_id: int | None
    next_name: str
    next_year: int
    next_week: int
    next_status: str
    existing_name: str = ""
