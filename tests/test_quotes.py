from __future__ import annotations

import json
import random
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest import mock

from hcr2.output import quotes as quote_output
from hcr2.services import history as history_service
from hcr2.services import quotes as quote_service
from tests.support import TemporaryDatabaseTestCase


MONDAY = date(2026, 12, 7)
TUESDAY = date(2026, 12, 8)
FRIDAY = date(2026, 12, 11)


def _entry(quote_id: int, text: str, **overrides) -> dict:
    entry = {
        "id": quote_id,
        "text": text,
        "lang": "de",
        "author": "Karl Valentin",
        "author_info": "Komiker",
        "source": "https://de.wikiquote.org/wiki/Karl_Valentin",
        "category": "humor",
    }
    entry.update(overrides)
    return entry


class QuoteCollectionTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tempdir = tempfile.TemporaryDirectory()
        self.addCleanup(self.tempdir.cleanup)
        self.dir = Path(self.tempdir.name)

    def write(self, name: str, entries: list) -> None:
        (self.dir / name).write_text(json.dumps(entries, ensure_ascii=False), encoding="utf-8")

    def test_a_valid_collection_passes_and_reports_the_next_id(self) -> None:
        self.write("humor.json", [_entry(1, "Mögen hätt ich schon wollen, aber dürfen hab ich mich nicht getraut.")])
        self.write("weisheit.json", [_entry(
            7, "Die Zukunft war früher auch besser.", category="weisheit",
        )])
        result = quote_service.check_collection(self.dir)
        self.assertEqual(result.errors, [])
        self.assertEqual(result.next_id, 8)

    def test_an_unsourced_or_unattributed_quote_is_rejected(self) -> None:
        self.write("humor.json", [_entry(1, "Irgendwas.", source="", author="")])
        errors = " ".join(quote_service.check_collection(self.dir).errors)
        self.assertIn("source must be the URL", errors)
        self.assertIn("author is missing", errors)

    def test_a_translation_must_carry_its_original(self) -> None:
        self.write("humor.json", [_entry(1, "Ein Satz.", lang="en", translation="own")])
        self.assertIn("needs the original", " ".join(quote_service.check_collection(self.dir).errors))

    def test_a_german_quote_has_no_translation(self) -> None:
        self.write("humor.json", [_entry(1, "Ein Satz.", translation="own", original="A sentence.")])
        self.assertIn("German quote", " ".join(quote_service.check_collection(self.dir).errors))

    def test_an_unknown_category_is_rejected(self) -> None:
        self.write("humor.json", [_entry(1, "Ein Satz.", category="kalauer")])
        self.assertIn("category must be one of", " ".join(quote_service.check_collection(self.dir).errors))

    def test_surrounding_quotation_marks_are_rejected(self) -> None:
        self.write("humor.json", [_entry(1, "„Ein Satz.“")])
        self.assertIn("quotation marks", " ".join(quote_service.check_collection(self.dir).errors))

    def test_an_id_used_twice_is_rejected_across_files(self) -> None:
        self.write("a.json", [_entry(1, "Erster Satz hier.")])
        self.write("b.json", [_entry(1, "Ganz anderer zweiter Satz.")])
        self.assertIn("id 1 used twice", " ".join(quote_service.check_collection(self.dir).errors))

    def test_the_same_quote_differing_only_in_punctuation_is_a_duplicate(self) -> None:
        self.write("a.json", [
            _entry(1, "Die Zukunft war früher auch besser."),
            _entry(2, "die Zukunft  war früher auch besser!"),
        ])
        self.assertIn("id 2 duplicates id 1", " ".join(quote_service.load_collection(self.dir).errors))

    def test_a_second_translation_of_the_same_original_is_a_duplicate(self) -> None:
        original = "I can resist everything except temptation."
        wilde = dict(lang="en", author="Oscar Wilde", source="https://en.wikiquote.org/wiki/Oscar_Wilde")
        self.write("a.json", [
            _entry(1, "Ich kann allem widerstehen, nur der Versuchung nicht.", original=original, translation="published", **wilde),
            _entry(2, "Ich kann allem widerstehen außer der Versuchung.", original=original, translation="own", **wilde),
        ])
        self.assertIn("id 2 duplicates id 1", " ".join(quote_service.load_collection(self.dir).errors))

    def test_a_reworded_quote_is_caught_by_the_fuzzy_pass_only(self) -> None:
        self.write("a.json", [
            _entry(1, "Es ist schon alles gesagt, nur noch nicht von allen."),
            _entry(2, "Es ist bereits alles gesagt, nur noch nicht von allen."),
        ])
        self.assertEqual(quote_service.load_collection(self.dir).errors, [])
        self.assertIn("id 2 looks like id 1", " ".join(quote_service.check_collection(self.dir).errors))


class QuoteOfTheDayTests(TemporaryDatabaseTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.datadir = tempfile.TemporaryDirectory()
        self.addCleanup(self.datadir.cleanup)
        self.dir = Path(self.datadir.name)

    def collection(self, entries: list) -> None:
        (self.dir / "quotes.json").write_text(json.dumps(entries, ensure_ascii=False), encoding="utf-8")
        result = quote_service.sync(self.dir, self.dir / "no-history")
        self.assertEqual(result.status, "SYNCED", result.errors)

    def test_sync_adds_updates_and_deactivates_by_id(self) -> None:
        self.collection([_entry(1, "Erster Satz hier."), _entry(2, "Zweiter, ganz anderer Satz.")])
        quote_service.today(TUESDAY, rng=random.Random(1))

        (self.dir / "quotes.json").write_text(
            json.dumps([_entry(1, "Erster Satz, korrigiert.")], ensure_ascii=False), encoding="utf-8"
        )
        result = quote_service.sync(self.dir, self.dir / "no-history")
        self.assertEqual((result.added, result.updated, result.deactivated), (0, 1, 1))
        # A quote that was already posted is deactivated, never deleted.
        self.assertIsNotNone(quote_service.today(TUESDAY).post)

    def test_sync_refuses_a_broken_collection(self) -> None:
        (self.dir / "quotes.json").write_text("[{]", encoding="utf-8")
        self.assertEqual(quote_service.sync(self.dir, self.dir / "no-history").status, "ERRORS")

    def test_the_pick_is_fixed_for_the_day(self) -> None:
        self.collection([_entry(i, f"Satz Nummer {i} mit eigenem Inhalt {'x' * i}.") for i in range(1, 6)])
        first = quote_service.today(TUESDAY, rng=random.Random(1))
        again = quote_service.today(TUESDAY, rng=random.Random(99))
        self.assertEqual(first.status, "PICKED")
        self.assertEqual(again.status, "EXISTING")
        self.assertEqual(first.post.quote.id, again.post.quote.id)

    def test_unused_quotes_come_before_any_repeat(self) -> None:
        self.collection([_entry(i, f"Satz Nummer {i} mit eigenem Inhalt {'x' * i}.") for i in range(1, 4)])
        picked = [
            quote_service.today(date(2026, 12, day), rng=random.Random(day)).post.quote.id for day in (1, 2, 3)
        ]
        self.assertEqual(sorted(picked), [1, 2, 3])

    def test_when_everything_is_used_the_least_recently_used_returns(self) -> None:
        self.collection([_entry(i, f"Satz Nummer {i} mit eigenem Inhalt {'x' * i}.") for i in range(1, 5)])
        order = [quote_service.today(date(2026, 12, day), rng=random.Random(day)).post.quote.id for day in (1, 2, 3, 4)]
        repeat = quote_service.today(date(2026, 12, 5), rng=random.Random(5))
        self.assertTrue(repeat.recycled)
        self.assertEqual(repeat.post.quote.id, order[0])
        self.assertEqual(repeat.post.times_posted, 2)

    def test_the_weekday_category_is_preferred(self) -> None:
        self.collection([
            _entry(1, "Humor eins, ein lustiger Satz."),
            _entry(2, "Motivation, ein ganz anderer Satz.", category="motivation"),
        ])
        self.assertEqual(quote_service.today(MONDAY, rng=random.Random(3)).post.quote.category, "motivation")

    def test_an_exhausted_weekday_category_falls_back_to_the_rest(self) -> None:
        self.collection([_entry(1, "Weisheit, ein ruhiger Satz.", category="weisheit")])
        self.assertEqual(quote_service.today(FRIDAY).post.quote.id, 1)

    def test_an_empty_database_reports_instead_of_crashing(self) -> None:
        self.assertEqual(quote_service.today(TUESDAY).status, "EMPTY")
        out = self.capture_stdout(lambda: quote_output.print_today(quote_service.today(TUESDAY), TUESDAY, for_post=True))
        self.assertTrue(out.startswith("❌"))

    def test_for_post_prints_the_text_once_and_then_nothing(self) -> None:
        self.collection([_entry(1, "Erster Satz hier.")])
        render = lambda: quote_output.print_today(quote_service.today(TUESDAY), TUESDAY, for_post=True)  # noqa: E731
        self.assertIn("„Erster Satz hier.“", self.capture_stdout(render))
        self.assertTrue(quote_service.mark_posted(TUESDAY))
        self.assertEqual(self.capture_stdout(render), "")
        self.assertFalse(quote_service.mark_posted(TUESDAY))

    def test_the_post_shows_the_original_of_a_translation(self) -> None:
        self.collection([_entry(
            1, "Ich kann allem widerstehen, nur der Versuchung nicht.", lang="en",
            original="I can resist everything except temptation.", translation="own", author="Oscar Wilde",
            author_info="irischer Schriftsteller",
        )])
        text = quote_output.format_post(quote_service.today(FRIDAY).post.quote, FRIDAY)
        self.assertIn("endlich Freitag", text)
        self.assertIn("> — **Oscar Wilde**, irischer Schriftsteller", text)
        self.assertIn("-# Original: „I can resist everything except temptation.“ · eigene Übersetzung", text)

    def test_a_dialog_shows_each_speaker_instead_of_quotation_marks(self) -> None:
        self.collection([_entry(
            1, "Calvin: Für ein Thunfischsandwich tun Tiger alles!\nHobbes: Wir sind in der Hinsicht ein bisschen blöd.",
            author="Hobbes", author_info="aus „Calvin und Hobbes“ (Dialog mit Calvin)",
        )])
        text = quote_output.format_post(quote_service.today(TUESDAY).post.quote, TUESDAY)
        self.assertIn("> **Calvin:** Für ein Thunfischsandwich tun Tiger alles!\n> **Hobbes:** Wir sind", text)
        self.assertIn("> — **Hobbes**, aus „Calvin und Hobbes“", text)
        self.assertNotIn("„Calvin:", text)
        self.assertNotIn("Dialog mit", text)

    def test_a_chuck_norris_fact_is_not_attributed_to_chuck_norris(self) -> None:
        self.collection([_entry(
            1, "Chuck Norris hat bis unendlich gezählt. Zweimal.", lang="en", category="chucknorris",
            original="Chuck Norris counted to infinity. Twice.", translation="own",
            author="Chuck-Norris-Fakt", author_info="Internet-Witz",
            source="https://api.chucknorris.io/jokes/abc",
        )])
        text = quote_output.format_post(quote_service.today(TUESDAY).post.quote, TUESDAY)
        self.assertIn("> 🥋 **Chuck-Norris-Fakt:** Chuck Norris hat bis unendlich gezählt. Zweimal.", text)
        self.assertNotIn("— **", text)
        self.assertIn("-# Original: „Chuck Norris counted to infinity. Twice.“ · eigene Übersetzung", text)

    def test_wednesday_is_chuck_norris_day(self) -> None:
        self.collection([
            _entry(1, "Humor eins, ein lustiger Satz."),
            _entry(2, "Chuck Norris kann Drehtüren zuschlagen.", category="chucknorris"),
        ])
        self.assertEqual(quote_service.today(date(2026, 12, 9), rng=random.Random(1)).post.quote.id, 2)

    def test_chuck_norris_stays_out_of_every_other_weekday(self) -> None:
        self.collection(
            [_entry(1, "Humor eins, ein lustiger Satz.")]
            + [_entry(i, f"Chuck Norris Witz {i} {'x' * i}.", category="chucknorris") for i in range(2, 40)]
        )
        # Six days, one everyday quote: it repeats rather than letting a joke in.
        for day in (7, 8, 10, 11, 12, 13):
            self.assertEqual(quote_service.today(date(2026, 12, day)).post.quote.id, 1)
        self.assertEqual(quote_service.today(date(2026, 12, 9)).post.quote.category, "chucknorris")

    @mock.patch.object(history_service, "gaps", return_value=[])
    def test_unused_jokes_do_not_hide_a_low_stock(self, _gaps) -> None:
        self.collection(
            [_entry(1, "Humor eins, ein lustiger Satz.")]
            + [_entry(i, f"Chuck Norris Witz {i} {'x' * i}.", category="chucknorris") for i in range(2, 40)]
        )
        result = quote_service.stock(MONDAY)
        self.assertTrue(result.remind)
        self.assertIn("Nur noch 1 ungenutzte", self.capture_stdout(lambda: quote_output.print_reminder(result)))

    def test_a_two_line_poem_is_not_mistaken_for_a_dialog(self) -> None:
        self.collection([_entry(1, "Er würgte eine Klapperschlang,\nbis ihre Klapper schlapper klang.")])
        text = quote_output.format_post(quote_service.today(TUESDAY).post.quote, TUESDAY)
        self.assertIn("> „Er würgte eine Klapperschlang,\n> bis ihre Klapper schlapper klang.“", text)

    @mock.patch.object(history_service, "gaps", return_value=[])
    def test_the_reminder_is_weekly_and_only_when_stock_is_low(self, _gaps) -> None:
        self.collection([_entry(1, "Erster Satz hier.")])
        self.assertTrue(quote_service.stock(MONDAY).remind)
        self.assertFalse(quote_service.stock(TUESDAY).remind)
        out = self.capture_stdout(lambda: quote_output.print_reminder(quote_service.stock(TUESDAY)))
        self.assertEqual(out, "")

        many = [_entry(i, f"Satz Nummer {i} mit eigenem Inhalt {'x' * i}.") for i in range(1, quote_service.LOW_STOCK + 2)]
        self.collection(many)
        self.assertFalse(quote_service.stock(MONDAY).remind)


class ShippedCollectionTests(unittest.TestCase):
    def test_the_collection_in_the_repository_is_clean(self) -> None:
        """What the skill commits is what the bots sync - it must pass the full check."""
        result = quote_service.check_collection()
        self.assertEqual(result.errors, [])
        self.assertEqual(result.history.errors, [])
        self.assertTrue(result.entries)


def _event(event_id: int, day: str, year: int, text: str) -> dict:
    return {"id": event_id, "day": day, "year": year, "text": text, "source": f"https://de.wikipedia.org/wiki/{day}"}


class HistoryEventTests(TemporaryDatabaseTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.datadir = tempfile.TemporaryDirectory()
        self.addCleanup(self.datadir.cleanup)
        self.quotes = Path(self.datadir.name) / "quotes"
        self.history = Path(self.datadir.name) / "history"
        self.quotes.mkdir()
        self.history.mkdir()
        (self.quotes / "q.json").write_text(json.dumps([_entry(1, "Erster Satz hier.")]), encoding="utf-8")

    def events(self, entries: list) -> list[str]:
        (self.history / "12.json").write_text(json.dumps(entries, ensure_ascii=False), encoding="utf-8")
        return history_service.load_events(self.history, today=TUESDAY).errors

    def sync(self):
        return quote_service.sync(self.quotes, self.history)

    def test_negative_events_are_rejected_by_the_check(self) -> None:
        for text in (
            "Im Zweiten Weltkrieg wird Leipzig bombardiert.",
            "Die Schlacht bei Lund endet.",
            "Ein Erdbeben zerstört die Stadt.",
            "Der Komponist stirbt in Wien.",
        ):
            with self.subTest(text=text):
                errors = self.events([_event(1, "12-04", 1900, text)])
                self.assertTrue(any("only positive events" in error for error in errors), errors)

    def test_harmless_compounds_pass(self) -> None:
        self.assertEqual(self.events([
            _event(1, "12-04", 2020, "In Berlin wird die U5 bis zum Brandenburger Tor eröffnet."),
            _event(2, "12-04", 1926, "Das Bauhaus in Dessau wird eingeweiht."),
        ]), [])

    def test_impossible_days_and_future_years_are_rejected(self) -> None:
        errors = " ".join(self.events([_event(1, "02-30", 1900, "Etwas Schönes."), _event(2, "12-04", 2999, "Später.")]))
        self.assertIn("day must be MM-DD", errors)
        self.assertIn("year must be", errors)

    def test_the_same_event_twice_on_a_day_is_a_duplicate(self) -> None:
        errors = self.events([
            _event(1, "12-04", 1926, "Das Bauhaus in Dessau wird eingeweiht."),
            _event(2, "12-04", 1926, "Das Bauhaus in Dessau wird feierlich eingeweiht."),
        ])
        self.assertIn("history id 2 duplicates id 1 (12-04, 1926)", errors)

    def test_the_event_of_the_day_goes_under_the_quote(self) -> None:
        self.events([_event(1, "12-08", 1926, "Das Bauhaus in Dessau wird eingeweiht.")])
        self.assertEqual(self.sync().status, "SYNCED")
        result = quote_service.today(TUESDAY)
        text = quote_output.format_post(result.post.quote, TUESDAY, result.event)
        self.assertTrue(text.endswith("📅 **Heute vor 100 Jahren** (1926): Das Bauhaus in Dessau wird eingeweiht."))

    def test_a_day_without_an_event_is_just_the_quote(self) -> None:
        self.events([_event(1, "12-09", 1926, "Das Bauhaus in Dessau wird eingeweiht.")])
        self.sync()
        result = quote_service.today(TUESDAY)
        self.assertIsNone(result.event)
        self.assertNotIn("📅", quote_output.format_post(result.post.quote, TUESDAY, result.event))

    def test_next_year_a_different_event_of_the_day_comes_first(self) -> None:
        self.events([
            _event(1, "12-08", 1926, "Das Bauhaus in Dessau wird eingeweiht."),
            _event(2, "12-08", 1967, "Ein Gezeitenkraftwerk speist erstmals Strom ein."),
        ])
        self.sync()
        first = quote_service.today(TUESDAY, rng=random.Random(1)).event
        again = quote_service.today(TUESDAY, rng=random.Random(2)).event
        self.assertEqual(first, again)
        next_year = quote_service.today(date(2027, 12, 8), rng=random.Random(3)).event
        self.assertNotEqual(next_year.id, first.id)
        third = quote_service.today(date(2028, 12, 8), rng=random.Random(4)).event
        self.assertEqual(third.id, first.id)

    def test_a_broken_event_file_does_not_stop_the_quotes(self) -> None:
        self.events([_event(1, "12-08", 1943, "Ein schwerer Bombenangriff trifft die Stadt.")])
        result = self.sync()
        self.assertEqual(result.status, "ERRORS")
        self.assertEqual(result.added, 1)
        self.assertEqual(result.history_written, 0)

    def test_gaps_name_the_upcoming_days_without_an_event(self) -> None:
        self.events([_event(1, "12-09", 1926, "Das Bauhaus in Dessau wird eingeweiht.")])
        self.sync()
        self.assertEqual(history_service.gaps(TUESDAY, 3), ["12-08", "12-10"])
