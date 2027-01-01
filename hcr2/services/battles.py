"""Internal battle: teams of four inside the team, drawn once per team event.

The rules, each decided with the team lead and measured against the real database:

- **Who takes part**: the active PLTE roster with at least `MIN_DRIVEN` driven
  matches (a newcomer may not stay the season) and not signed off at any point of
  the event window (Friday noon to Friday noon - that is when events change).
- **What she is ranked by**: her mean distance to the match median in the
  *previous* team event. It is the one number a player can check herself ("you were
  third last event"), and over 25 events it balanced the teams as well as a
  12-match form did (spread of the real team sums 36.2k vs 34.5k, 11 to 14 events).
  It also catches a switched account after one event, where a longer form drags old
  matches along for three. Whoever has no row in the previous event - holiday,
  return, a guest account - is rated by her last `FORM_WINDOW` matches instead.
  That is one rule for everybody, not an exception per person.
- **Fixed size**: teams of exactly `TEAM_SIZE`. A field that does not split evenly
  leaves the lowest-ranked out; a smaller team could never win on the sum.
- **Pots**: the ranking is cut into `TEAM_SIZE` pots of one player per team, and a
  snake draft deals them out. Random swaps then even the teams out, but **only within
  a pot**, so every team keeps exactly one player from each quarter - which is what
  makes the draw explainable. Against swapping freely this cost ~100 points per
  match of balance on team sums around 130k (643 vs 537 on White Knuckle).
- **Reproducible**: the random swaps are seeded with the team event id, so a draw can be
  recomputed and gives the same teams.
- **Scoring**: the sum of the members' scores. A member who drops out counts 0 - bad
  luck, not something to correct for; averaging would reward a team whose weakest
  member stays away.
"""

from __future__ import annotations

import random
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from statistics import mean
from typing import Callable, Optional

from hcr2.models.battle import (
    Battle,
    BattleCandidate,
    DrawnMember,
    DrawnTeam,
    Exclusion,
    MemberResult,
    RatedPlayer,
    TeamStanding,
)
from hcr2.repositories import battles as battle_repo
from hcr2.repositories import teamevents as teamevent_repo

TEAM_SIZE = 4
MIN_DRIVEN = 15
FORM_WINDOW = 12
SWAP_ROUNDS = 20000
EVENT_START_WEEKDAY = 5  # Friday
EVENT_START_HOUR = 12


@dataclass(frozen=True)
class DrawResult:
    status: str  # "ok", "dry_run", "not_found", "exists", "started", "too_few"
    teamevent_id: int
    teamevent_name: str = ""
    basis_teamevent_name: Optional[str] = None
    teams: tuple[DrawnTeam, ...] = ()
    sitting_out: tuple[RatedPlayer, ...] = ()
    excluded: tuple[Exclusion, ...] = ()
    eligible: int = 0

    @property
    def spread(self) -> float:
        if not self.teams:
            return 0.0
        strengths = [team.strength for team in self.teams]
        return max(strengths) - min(strengths)


@dataclass(frozen=True)
class StandingsResult:
    status: str  # "ok", "not_found", "no_battle"
    teamevent_id: Optional[int] = None
    battle: Optional[Battle] = None
    matches: tuple[tuple[int, str, str], ...] = ()
    standings: tuple[TeamStanding, ...] = ()


def event_window(iso_year: int, iso_week: int) -> tuple[datetime, datetime]:
    start = datetime.combine(
        date.fromisocalendar(iso_year, iso_week, EVENT_START_WEEKDAY), datetime.min.time()
    ) + timedelta(hours=EVENT_START_HOUR)
    return start, start + timedelta(days=7)


def _away_during(candidate: BattleCandidate, start: datetime, end: datetime) -> bool:
    if not candidate.away_from or not candidate.away_until:
        return False
    try:
        away_from = datetime.fromisoformat(candidate.away_from)
        away_until = datetime.fromisoformat(candidate.away_until)
    except ValueError:
        return False
    return away_from < end and away_until > start


def _distance(rows: list[tuple[int, int]], medians: dict[int, float]) -> Optional[float]:
    values = [score - medians[match_id] for match_id, score in rows if match_id in medians]
    return mean(values) if values else None


def rate_players(
    candidates: list[BattleCandidate],
    *,
    before_key: int,
    window: tuple[datetime, datetime],
    basis_teamevent_id: Optional[int],
) -> tuple[list[RatedPlayer], list[Exclusion]]:
    basis_rows = battle_repo.driven_in_event(basis_teamevent_id) if basis_teamevent_id else {}
    form_rows: dict[int, list[tuple[int, int]]] = {}
    rated: list[RatedPlayer] = []
    excluded: list[Exclusion] = []

    eligible: list[BattleCandidate] = []
    for candidate in candidates:
        if candidate.driven < MIN_DRIVEN:
            excluded.append(Exclusion(candidate.name, f"erst {candidate.driven} Matches"))
        elif _away_during(candidate, *window):
            excluded.append(
                Exclusion(candidate.name, f"abgemeldet {candidate.away_from[:10]} bis {candidate.away_until[:10]}")
            )
        else:
            eligible.append(candidate)
            if candidate.player_id not in basis_rows:
                form_rows[candidate.player_id] = battle_repo.recent_driven(
                    candidate.player_id, before_key, FORM_WINDOW
                )

    match_ids = {m for rows in basis_rows.values() for m, _ in rows}
    match_ids |= {m for rows in form_rows.values() for m, _ in rows}
    medians = battle_repo.match_medians(match_ids)

    for candidate in eligible:
        if candidate.player_id in basis_rows:
            rating, source = _distance(basis_rows[candidate.player_id], medians), "event"
        else:
            rating, source = _distance(form_rows[candidate.player_id], medians), "form"
        if rating is None:
            excluded.append(Exclusion(candidate.name, "keine gefahrenen Matches zum Einstufen"))
            continue
        rated.append(RatedPlayer(candidate.player_id, candidate.name, rating, source))

    rated.sort(key=lambda p: (-p.rating, p.player_id))
    return rated, excluded


def _strengths(teams: list[list[DrawnMember]]) -> list[float]:
    return [sum(m.rating for m in team) for team in teams]


def _spread(teams: list[list[DrawnMember]]) -> float:
    strengths = _strengths(teams)
    return max(strengths) - min(strengths)


def _imbalance(teams: list[list[DrawnMember]]) -> float:
    """What the swaps minimise: the squared deviations from the mean team.

    Not the spread itself - a swap between two teams in the middle never moves the
    strongest or the weakest, so on the spread alone it counts as no progress and the
    search stalls. The squared deviations reward every step and pull the ends in too.
    """
    strengths = _strengths(teams)
    centre = sum(strengths) / len(strengths)
    return sum((value - centre) ** 2 for value in strengths)


def snake(field: list[RatedPlayer], team_count: int) -> list[list[DrawnMember]]:
    """Deal the ranking out pot by pot, every other pot in reverse order."""
    teams: list[list[DrawnMember]] = [[] for _ in range(team_count)]
    for index, player in enumerate(field):
        pot, position = divmod(index, team_count)
        slot = position if pot % 2 == 0 else team_count - 1 - position
        teams[slot].append(DrawnMember(player.player_id, player.name, pot + 1, player.rating, player.source))
    return teams


def _swap(teams: list[list[DrawnMember]], a: int, b: int, pot: int) -> None:
    # Members are stored in pot order, so the index within a team is the pot.
    teams[a][pot], teams[b][pot] = teams[b][pot], teams[a][pot]


def assign_teams(ranked: list[RatedPlayer], *, seed: int) -> tuple[list[list[DrawnMember]], list[RatedPlayer]]:
    """Cut the ranking into pots, snake-draft them, then even out by swaps within a pot."""
    team_count = len(ranked) // TEAM_SIZE
    field, sitting_out = ranked[: team_count * TEAM_SIZE], ranked[team_count * TEAM_SIZE :]
    if team_count < 2:
        return [], sitting_out

    teams = snake(field, team_count)

    # Random swaps that do not make things worse: they even out and, taking the
    # neutral ones too, mix - so similar rankings still give different teams.
    rng = random.Random(seed)
    for _ in range(SWAP_ROUNDS):
        a, b = rng.sample(range(team_count), 2)
        pot = rng.randrange(TEAM_SIZE)
        before = _imbalance(teams)
        _swap(teams, a, b, pot)
        if _imbalance(teams) > before:
            _swap(teams, a, b, pot)

    # Then every pair in every pot, keeping strict improvements, until none is left.
    improved = True
    while improved:
        improved = False
        for pot in range(TEAM_SIZE):
            for a in range(team_count):
                for b in range(a + 1, team_count):
                    before = _imbalance(teams)
                    _swap(teams, a, b, pot)
                    if _imbalance(teams) < before - 1e-6:
                        improved = True
                    else:
                        _swap(teams, a, b, pot)

    teams.sort(key=lambda team: -sum(m.rating for m in team))
    return teams, sitting_out


def team_name(number: int) -> str:
    """Placeholder until the name pool exists."""
    return f"Team {number}"


def draw(
    teamevent_id: int,
    *,
    dry_run: bool = False,
    redraw: bool = False,
    name_for: Callable[[int], str] = team_name,
) -> DrawResult:
    event = teamevent_repo.get_teamevent(teamevent_id)
    if event is None:
        return DrawResult("not_found", teamevent_id)

    if not dry_run:
        existing = battle_repo.battle_id_for_event(teamevent_id) is not None
        if existing and not redraw:
            return DrawResult("exists", teamevent_id, event.name)
        # Once a match is in, the teams are racing: a redraw would rewrite a table
        # that members have already seen and driven for.
        if existing and battle_repo.event_match_count(teamevent_id) > 0:
            return DrawResult("started", teamevent_id, event.name)

    before_key = battle_repo.week_key(event.iso_year, event.iso_week)
    basis = battle_repo.previous_event_with_matches(before_key)
    rated, excluded = rate_players(
        battle_repo.candidates(before_key),
        before_key=before_key,
        window=event_window(event.iso_year, event.iso_week),
        basis_teamevent_id=basis[0] if basis else None,
    )
    member_lists, sitting_out = assign_teams(rated, seed=teamevent_id)
    if not member_lists:
        return DrawResult(
            "too_few", teamevent_id, event.name, excluded=tuple(excluded), eligible=len(rated)
        )

    teams = [
        DrawnTeam(number=i, name=name_for(i), members=tuple(members))
        for i, members in enumerate(member_lists, start=1)
    ]
    if not dry_run:
        battle_repo.save_battle(
            teamevent_id, basis[0] if basis else None, teams, sitting_out, replace=redraw
        )
    return DrawResult(
        "dry_run" if dry_run else "ok",
        teamevent_id,
        event.name,
        basis_teamevent_name=basis[1] if basis else None,
        teams=tuple(teams),
        sitting_out=tuple(sitting_out),
        excluded=tuple(excluded),
        eligible=len(rated),
    )


def list_battles() -> list[tuple[int, int, str, int, int]]:
    return battle_repo.list_battles()


def standings(teamevent_id: Optional[int] = None) -> StandingsResult:
    if teamevent_id is None:
        teamevent_id = battle_repo.latest_battle_event()
        if teamevent_id is None:
            return StandingsResult("no_battle")
    elif teamevent_repo.get_teamevent(teamevent_id) is None:
        return StandingsResult("not_found", teamevent_id)

    battle = battle_repo.get_battle(teamevent_id)
    if battle is None:
        return StandingsResult("no_battle", teamevent_id)

    matches = battle_repo.event_matches(teamevent_id)
    match_ids = [m[0] for m in matches]
    player_ids = [member.player_id for team in battle.teams for member in team.members]
    scores = battle_repo.scores_for(match_ids, player_ids)

    rows = []
    for team in battle.teams:
        members = tuple(
            MemberResult(
                player_id=m.player_id,
                name=m.name,
                scores=tuple(scores.get((match_id, m.player_id)) for match_id in match_ids),
            )
            for m in team.members
        )
        totals = tuple(sum(member.scores[i] or 0 for member in members) for i in range(len(match_ids)))
        rows.append((team, members, totals))

    rows.sort(key=lambda row: (-sum(row[2]), row[0].number))
    table = []
    for index, (team, members, totals) in enumerate(rows):
        # Equal totals share a rank - before the first match every team is tied.
        previous = table[-1] if table else None
        rank = previous.rank if previous and previous.total == sum(totals) else index + 1
        table.append(TeamStanding(rank, team.number, team.name, totals, members))

    return StandingsResult(
        "ok", teamevent_id, battle, tuple(matches), tuple(table)
    )
