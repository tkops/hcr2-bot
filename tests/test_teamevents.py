from __future__ import annotations

import unittest
from datetime import date
from unittest import mock

from hcr2.repositories import teamevents as teamevent_repo
from hcr2.services import teamevents as teamevent_service
from modules import teamevent
from tests.support import TemporaryDatabaseTestCase

# The fixture's newest event is 2021/W21, so the default week is 2021/W22.
IN_W21 = date(2021, 5, 28)   # Friday of W21: the event was already added
IN_W22 = date(2021, 6, 4)    # Friday of W22: the normal case
IN_W24 = date(2021, 6, 18)   # two weeks later: events are missing


class NextFreeWeekTests(unittest.TestCase):
    def test_week_after_the_newest_event(self) -> None:
        self.assertEqual(teamevent_service.next_free_week((2021, 21), IN_W22), (2021, 22))

    def test_crosses_a_53_week_year(self) -> None:
        # 2026 has 53 ISO weeks; the event after Smashmas (W52) starts on 2027-01-01.
        self.assertEqual(teamevent_service.next_free_week((2026, 52), date(2027, 1, 1)), (2026, 53))
        self.assertEqual(teamevent_service.next_free_week((2026, 53), date(2027, 1, 8)), (2027, 1))

    def test_empty_database_takes_the_current_week(self) -> None:
        self.assertEqual(teamevent_service.next_free_week(None, date(2027, 1, 1)), (2026, 53))


class DefaultWeekGuardTests(TemporaryDatabaseTestCase):
    def add(self, args: list[str], today: date) -> str:
        with mock.patch.object(teamevent_service, "today", return_value=today):
            return self.capture_stdout(teamevent.handle_command, "add", args)

    def test_default_week_is_taken_in_its_own_week(self) -> None:
        output = self.add(["--name", "New Cup"], IN_W22)
        self.assertIn("✅ Team event added:", output)
        event = teamevent_repo.get_teamevent(2)
        self.assertEqual((event.iso_year, event.iso_week), (2021, 22))

    def test_refuses_the_week_after_next_when_the_event_exists_already(self) -> None:
        output = self.add(["--name", "New Cup"], IN_W21)
        self.assertTrue(output.startswith("❌ Next free week is 2021/W22, but today is in 2021/W21."))
        self.assertIsNone(teamevent_repo.get_teamevent(2))

    def test_refuses_a_default_week_in_the_past(self) -> None:
        output = self.add(["New Cup"], IN_W24)
        self.assertTrue(output.startswith("❌ Next free week is 2021/W22, but today is in 2021/W24."))
        self.assertIsNone(teamevent_repo.get_teamevent(2))

    def test_refusal_names_both_ways_to_pass_the_week(self) -> None:
        output = self.add(["--name", "New Cup"], IN_W21)
        self.assertIn('teamevent add --name "New Cup" --week 2021/W22', output)
        # The bot's .t+ parser only accepts <year>/<week> without the W.
        self.assertIn(".t+ New Cup 2021/22", output)

    def test_explicit_week_is_not_checked(self) -> None:
        output = self.add(["--name", "New Cup", "--week", "2021/W30"], IN_W21)
        self.assertIn("✅ Team event added:", output)
        event = teamevent_repo.get_teamevent(2)
        self.assertEqual((event.iso_year, event.iso_week), (2021, 30))


if __name__ == "__main__":
    unittest.main()
