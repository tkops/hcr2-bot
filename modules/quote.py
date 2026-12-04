#!/usr/bin/env python3
"""CLI adapter for the quote of the day."""
from __future__ import annotations

from datetime import date
from typing import Callable

from hcr2.output import quotes as quote_output
from hcr2.services import quotes as quote_service
from modules.common import (
    get_arg_value,
    is_help_request,
    parse_ymd,
    print_command_help,
    print_unknown_command,
)


USAGE_DATE = "Usage: quote <today|posted> [--date <yyyy-mm-dd>]"


def print_help():
    print_command_help(
        usage="hcr2.py quote <command> [options]",
        commands=[
            ("today [--date <yyyy-mm-dd>] [--for-post]", "Quote of the day - picked once, then fixed for the day"),
            ("posted [--date <yyyy-mm-dd>]", "Mark the day's quote as sent"),
            ("sync [--dir <path>] [--history-dir <path>]", "Copy data/quotes and data/history into the database"),
            ("check [--dir <path>] [--history-dir <path>]", "Validate both collections, including near-duplicates"),
            ("stock", "Unused quotes per category, days without a history event"),
            ("reminder", "Refill reminder for the leaders - prints nothing unless due"),
        ],
        options=[
            ("--for-post", "Only the Discord text, and nothing once it was posted"),
        ],
        notes=[
            "The collection is versioned in data/quotes/; the database only records usage.",
            "Unused quotes come first; when all are used, the least recently used come back.",
            "A history event of the calendar day (data/history/) is added under the quote when there is one.",
        ],
    )


def handle_command(command, args):
    if is_help_request(command, *args):
        print_help()
        return

    handlers: dict[str, Callable[[list[str]], None]] = {
        "today": _handle_today,
        "posted": _handle_posted,
        "sync": _handle_sync,
        "check": _handle_check,
        "stock": _handle_stock,
        "reminder": _handle_reminder,
    }
    handler = handlers.get(command)
    if handler is None:
        print_unknown_command("quote", command)
        print_help()
        return
    handler(args)


def _day_from(args) -> date | None:
    value = get_arg_value(args, "date")
    if value is None:
        return date.today()
    return parse_ymd(value)


def _handle_today(args):
    day = _day_from(args)
    if day is None:
        print(USAGE_DATE)
        return
    quote_output.print_today(quote_service.today(day), day, for_post="--for-post" in args)


def _handle_posted(args):
    day = _day_from(args)
    if day is None:
        print(USAGE_DATE)
        return
    quote_output.print_mark_posted(quote_service.mark_posted(day), day)


def _handle_sync(args):
    quote_output.print_sync(quote_service.sync(get_arg_value(args, "dir"), get_arg_value(args, "history-dir")))


def _handle_check(args):
    quote_output.print_check(
        quote_service.check_collection(get_arg_value(args, "dir"), get_arg_value(args, "history-dir"))
    )


def _handle_stock(args):
    quote_output.print_stock(quote_service.stock())


def _handle_reminder(args):
    quote_output.print_reminder(quote_service.stock())


if __name__ == "__main__":
    import sys

    if len(sys.argv) < 2 or sys.argv[1] != "quote":
        print_help()
    else:
        handle_command(sys.argv[2] if len(sys.argv) > 2 else "", sys.argv[3:])
