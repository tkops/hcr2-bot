"""Internal battle: teams of four inside the team, drawn once per team event.

The rules, each decided with the team lead and measured against the real database:

- **Who takes part**: the active PLTE roster with at least `MIN_DRIVEN` driven
  matches (a newcomer may not stay the season) and not signed off at any point of
  the event window (Friday noon to Friday noon - that is when events change).
  The profile can override the hurdle either way (`players.battle_mode`): "off" is
  never drawn, "on" has committed and needs no 15 matches - but, below them, at least
  one driven match in the previous event, or there is nothing to rate her by and no
  sign that she drives at all. Signed off beats "on".
- **What she is ranked by**: her mean distance to the match median in the
  *previous* team event. It is the one number a player can check herself ("you were
  third last event"), and over 25 events it balanced the teams as well as a
  12-match form did (spread of the real team sums 36.2k vs 34.5k, 11 to 14 events).
  It also catches a switched account after one event, where a longer form drags old
  matches along for three. Whoever has no row in the previous event - holiday,
  return, a guest account - is rated by her last `FORM_WINDOW` matches instead.
  That is one rule for everybody, not an exception per person.
- **Fixed size**: teams of exactly `TEAM_SIZE`. A field that does not split evenly
  leaves the lowest-ranked out; a smaller team could never win on the sum. Whoever is
  "on" is seated first, so it hits those who have not said anything - even a stronger
  one, who can say "on" as well.
- **Pots**: the ranking is cut into `TEAM_SIZE` pots of one player per team, and a
  snake draft deals them out. Random swaps then even the teams out, but **only within
  a pot**, so every team keeps exactly one player from each quarter - which is what
  makes the draw explainable. Against swapping freely this cost ~100 points per
  match of balance on team sums around 130k (643 vs 537 on White Knuckle).
- **Reproducible**: the random swaps are seeded with the team event id, so a draw can be
  recomputed and gives the same teams.
- **Scoring: placement points per match.** In every match the teams are ranked by
  the sum of their members' scores; first of N teams gets N points, last gets 1, and
  the points add up over the event. The score sum itself only breaks ties. Decided
  with the team lead for readability ("31 : 30" instead of "458.816 : 454.880"), and
  measured over 25 events: the same winner as by score sum in 20, a tie at the top
  in 2. A member who drops out still counts 0 - bad luck, not corrected for
  (averaging would reward a team whose weakest member stays away) - but it now
  costs one match's placement rather than hanging over the whole event.
"""

from __future__ import annotations

import json
import random
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from statistics import mean
from pathlib import Path
from typing import Optional

from hcr2.db.connection import REPO_ROOT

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
from hcr2.repositories import matches as match_repo
from hcr2.repositories import teamevents as teamevent_repo

TEAM_SIZE = 4
MIN_DRIVEN = 15
FORM_WINDOW = 12
SWAP_ROUNDS = 20000
EVENT_START_WEEKDAY = 5  # Friday
EVENT_START_HOUR = 12

# Team names live in git, like the quotes: the draw runs in prod, and a pool that
# only existed in the dev database would never get there. Which names were given
# is already in battle_team.name, so no usage table is needed.
NAMES_FILE = REPO_ROOT / "data" / "battle" / "names.json"
MAX_NAME_LEN = 22  # the name column of the standings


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
    committed: int = 0

    @property
    def spread(self) -> float:
        if not self.teams:
            return 0.0
        strengths = [team.strength for team in self.teams]
        return max(strengths) - min(strengths)


@dataclass(frozen=True)
class StandingsResult:
    status: str  # "ok", "not_found", "no_battle", "no_match"
    teamevent_id: Optional[int] = None
    battle: Optional[Battle] = None
    matches: tuple[tuple[int, str, str], ...] = ()
    standings: tuple[TeamStanding, ...] = ()
    final: bool = False
    """The event was closed by one of the matches shown: this is the final table."""
    upcoming: Optional[tuple[int, str]] = None
    """A newer battle that is drawn but not started - shown instead of it by default."""

    @property
    def winners(self) -> tuple[TeamStanding, ...]:
        if not self.final:
            return ()
        return tuple(row for row in self.standings if row.rank == 1)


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
        committed = candidate.mode == "on"
        if candidate.mode == "off":
            excluded.append(Exclusion(candidate.name, "Battle off"))
        elif committed and candidate.driven < MIN_DRIVEN and candidate.player_id not in basis_rows:
            excluded.append(Exclusion(candidate.name, "Battle on, aber im Vorevent nicht gefahren"))
        elif not committed and candidate.driven < MIN_DRIVEN:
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
        rated.append(RatedPlayer(
            candidate.player_id, candidate.name, rating, source, committed=candidate.mode == "on"
        ))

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
    # Seats go to the committed first, then by ranking; both lists stay in ranking order.
    by_seat = sorted(range(len(ranked)), key=lambda i: (not ranked[i].committed, i))
    seated = set(by_seat[: team_count * TEAM_SIZE])
    field = [p for i, p in enumerate(ranked) if i in seated]
    sitting_out = [p for i, p in enumerate(ranked) if i not in seated]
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


def load_names(path: Path | str | None = None) -> tuple[list[str], list[str]]:
    """(usable names, problems). A broken entry is reported and left out, never drawn."""
    try:
        raw = json.loads(Path(path or NAMES_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return [], [f"names file unreadable: {type(exc).__name__}"]
    if not isinstance(raw, list):
        return [], ["names file must hold a JSON list of strings"]

    names: list[str] = []
    problems: list[str] = []
    seen: set[str] = set()
    for entry in raw:
        if not isinstance(entry, str) or not entry.strip():
            problems.append(f"not a name: {entry!r}")
            continue
        name = entry.strip()
        key = name.casefold()
        if key in seen:
            problems.append(f"duplicate: {name}")
        elif len(name) > MAX_NAME_LEN:
            problems.append(f"longer than {MAX_NAME_LEN} characters: {name}")
        else:
            seen.add(key)
            names.append(name)
    return names, problems


def pick_names(pool: list[str], count: int, *, seed: int, last_used: dict[str, int]) -> list[str]:
    """Never-used names first, then the ones whose last battle lies furthest back.

    Shuffled within each group, so the same pool does not hand out its names in file
    order. If the pool runs short, the rest become "Team <n>" rather than repeats
    within one battle.
    """
    rng = random.Random(seed)
    fresh = [name for name in pool if name not in last_used]
    used = [name for name in pool if name in last_used]
    rng.shuffle(fresh)
    rng.shuffle(used)
    used.sort(key=lambda name: last_used[name])  # stable: ties keep the shuffle
    chosen = (fresh + used)[:count]
    return chosen + [f"Team {i}" for i in range(len(chosen) + 1, count + 1)]


def draw(
    teamevent_id: int,
    *,
    dry_run: bool = False,
    redraw: bool = False,
    names: Optional[list[str]] = None,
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

    pool = names if names is not None else load_names()[0]
    # A redraw replaces this event's battle, so its own names do not count as used.
    last_used = battle_repo.name_last_used(exclude_teamevent_id=teamevent_id)
    team_names = pick_names(pool, len(member_lists), seed=teamevent_id, last_used=last_used)
    teams = [
        DrawnTeam(number=i, name=team_names[i - 1], members=tuple(members))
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
        committed=sum(1 for player in rated if player.committed),
    )


@dataclass(frozen=True)
class ModeResult:
    mode: str
    players: tuple[tuple[int, str], ...] = ()
    unknown: tuple[int, ...] = ()


def set_mode(player_ids: list[int], mode: str) -> ModeResult:
    """Set 'on', 'off' or 'auto'. One unknown id changes nobody - a typo in a list of
    ids should be corrected, not half applied."""
    ids = list(dict.fromkeys(player_ids))
    names = battle_repo.player_names(ids)
    unknown = tuple(pid for pid in ids if pid not in names)
    if unknown:
        return ModeResult(mode, unknown=unknown)
    battle_repo.set_battle_mode(ids, None if mode == "auto" else mode)
    return ModeResult(mode, tuple((pid, names[pid]) for pid in ids))


def list_mode(mode: str) -> ModeResult:
    """The active roster with this setting."""
    wanted = None if mode == "auto" else mode
    rows = [(c.player_id, c.name) for c in battle_repo.candidates(0) if c.mode == wanted]
    return ModeResult(mode, tuple(sorted(rows, key=lambda row: row[1].casefold())))


def latest_teamevent_id() -> Optional[int]:
    return battle_repo.latest_teamevent_id()


def standings_after_match(match_id: int) -> StandingsResult:
    """The table as it stood after one match - what goes to the battle channel then."""
    match = match_repo.get_match(match_id)
    if match is None:
        return StandingsResult("no_match")
    return standings(match.teamevent_id, through_match_id=match_id)


def announced_battle(teamevent_id: Optional[int] = None) -> StandingsResult:
    """The battle whose teams get announced; without an event the newest one.

    Not the default of `standings()`: that keeps showing the finished battle until the
    next one has a match, so right after a draw it would announce the old teams.
    """
    if teamevent_id is None:
        teamevent_id = battle_repo.latest_battle_event()
        if teamevent_id is None:
            return StandingsResult("no_battle")
    return standings(teamevent_id)


def list_battles() -> list[tuple[int, int, str, int, int]]:
    return battle_repo.list_battles()


def match_points(totals: list[int]) -> list[int]:
    """Placement points of one match: N for the best of N teams, 1 for the last.

    Equal sums share the better place. A match in which no team has a score yet (the
    row exists, the results do not) gives nobody anything.
    """
    if not any(totals):
        return [0] * len(totals)
    count = len(totals)
    return [count - sum(1 for other in totals if other > total) for total in totals]


def standings(teamevent_id: Optional[int] = None, *, through_match_id: Optional[int] = None) -> StandingsResult:
    """The table of a battle; with `through_match_id` only up to and including that
    match, so the post for an earlier match still shows the table of its day.

    Without an event: the newest battle - unless it has no match yet and an older one
    exists. Right after the last match the next battle is already drawn, and whoever
    asks that evening wants the final table, not eleven zeros.
    """
    upcoming = None
    if teamevent_id is None:
        teamevent_id = battle_repo.latest_battle_event()
        if teamevent_id is None:
            return StandingsResult("no_battle")
        if battle_repo.event_match_count(teamevent_id) == 0:
            previous = battle_repo.previous_battle_event(teamevent_id)
            if previous is not None:
                event = teamevent_repo.get_teamevent(teamevent_id)
                upcoming = (teamevent_id, event.name if event else "")
                teamevent_id = previous
    elif teamevent_repo.get_teamevent(teamevent_id) is None:
        return StandingsResult("not_found", teamevent_id)

    battle = battle_repo.get_battle(teamevent_id)
    if battle is None:
        return StandingsResult("no_battle", teamevent_id)

    matches = battle_repo.event_matches(teamevent_id)
    if through_match_id is not None:
        ids = [m[0] for m in matches]
        if through_match_id in ids:
            matches = matches[: ids.index(through_match_id) + 1]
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
        rows.append([team, members, totals, ()])

    per_match = [match_points([row[2][i] for row in rows]) for i in range(len(match_ids))]
    for index, row in enumerate(rows):
        row[3] = tuple(points[index] for points in per_match)

    rows.sort(key=lambda row: (-sum(row[3]), -sum(row[2]), row[0].number))
    table: list[TeamStanding] = []
    for index, (team, members, totals, points) in enumerate(rows):
        # Equal points and equal sums share a rank - before the first match everybody does.
        previous = table[-1] if table else None
        tied = previous is not None and previous.points == sum(points) and previous.total == sum(totals)
        rank = previous.rank if tied else index + 1
        table.append(TeamStanding(rank, team.number, team.name, totals, members, points))

    closed_by = teamevent_repo.get_closed_by(teamevent_id)
    return StandingsResult(
        "ok",
        teamevent_id,
        battle,
        tuple(matches),
        tuple(table),
        final=closed_by is not None and closed_by in match_ids,
        upcoming=upcoming,
    )
