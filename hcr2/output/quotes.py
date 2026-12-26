"""Prints for the quote of the day.

The post itself is German - it goes straight into the team chat. Status lines
stay English like the rest of the CLI.
"""
from __future__ import annotations

import re
from collections import Counter
from datetime import date

from hcr2.models.quote import HistoryEvent, Quote
from hcr2.services.history import years_ago
from hcr2.services.quotes import CATEGORIES, JOKE_CATEGORIES, LOW_STOCK, CheckResult, StockResult, SyncResult, TodayResult


MAX_LISTED_ERRORS = 20

GREETINGS = {
    0: "Guten Morgen, Ladys – auf in die neue Woche!",
    4: "Guten Morgen, Ladys – endlich Freitag!",
    5: "Guten Morgen, Ladys – schönes Wochenende!",
    6: "Guten Morgen, Ladys – schönen Sonntag!",
}
DEFAULT_GREETING = "Guten Morgen, Ladys!"


def format_post(quote: Quote, day: date, event: HistoryEvent | None = None) -> str:
    """The message as it goes to Discord: greeting, quote, author, original if translated,
    and the day's event underneath when there is one."""
    lines = [f"☀️ **{GREETINGS.get(day.weekday(), DEFAULT_GREETING)}**", ""]
    speakers = _dialog(quote.text)
    author_info = quote.author_info
    if quote.category in JOKE_CATEGORIES:
        lines += _format_joke(quote)
        if event is not None:
            lines += ["", format_event(event, day)]
        return "\n".join(lines)
    if speakers:
        # A dialog has no single speaker to put in quotation marks: each line gets its
        # name in bold, and "(Dialog mit …)" in the author line would only repeat it.
        lines += [f"> **{name}:** {line}" for name, line in speakers]
        if author_info:
            author_info = re.sub(r"\s*\([^)]*\)\s*$", "", author_info) or None
    else:
        quoted = quote.text.splitlines() or [quote.text]
        quoted[0] = "„" + quoted[0]
        quoted[-1] = quoted[-1] + "“"
        lines += [f"> {line}" for line in quoted]
    author = f"— **{quote.author}**" + (f", {author_info}" if author_info else "")
    lines.append(f"> {author}")
    if quote.original:
        original = " ".join(quote.original.split())
        note = " · eigene Übersetzung" if quote.translation == "own" else ""
        lines.append(f"-# Original: „{original}“{note}")
    if event is not None:
        lines += ["", format_event(event, day)]
    return "\n".join(lines)


def _format_joke(quote: Quote) -> list[str]:
    lines = [f"> 🥋 **Chuck-Norris-Fakt:** {quote.text}"]
    if quote.original:
        note = " · eigene Übersetzung" if quote.translation == "own" else ""
        lines.append(f"-# Original: „{' '.join(quote.original.split())}“{note}")
    return lines


_DIALOG_LINE = re.compile(r"^([^:\n]{1,40}):\s+(.+)$")


def _dialog(text: str) -> list[tuple[str, str]] | None:
    """Speaker/line pairs when every line is `Name: text`, else None (a plain quote)."""
    lines = [line for line in text.splitlines() if line.strip()]
    if len(lines) < 2:
        return None
    matches = [_DIALOG_LINE.match(line) for line in lines]
    if not all(matches):
        return None
    return [(match.group(1).strip(), match.group(2).strip()) for match in matches]


def format_event(event: HistoryEvent, day: date) -> str:
    years = years_ago(event, day)
    ago = "vor einem Jahr" if years == 1 else f"vor {years} Jahren"
    return f"📅 **Heute {ago}** ({event.year}): {event.text}"


def print_today(result: TodayResult, day: date, *, for_post: bool) -> None:
    if result.status == "EMPTY" or result.post is None:
        print("❌ No active quotes - run `quote sync` first.")
        return

    post = result.post
    if for_post:
        # The bot's contract: empty output means there is nothing to send today.
        if post.posted_at is None:
            print(format_post(post.quote, day, result.event))
        return

    print(format_post(post.quote, day, result.event))
    print()
    state = f"posted {post.posted_at} UTC" if post.posted_at else "not posted yet"
    repeat = f", repeat #{post.times_posted}" if result.recycled else ""
    print(f"ℹ️ Quote {post.quote.id} ({post.quote.category}) for {post.post_date}: {state}{repeat}")
    print(f"   Source: {post.quote.source_url}")
    if result.event is not None:
        print(f"ℹ️ Event {result.event.id}: {result.event.source_url}")


def print_mark_posted(marked: bool, day: date) -> None:
    if marked:
        print(f"✅ Quote for {day.isoformat()} marked as posted.")
    else:
        print(f"⚠️ No unposted quote for {day.isoformat()} - nothing marked.")


def print_check(result: CheckResult) -> None:
    _print_errors(result.errors, "Quote collection has problems:")
    if result.ok:
        print(f"✅ {len(result.entries)} quotes, no problems. Next free id: {result.next_id}")
    else:
        print(f"ℹ️ Next free id: {result.next_id}")
    counts = Counter(entry.quote.category for entry in result.entries)
    for category in CATEGORIES:
        print(f"   {category:<11} {counts.get(category, 0):>4}")

    history = result.history
    if not history.present:
        print("ℹ️ No history events (data/history/ is empty).")
        return
    _print_errors(history.errors, "History events have problems:")
    days = len({event.day for event in history.events})
    mark = "✅" if history.ok else "ℹ️"
    print(f"{mark} {len(history.events)} history events on {days} days. Next free history id: {history.next_id}")


def print_sync(result: SyncResult) -> None:
    if result.status == "ERRORS":
        _print_errors(result.errors, "Sync refused, the quote collection has problems:")
        return
    _print_errors(result.errors, "History events not synced, they have problems:")
    print(
        f"✅ Quotes synced: {result.added} added, {result.updated} updated, "
        f"{result.unchanged} unchanged, {result.deactivated} deactivated; "
        f"history: {result.history_written} written, {result.history_deactivated} deactivated."
    )


def print_stock(result: StockResult) -> None:
    print(f"📚 {result.unused} of {result.active} active quotes not used yet")
    for row in result.categories:
        print(f"   {row.category:<11} {row.unused:>4} unused of {row.active:>4}")
    if result.history_gaps:
        print(f"📅 No history event yet for: {', '.join(result.history_gaps)}")
    else:
        print("📅 Every upcoming day has a history event.")


def print_reminder(result: StockResult) -> None:
    """For the leader channel. Prints nothing unless a reminder is due - the bot relies on that."""
    if not result.remind:
        return
    situations = []
    if result.everyday_unused == 0:
        situations.append("Alle Sprüche des Tages sind aufgebraucht, es werden schon alte wiederholt.")
    elif result.everyday_unused <= LOW_STOCK:
        situations.append(
            f"Nur noch {result.everyday_unused} ungenutzte Sprüche des Tages "
            f"(Grenze {LOW_STOCK}, ohne Chuck-Norris-Fakten)."
        )
    if result.history_gaps:
        situations.append(f"Für {len(result.history_gaps)} der nächsten Tage fehlt ein „Heute vor X Jahren“.")
    print(f"📚 {' '.join(situations)} Bitte mit dem Skill `/sprueche` Nachschub sammeln.")


def _print_errors(errors: list[str], title: str) -> None:
    if not errors:
        return
    print(f"❌ {title}")
    for message in errors[:MAX_LISTED_ERRORS]:
        print(" -", message)
    if len(errors) > MAX_LISTED_ERRORS:
        print(f" - ... and {len(errors) - MAX_LISTED_ERRORS} more")
