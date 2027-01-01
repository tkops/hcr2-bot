"""Prints for the internal battle.

Team lists and standings are German - they go to the team. Status lines stay
English like the rest of the CLI, so the ❌ exit-code convention reads the same.
"""
from __future__ import annotations

import re
from collections import Counter

from hcr2.models.battle import Battle, DrawnMember, DrawnTeam, TeamStanding
from hcr2.services.battles import TEAM_SIZE, DrawResult, ModeResult, StandingsResult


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
        f"{result.eligible} dabei (davon {result.committed} mit Battle on), {len(result.teams)} Teams à {TEAM_SIZE}. "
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


def print_mode_set(result: ModeResult) -> None:
    if result.unknown:
        print(f"❌ No player found for id {', '.join(map(str, result.unknown))}. Nothing changed.")
        return
    print(f"✅ Battle {result.mode}: " + ", ".join(f"{name} ({pid})" for pid, name in result.players))
    print("Gilt ab der nächsten Auslosung.")


def print_mode_list(result: ModeResult) -> None:
    print(f"Battle {result.mode}: {len(result.players)}")
    for pid, name in result.players:
        print(f"{pid:>4}  {name}")


def print_no_match(match_id: int) -> None:
    print(f"❌ No match found for id {match_id}.")


def print_standings(result: StandingsResult) -> None:
    """Points table: rank, team, points, the points of each match, members underneath.

    No scores: the sum only breaks ties, and a column of six-digit numbers is what the
    points were introduced to get rid of. Members without scores for the same reason.
    """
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
    if result.final:
        stage = "Endstand 🏆"
    elif played == 0:
        stage = "noch kein Match gefahren"
    else:
        stage = f"nach {played} {'Match' if played == 1 else 'Matches'}"
    print(f"⚔️ Battle – {battle.teamevent_name} · {stage}")
    print()

    names = _display_names(battle.teams)
    match_heads = "".join(f" {'M' + str(i + 1):>3}" for i in range(played))
    print(f"    {'Team':<22} {'Pkt':>3}{match_heads}")
    for row in result.standings:
        per_match = "".join(f" {p:>3}" for p in row.match_points)
        print(f"{row.rank:>2}. {row.name:<22} {row.points:>3}{per_match}")
        print("    " + " · ".join(names[m.player_id] for m in row.members))

    if result.winners:
        print()
        print("🏆 Sieger: " + " & ".join(row.name for row in result.winners))
    teams = len(result.standings)
    print()
    print(f"Pro Match {teams} Punkte für Platz 1 bis 1 Punkt für Platz {teams}; bei Gleichstand zählt die Scoresumme.")
    if battle.sitting_out:
        print("Setzt aus: " + ", ".join(p.name for p in battle.sitting_out))
    if result.upcoming:
        upcoming_id, upcoming_name = result.upcoming
        print(f"Neue Teams für {upcoming_name} stehen fest – .battle {upcoming_id}")


def print_battle_list(rows: list[tuple[int, int, str, int, int]]) -> None:
    if not rows:
        print("ℹ️ No battle has been drawn yet.")
        return
    print(f"{'Event':>5}  {'Teams':>5}  {'Matches':>7}  Name")
    for _battle_id, teamevent_id, name, teams, matches in rows:
        print(f"{teamevent_id:>5}  {teams:>5}  {matches:>7}  {name}")


def format_announcement(battle: Battle) -> str:
    """The battle-channel post after a draw.

    Public, so it leaves out everything that ranks people: no ratings, no pots, no
    team strength, and members and teams in alphabetical order - the draw order
    would put the weakest of every team last and the strongest team first. Who sits
    out or was left out is not named either, like absences in the recap.
    """
    names = _display_names(battle.teams)
    lines = [
        f"⚔️ **Battle – {battle.teamevent_name}**",
        f"{len(battle.teams)} Teams à {TEAM_SIZE}, gleich stark ausgelost: jedes Team hat "
        "eine aus jedem Leistungsviertel. In jedem Match zählt die Summe eurer Scores: "
        f"das beste Team bekommt {len(battle.teams)} Punkte, das nächste "
        f"{len(battle.teams) - 1} und so weiter. Wer nach dem Event die meisten Punkte "
        "hat, gewinnt. Pusht euch gegenseitig! 💪",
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
    lines.append("Den Stand gibt's nach jedem Match hier im Kanal, jederzeit auch mit `.battle`.")
    return "\n".join(lines)


def print_announcement(result: StandingsResult) -> None:
    if result.status != "ok":
        print_standings(result)
        return
    print(format_announcement(result.battle))


# ---------------------------------------------------------------- Discord table

_TAG = re.compile(r"^[A-Z0-9]{1,3}$")
_MARKDOWN = re.compile(r"([\\*_~`|>])")


def short_name(name: str) -> str:
    """The name without clan tags: "PL|Lebe|S2W" -> "Lebe", "PL Mr.L" -> "Mr.L".

    A piece between "|" of at most three capitals or digits counts as a tag. If every
    piece looks like one ("PL|1HP|AL"), the longest stays.
    """
    text = re.sub(r"^(PL|Pl|pl)\s+", "", name.strip())
    parts = [part.strip() for part in text.split("|") if part.strip()]
    if not parts:
        return name
    kept = [part for part in parts if not _TAG.match(part)]
    return max(kept or parts, key=len)


def _short_names(teams) -> dict[int, str]:
    """Short names, except where two would come out the same ("J@n" / "PL|J@n")."""
    members = [m for team in teams for m in team.members]
    counts = Counter(short_name(m.name) for m in members)
    return {
        m.player_id: short_name(m.name) if counts[short_name(m.name)] == 1 else m.name
        for m in members
    }


def _escape(text: str) -> str:
    """Player names carry Discord markdown - a second "|" would start a spoiler."""
    return _MARKDOWN.sub(r"\\\1", text)


def format_standings_discord(result: StandingsResult) -> str:
    """The table as `.battle` posts it: one line per team.

    Rank, team and points sit in an inline code span - the one place where Discord
    uses a fixed-width font, so the columns line up like printf output. The members
    follow as plain text with their clan tags dropped, which keeps a line short
    enough for a phone more often. No emoji inside the span: their width differs
    between clients and would shift the columns.
    """
    battle = result.battle
    played = len(result.matches)
    if result.final:
        stage = "Endstand 🏆"
    elif played == 0:
        stage = "noch kein Match gefahren"
    else:
        stage = f"nach {played} {'Match' if played == 1 else 'Matches'}"

    width = max(len(row.name) for row in result.standings)
    head = f"{'Pl':>3} {'Team':<{width}}  {'Pkt':>3}" + "".join(
        f" {'M' + str(i + 1):>3}" for i in range(played)
    )
    names = _short_names(battle.teams)
    winners = {row.number for row in result.winners}
    lines = [f"⚔️ **Battle – {_escape(battle.teamevent_name)} · {stage}**", "", f"`{head} `"]
    for row in result.standings:
        per_match = "".join(f" {p:>3}" for p in row.match_points)
        crown = "🏆 " if row.number in winners else ""
        members = " · ".join(_escape(names[m.player_id]) for m in row.members)
        lines.append(f"`{row.rank:>2}. {row.name:<{width}}  {row.points:>3}{per_match} ` {crown}{members}")

    teams = len(result.standings)
    lines.append("")
    lines.append(f"-# Pro Match {teams} Punkte für Platz 1 bis 1 für Platz {teams}, Gleichstand: Scoresumme")
    if battle.sitting_out:
        lines.append("-# Setzt aus: " + ", ".join(_escape(p.name) for p in battle.sitting_out))
    if result.upcoming:
        upcoming_id, upcoming_name = result.upcoming
        lines.append(f"Neue Teams für {_escape(upcoming_name)} stehen fest – `.battle {upcoming_id}`")
    return "\n".join(lines)


def print_standings_discord(result: StandingsResult) -> None:
    if result.status != "ok":
        print_standings(result)
        return
    print(format_standings_discord(result))
