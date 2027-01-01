from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class BattleCandidate:
    """A roster player as the draw sees her, before eligibility is decided."""

    player_id: int
    name: str
    driven: int
    away_from: str | None
    away_until: str | None
    mode: str | None = None
    """'on' (committed), 'off' (does not want to) or None (auto)."""


@dataclass(frozen=True)
class RatedPlayer:
    """An eligible player with the number the draw ranks by.

    `rating` is the mean distance to the match median over her driven matches;
    `source` says where they came from: 'event' (the previous team event) or
    'form' (her last matches, when she has no row in the previous event).
    """

    player_id: int
    name: str
    rating: float
    source: str
    committed: bool = False
    """Battle "on" in her profile: seated before everybody who has not said anything."""


@dataclass(frozen=True)
class Exclusion:
    name: str
    reason: str


@dataclass(frozen=True)
class DrawnMember:
    player_id: int
    name: str
    pot: int
    rating: float
    source: str


@dataclass(frozen=True)
class DrawnTeam:
    number: int
    name: str
    members: tuple[DrawnMember, ...]

    @property
    def strength(self) -> float:
        return sum(member.rating for member in self.members)


@dataclass(frozen=True)
class Battle:
    id: int
    teamevent_id: int
    teamevent_name: str
    basis_teamevent_id: int | None
    basis_teamevent_name: str | None
    created_at: str | None
    teams: tuple[DrawnTeam, ...]
    sitting_out: tuple[RatedPlayer, ...]


@dataclass(frozen=True)
class MemberResult:
    player_id: int
    name: str
    scores: tuple[int | None, ...]  # per match of the event; None = no row

    @property
    def total(self) -> int:
        return sum(score or 0 for score in self.scores)


@dataclass(frozen=True)
class TeamStanding:
    rank: int
    number: int
    name: str
    match_totals: tuple[int, ...]
    members: tuple[MemberResult, ...]
    match_points: tuple[int, ...] = ()
    """Placement points per match: first of N teams gets N, last gets 1."""

    @property
    def total(self) -> int:
        """Score sum - only the tie-break, never shown as the standing."""
        return sum(self.match_totals)

    @property
    def points(self) -> int:
        return sum(self.match_points)
