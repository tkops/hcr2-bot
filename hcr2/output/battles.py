"""Prints for the internal battle.

Team lists and standings are German - they go to the team. Status lines stay
English like the rest of the CLI, so the ❌ exit-code convention reads the same.
"""
from __future__ import annotations

from collections import Counter

from hcr2.models.battle import Battle, DrawnMember, DrawnTeam, TeamStanding
from hcr2.services.battles import TEAM_SIZE, DrawResult, StandingsResult


def _k(value: float) -> str:
    return f"{value / 1000:+.1f}k"


def _points(value: float) -> str:
    return f"{value:+,.0f}".replace(",", ".")


def _display_names(teams: tuple[DrawnTeam, ...]) -> dict[int, str]:
    """Names as shown; a name that occurs twice gets its player id, or nobody knows who is meant."""
    counts = Counter(m.name for team in teams for m in team.members)
    return {
        m.player_id: f"{m.name} (#{m.player_id})" if counts[m.name] > 1 else m.name
        for team in teams
        for m in team.members
    }


def _member_line(member: DrawnMember, names: dict[int, str]) -> str:
    marker = "" if member.source == "event" else " *"
    return f"  {member.pot}  {names[member.player_id]:<22} {_k(member.rating):>7}{marker}"


def print_draw(result: DrawResult) -> None:
    if result.status == "not_found":
        print(f"❌ Team event {result.teamevent_id} not found.")
        return
    if result.status == "exists":
        print(
            f"❌ Team event {result.teamevent_id} ({result.teamevent_name}) already has a battle. "
            f"Use --redraw to draw again."
        )
        return
    if result.status == "started":
        print(
            f"❌ Team event {result.teamevent_id} ({result.teamevent_name}) already has matches - "
            f"the teams are racing, a redraw is refused."
        )
        return
    if result.status == "too_few":
        print(
            f"❌ Only {result.eligible} eligible players - at least {2 * TEAM_SIZE} are needed for two teams."
        )
        _print_excluded(result)
        return

    prefix = "🧪 Probe-Auslosung (nichts gespeichert)" if result.status == "dry_run" else "✅ Battle ausgelost"
    print(f"{prefix}: {result.teamevent_name}")
    basis = result.basis_teamevent_name or "kein Vorevent"
    spread = f"{result.spread:,.0f}".replace(",", ".")
    print(
        f"{result.eligible} dabei, {len(result.teams)} Teams à {TEAM_SIZE}. "
        f"Einstufung nach {basis}, Abstand stärkstes/schwächstes Team {spread}"
    )
    print()
    names = _display_names(result.teams)
    for team in result.teams:
        print(f"{team.name}  ({_points(team.strength)})")
        for member in team.members:
            print(_member_line(member, names))
    if any(m.source == "form" for team in result.teams for m in team.members):
        print()
        print("* nicht im Vorevent gefahren, eingestuft nach den letzten Matches")
    if result.sitting_out:
        print()
        print("Setzt aus: " + ", ".join(p.name for p in result.sitting_out))
    _print_excluded(result)


def _print_excluded(result: DrawResult) -> None:
    if result.excluded:
        print("Nicht dabei: " + "; ".join(f"{e.name} ({e.reason})" for e in result.excluded))


def _score(value: int | None) -> str:
    return "-" if value is None else f"{value:,}".replace(",", ".")


def print_standings(result: StandingsResult) -> None:
    if result.status == "not_found":
        print(f"❌ Team event {result.teamevent_id} not found.")
        return
    if result.status == "no_battle":
        if result.teamevent_id is None:
            print("ℹ️ No battle has been drawn yet.")
        else:
            print(f"ℹ️ No battle for team event {result.teamevent_id}.")
        return

    battle = result.battle
    played = len(result.matches)
    print(f"⚔️ Battle – {battle.teamevent_name} ({played} {'Match' if played == 1 else 'Matches'})")
    print()
    names = _display_names(battle.teams)
    for row in result.standings:
        _print_team(row, names, played)
    if battle.sitting_out:
        print("Setzt aus: " + ", ".join(p.name for p in battle.sitting_out))


def _print_team(row: TeamStanding, names: dict[int, str], played: int) -> None:
    per_match = " / ".join(_score(total) for total in row.match_totals)
    print(f"{row.rank:>2}. {row.name:<22} {_score(row.total):>9}" + (f"   ({per_match})" if played > 1 else ""))
    for member in row.members:
        print(f"      {names[member.player_id]:<22} {_score(member.total if any(s is not None for s in member.scores) else None):>9}")
    print()


def print_battle_list(rows: list[tuple[int, int, str, int, int]]) -> None:
    if not rows:
        print("ℹ️ No battle has been drawn yet.")
        return
    print(f"{'Event':>5}  {'Teams':>5}  {'Matches':>7}  Name")
    for _battle_id, teamevent_id, name, teams, matches in rows:
        print(f"{teamevent_id:>5}  {teams:>5}  {matches:>7}  {name}")


def format_announcement(battle: Battle) -> str:
    """The team-chat post after a draw.

    Public, so it leaves out everything that ranks people: no ratings, no pots, no
    team strength, and members and teams in alphabetical order - the draw order
    would put the weakest of every team last and the strongest team first. Who sits
    out or was left out is not named either, like absences in the recap.
    """
    names = _display_names(battle.teams)
    lines = [
        f"⚔️ **Battle – {battle.teamevent_name}**",
        f"{len(battle.teams)} Teams à {TEAM_SIZE}, gleich stark ausgelost: jedes Team hat "
        "eine aus jedem Leistungsviertel. Es zählt die Summe eurer Scores über alle "
        "Matches des Events. Pusht euch gegenseitig! 💪",
        "",
    ]
    # One code block per team: player names carry Discord markdown ("||Jahziel"
    # would turn into a spoiler, "_" into italics), and inside a block they show
    # exactly as typed in the game.
    for team in sorted(battle.teams, key=lambda t: t.name.casefold()):
        members = sorted((names[m.player_id] for m in team.members), key=str.casefold)
        lines.append(f"**{team.name}**")
        lines.append("```")
        lines.extend(members)
        lines.append("```")
    lines.append("Den Stand gibt's nach jedem Match im Recap.")
    return "\n".join(lines)


def print_announcement(result: StandingsResult) -> None:
    if result.status != "ok":
        print_standings(result)
        return
    print(format_announcement(result.battle))
