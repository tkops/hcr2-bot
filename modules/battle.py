#!/usr/bin/env python3
"""CLI adapter for the internal battle (teams of four per team event)."""
from __future__ import annotations

from typing import Callable

from hcr2.output import battles as battle_output
from hcr2.services import battles as battle_service
from modules.common import (
    get_arg_value,
    is_help_request,
    parse_flag_map,
    parse_int,
    print_command_help,
    print_unknown_command,
)


USAGE_DRAW = "Usage: battle draw --event <teamevent_id> | --latest [--dry-run] [--redraw]"
USAGE_SHOW = "Usage: battle show [--event <teamevent_id> | --match <match_id>] [--discord]"
USAGE_MODE = "Usage: battle on|off|auto [<player_id> ...]"
USAGE_ANNOUNCE = "Usage: battle announce [--event <teamevent_id>]"


def print_help() -> None:
    print_command_help(
        usage="hcr2.py battle <command> [options]",
        commands=[
            ("draw --event <id> [--dry-run] [--redraw]", "Draw the teams of four for one team event"),
            ("draw --latest [--dry-run] [--redraw]", "Draw for the newest team event (by week)"),
            ("show [--event <id>] [--discord]", "Standings of a battle (default: the latest)"),
            ("show --match <id> [--discord]", "Standings as of this match (the post after a match)"),
            ("announce [--event <id>]", "Battle-channel post of the drawn teams (no ratings)"),
            ("on|off|auto <player_id> [...]", "Wants in (seated first) / out / not said"),
            ("on|off|auto", "List the active roster with this setting"),
            ("list", "All battles, newest first"),
        ],
        notes=[
            "Eligible: active PLTE, at least 15 driven matches, not signed off during the event.",
            "on waives the 15 matches, but then needs one driven match in the previous event.",
            "Ranked by the previous team event; without a row there by the last 12 matches.",
            "--dry-run prints the draw without storing it; --redraw replaces one before its first match.",
            "show --discord prints the table as the bot posts it (markdown, short names).",
        ],
        examples=[
            "battle draw --event 260 --dry-run",
            "battle draw --event 260",
            "battle show",
        ],
    )


def handle_command(command: str, args: list[str]) -> None:
    if is_help_request(command, *args):
        print_help()
        return

    handlers: dict[str, Callable[[list[str]], None]] = {
        "draw": _handle_draw,
        "show": _handle_show,
        "announce": _handle_announce,
        "list": _handle_list,
        "on": lambda rest: _handle_mode("on", rest),
        "off": lambda rest: _handle_mode("off", rest),
        "auto": lambda rest: _handle_mode("auto", rest),
    }
    handler = handlers.get(command)
    if handler is None:
        print_unknown_command("battle", command)
        print_help()
        return
    handler(args)


def _handle_draw(args: list[str]) -> None:
    flags = parse_flag_map(args)
    teamevent_id = parse_int(get_arg_value(args, "event"), default=None)
    if "latest" in flags and teamevent_id is None:
        teamevent_id = battle_service.latest_teamevent_id()
    if teamevent_id is None:
        print(USAGE_DRAW)
        return
    result = battle_service.draw(
        teamevent_id,
        dry_run="dry-run" in flags,
        redraw="redraw" in flags,
    )
    battle_output.print_draw(result)


def _handle_mode(mode: str, args: list[str]) -> None:
    if not args:
        battle_output.print_mode_list(battle_service.list_mode(mode))
        return
    if not all(arg.isdecimal() for arg in args):
        print(USAGE_MODE)
        return
    battle_output.print_mode_set(battle_service.set_mode([int(arg) for arg in args], mode))


def _event_arg(args: list[str], usage: str) -> tuple[bool, int | None]:
    raw = get_arg_value(args, "event")
    teamevent_id = parse_int(raw, default=None)
    if raw is not None and teamevent_id is None:
        print(usage)
        return False, None
    return True, teamevent_id


def _handle_show(args: list[str]) -> None:
    ok, teamevent_id = _event_arg(args, USAGE_SHOW)
    if not ok:
        return
    flags = parse_flag_map(args)
    if "match" in flags:
        match_id = parse_int(get_arg_value(args, "match"), default=None)
        if match_id is None or teamevent_id is not None:
            print(USAGE_SHOW)
            return
        result = battle_service.standings_after_match(match_id)
        if result.status == "no_match":
            battle_output.print_no_match(match_id)
            return
    else:
        result = battle_service.standings(teamevent_id)
    if "discord" in flags:
        battle_output.print_standings_discord(result)
    else:
        battle_output.print_standings(result)


def _handle_announce(args: list[str]) -> None:
    ok, teamevent_id = _event_arg(args, USAGE_ANNOUNCE)
    if ok:
        battle_output.print_announcement(battle_service.announced_battle(teamevent_id))


def _handle_list(args: list[str]) -> None:
    battle_output.print_battle_list(battle_service.list_battles())
