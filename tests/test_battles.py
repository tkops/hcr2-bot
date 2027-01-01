from __future__ import annotations

import json
import sqlite3
import tempfile
from datetime import datetime
from pathlib import Path
from unittest import mock

from hcr2.models.battle import RatedPlayer
from hcr2.output import battles as battle_output
from hcr2.services import battles as battle_service
from modules import battle
from tests.support import TemporaryDatabaseTestCase

# Fixture: older event 9 (two matches, everybody 30000), previous event 10 (2021/W30, two matches), target event 11 (2021/W31,
# window Fri 2021-08-06 12:00 to Fri 2021-08-13 12:00), players 100..111.
PREV, TARGET = 10, 11
PLAYERS = range(100, 112)


class BattleTestCase(TemporaryDatabaseTestCase):
    def setUp(self) -> None:
        super().setUp()
        patcher = mock.patch.object(battle_service, "MIN_DRIVEN", 2)
        patcher.start()
        self.addCleanup(patcher.stop)
        with sqlite3.connect(self.db_path) as conn:
            conn.executemany(
                "INSERT INTO teamevent (id, name, iso_year, iso_week) VALUES (?, ?, ?, ?)",
                [(9, "Older", 2021, 29), (PREV, "Previous", 2021, 30), (TARGET, "Target", 2021, 31)],
            )
            conn.executemany(
                "INSERT INTO players (id, name, active, team) VALUES (?, ?, 1, 'PLTE')",
                [(pid, f"P{pid}") for pid in PLAYERS],
            )
            conn.executemany(
                "INSERT INTO match (id, teamevent_id, season_number, start, opponent) VALUES (?, ?, 2, ?, ?)",
                [(90, 9, "2021-07-23", "Old"), (91, 9, "2021-07-25", "Old2"), (101, PREV, "2021-07-30", "A"), (102, PREV, "2021-08-01", "B")],
            )
            # Player 100+i scores 40000 - 1000*i in both previous matches: a clean ranking.
            rows = []
            for i, pid in enumerate(PLAYERS):
                rows.append((90, pid, 30000))
                rows.append((91, pid, 30000))
                rows.append((101, pid, 40000 - 1000 * i))
                rows.append((102, pid, 40000 - 1000 * i))
            conn.executemany(
                "INSERT INTO matchscore (match_id, player_id, score, points) VALUES (?, ?, ?, 0)", rows
            )

    def sql(self, statement: str, params: tuple = ()) -> None:
        with sqlite3.connect(self.db_path) as conn:
            conn.execute(statement, params)

    def count(self, table: str) -> int:
        with sqlite3.connect(self.db_path) as conn:
            return conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]


class EligibilityTests(BattleTestCase):
    def test_window_is_friday_noon_to_friday_noon(self) -> None:
        self.assertEqual(
            battle_service.event_window(2021, 31),
            (datetime(2021, 8, 6, 12), datetime(2021, 8, 13, 12)),
        )

    def test_newcomer_and_away_player_are_left_out(self) -> None:
        self.sql("DELETE FROM matchscore WHERE player_id = 111 AND match_id != 102")  # 1 driven match
        self.sql("UPDATE players SET away_from='2021-08-10 00:00:00', away_until='2021-08-11 23:59:59' WHERE id=110")
        # Back before the window opens: takes part.
        self.sql("UPDATE players SET away_from='2021-08-01 00:00:00', away_until='2021-08-05 23:59:59' WHERE id=109")

        result = battle_service.draw(TARGET, dry_run=True)

        reasons = {e.name: e.reason for e in result.excluded}
        self.assertEqual(reasons["P111"], "erst 1 Matches")
        self.assertTrue(reasons["P110"].startswith("abgemeldet 2021-08-10"))
        self.assertNotIn("P109", reasons)
        self.assertEqual(result.eligible, 10)

    def test_inactive_and_other_teams_are_not_candidates(self) -> None:
        self.sql("UPDATE players SET active = 0 WHERE id = 100")
        self.sql("UPDATE players SET team = 'PL1' WHERE id = 101")
        result = battle_service.draw(TARGET, dry_run=True)
        drawn = {m.player_id for t in result.teams for m in t.members} | {p.player_id for p in result.sitting_out}
        self.assertEqual(drawn, set(PLAYERS) - {100, 101})


class BattleModeTests(BattleTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.sql("UPDATE players SET active = 0 WHERE id = 1")  # the shared fixture's Alice: one match

    def excluded(self, result) -> dict[str, str]:
        return {e.name: e.reason for e in result.excluded}

    def newcomer(self, pid: int, score: int, match_id: int = 101) -> None:
        self.sql("INSERT INTO players (id, name, active, team) VALUES (?, ?, 1, 'PLTE')", (pid, f"P{pid}"))
        self.sql("INSERT INTO matchscore (match_id, player_id, score, points) VALUES (?, ?, ?, 0)", (match_id, pid, score))

    def test_off_is_never_drawn(self) -> None:
        battle_service.set_mode([100], "off")
        result = battle_service.draw(TARGET, dry_run=True)
        self.assertEqual(self.excluded(result), {"P100": "Battle off"})
        self.assertEqual(result.eligible, 11)

    def test_on_waives_the_hurdle_and_takes_the_seat_of_an_undecided_one(self) -> None:
        self.newcomer(112, 1000)
        self.assertEqual(self.excluded(battle_service.draw(TARGET, dry_run=True)), {"P112": "erst 1 Matches"})
        battle_service.set_mode([112], "on")
        result = battle_service.draw(TARGET, dry_run=True)
        # Lowest of all 13, yet she drives; the lowest undecided one sits out.
        self.assertEqual([p.player_id for p in result.sitting_out], [111])
        self.assertEqual(result.committed, 1)
        pots = {m.player_id: m.pot for t in result.teams for m in t.members}
        self.assertEqual(pots[112], 4)

    def test_on_below_the_hurdle_needs_a_drive_in_the_previous_event(self) -> None:
        self.newcomer(112, 30000, match_id=91)  # only drove the event before that
        self.newcomer(113, 0)  # on the sheet, did not drive
        battle_service.set_mode([112, 113], "on")
        reason = "Battle on, aber im Vorevent nicht gefahren"
        self.assertEqual(
            self.excluded(battle_service.draw(TARGET, dry_run=True)), {"P112": reason, "P113": reason}
        )

    def test_on_with_enough_matches_may_have_missed_the_previous_event(self) -> None:
        self.sql("DELETE FROM matchscore WHERE player_id = 100 AND match_id IN (101, 102)")
        battle_service.set_mode([100], "on")
        self.assertEqual(battle_service.draw(TARGET, dry_run=True).excluded, ())

    def test_signed_off_beats_on(self) -> None:
        battle_service.set_mode([110], "on")
        self.sql("UPDATE players SET away_from='2021-08-10 00:00:00', away_until='2021-08-11 23:59:59' WHERE id=110")
        self.assertIn("abgemeldet", self.excluded(battle_service.draw(TARGET, dry_run=True))["P110"])

    def test_if_everybody_is_on_the_lowest_sit_out_as_before(self) -> None:
        self.newcomer(112, 1000)
        battle_service.set_mode([*PLAYERS, 112], "on")
        result = battle_service.draw(TARGET, dry_run=True)
        self.assertEqual([p.player_id for p in result.sitting_out], [112])

    def test_command_sets_lists_and_resets(self) -> None:
        out = self.capture_stdout(battle.handle_command, "on", ["100", "101"])
        self.assertIn("✅ Battle on: P100 (100), P101 (101)", out)
        self.assertIn("Battle on: 2", self.capture_stdout(battle.handle_command, "on", []))
        self.capture_stdout(battle.handle_command, "auto", ["100"])
        self.assertEqual(battle_service.list_mode("on").players, ((101, "P101"),))

    def test_an_unknown_id_changes_nobody(self) -> None:
        out = self.capture_stdout(battle.handle_command, "off", ["100", "999"])
        self.assertIn("❌ No player found for id 999", out)
        self.assertEqual(battle_service.list_mode("off").players, ())
        self.assertIn("Usage", self.capture_stdout(battle.handle_command, "off", ["Solensia"]))


class RatingTests(BattleTestCase):
    def test_rated_by_previous_event_else_by_recent_form(self) -> None:
        # 100 skipped the previous event; her older matches (30000, the median there) rate her.
        self.sql("DELETE FROM matchscore WHERE player_id = 100 AND match_id IN (101, 102)")
        self.sql("INSERT INTO matchscore (match_id, player_id, score, points) VALUES (101, 100, 0, 0)")

        result = battle_service.draw(TARGET, dry_run=True)
        members = {m.player_id: m for t in result.teams for m in t.members}
        members.update({p.player_id: p for p in result.sitting_out})

        self.assertEqual(members[100].source, "form")
        self.assertEqual(members[100].rating, 0)
        self.assertEqual(members[101].source, "event")
        # Median of 11 drivers 39000..29000 is 34000; 101 drove 39000.
        self.assertEqual(members[101].rating, 5000)

    def test_a_later_event_does_not_leak_into_the_rating(self) -> None:
        self.sql("INSERT INTO teamevent (id, name, iso_year, iso_week) VALUES (12, 'Later', 2021, 32)")
        self.sql("INSERT INTO match (id, teamevent_id, season_number, start, opponent) VALUES (120, 12, 2, '2021-08-14', 'C')")
        self.sql("INSERT INTO matchscore (match_id, player_id, score, points) VALUES (120, 111, 60000, 0)")
        result = battle_service.draw(TARGET, dry_run=True)
        self.assertEqual(result.basis_teamevent_name, "Previous")
        members = {m.player_id: m for t in result.teams for m in t.members}
        # 12 drivers 40000..29000, median 34500; the 60000 of the later event is ignored.
        self.assertEqual(members[111].rating, -5500)


class AssignmentTests(BattleTestCase):
    def test_fixed_teams_of_four_and_the_lowest_sit_out(self) -> None:
        result = battle_service.draw(TARGET, dry_run=True)
        self.assertEqual(len(result.teams), 3)
        self.assertTrue(all(len(t.members) == 4 for t in result.teams))
        self.assertEqual(result.sitting_out, ())

        self.sql("INSERT INTO players (id, name, active, team) VALUES (112, 'P112', 1, 'PLTE')")
        self.sql("INSERT INTO matchscore (match_id, player_id, score, points) VALUES (90, 112, 1000, 0)")
        self.sql("INSERT INTO matchscore (match_id, player_id, score, points) VALUES (101, 112, 1000, 0)")
        result = battle_service.draw(TARGET, dry_run=True)
        self.assertEqual([p.player_id for p in result.sitting_out], [112])

    def test_every_team_has_one_player_from_each_pot(self) -> None:
        ranked = [RatedPlayer(i, f"P{i}", float(1000 - i * i), "event") for i in range(44)]
        teams, _ = battle_service.assign_teams(ranked, seed=260)
        self.assertEqual(len(teams), 11)
        for team in teams:
            self.assertEqual([m.pot for m in team], [1, 2, 3, 4])
            # Pot k holds ranking places 11k-10 .. 11k.
            for member in team:
                self.assertEqual(member.player_id // 11 + 1, member.pot)

    def test_swaps_even_out_the_snake_and_are_reproducible(self) -> None:
        ranked = [RatedPlayer(i, f"P{i}", float(1000 - i * i), "event") for i in range(44)]
        snake = battle_service.snake(ranked, 11)
        swapped, _ = battle_service.assign_teams(ranked, seed=260)
        again, _ = battle_service.assign_teams(ranked, seed=260)

        self.assertLess(battle_service._spread(swapped), battle_service._spread(snake))
        self.assertEqual(
            [[m.player_id for m in t] for t in swapped], [[m.player_id for m in t] for t in again]
        )

    def test_fewer_than_two_teams_is_refused(self) -> None:
        self.sql("UPDATE players SET active = 0 WHERE id > 106")
        result = battle_service.draw(TARGET)
        self.assertEqual(result.status, "too_few")
        self.assertEqual(self.count("battle"), 0)


class StorageTests(BattleTestCase):
    def test_dry_run_stores_nothing(self) -> None:
        battle_service.draw(TARGET, dry_run=True)
        self.assertEqual(self.count("battle"), 0)

    def test_draw_is_stored_once_and_read_back_unchanged(self) -> None:
        drawn = battle_service.draw(TARGET)
        self.assertEqual(drawn.status, "ok")
        self.assertEqual((self.count("battle_team"), self.count("battle_member")), (3, 12))

        stored = battle_service.standings(TARGET).battle
        self.assertEqual(stored.basis_teamevent_name, "Previous")
        self.assertEqual(
            [[m.player_id for m in t.members] for t in stored.teams],
            [[m.player_id for m in t.members] for t in drawn.teams],
        )
        self.assertEqual(battle_service.draw(TARGET).status, "exists")

    def test_redraw_is_allowed_only_before_the_first_match(self) -> None:
        battle_service.draw(TARGET)
        self.sql("UPDATE players SET active = 0 WHERE id IN (100, 101, 102, 103)")
        self.assertEqual(battle_service.draw(TARGET, redraw=True).status, "ok")
        self.assertEqual(self.count("battle_member"), 8)

        self.sql("INSERT INTO match (id, teamevent_id, season_number, start, opponent) VALUES (111, 11, 2, '2021-08-06', 'X')")
        self.assertEqual(battle_service.draw(TARGET, redraw=True).status, "started")
        self.assertEqual(self.count("battle_member"), 8)

    def test_sitting_out_is_stored(self) -> None:
        self.sql("UPDATE players SET active = 0 WHERE id = 111")
        battle_service.draw(TARGET)
        self.assertEqual([p.player_id for p in battle_service.standings(TARGET).battle.sitting_out], [108, 109, 110])


class StandingsTests(BattleTestCase):
    def test_sum_of_scores_and_a_dropout_counts_zero(self) -> None:
        drawn = battle_service.draw(TARGET)
        self.sql("INSERT INTO match (id, teamevent_id, season_number, start, opponent) VALUES (111, 11, 2, '2021-08-06', 'X')")
        self.sql("INSERT INTO match (id, teamevent_id, season_number, start, opponent) VALUES (112, 11, 2, '2021-08-08', 'Y')")
        first, second = drawn.teams[0], drawn.teams[1]
        for m in first.members:
            self.sql("INSERT INTO matchscore (match_id, player_id, score, points) VALUES (111, ?, 10000, 0)", (m.player_id,))
            self.sql("INSERT INTO matchscore (match_id, player_id, score, points) VALUES (112, ?, 10000, 0)", (m.player_id,))
        for m in second.members[:3]:  # one member drops out: bad luck, no correction
            self.sql("INSERT INTO matchscore (match_id, player_id, score, points) VALUES (111, ?, 12000, 0)", (m.player_id,))
            self.sql("INSERT INTO matchscore (match_id, player_id, score, points) VALUES (112, ?, 12000, 0)", (m.player_id,))

        table = battle_service.standings(TARGET).standings
        self.assertEqual(
            [(r.number, r.total, r.match_totals) for r in table[:2]],
            [(first.number, 80000, (40000, 40000)), (second.number, 72000, (36000, 36000))],
        )
        self.assertEqual(table[2].total, 0)
        self.assertEqual(table[2].rank, 3)

    def test_before_the_first_match_all_teams_share_rank_one(self) -> None:
        battle_service.draw(TARGET)
        self.assertEqual([r.rank for r in battle_service.standings(TARGET).standings], [1, 1, 1])

    def test_show_defaults_to_the_latest_battle(self) -> None:
        self.assertEqual(battle_service.standings().status, "no_battle")
        battle_service.draw(TARGET)
        self.assertEqual(battle_service.standings().teamevent_id, TARGET)


class OutputTests(BattleTestCase):
    def test_duplicate_names_carry_the_player_id(self) -> None:
        self.sql("UPDATE players SET name = 'J@n' WHERE id IN (100, 105)")
        output = self.capture_stdout(battle.handle_command, "draw", ["--event", str(TARGET), "--dry-run"])
        self.assertIn("J@n (#100)", output)
        self.assertIn("J@n (#105)", output)

    def test_form_rated_players_are_marked(self) -> None:
        self.sql("DELETE FROM matchscore WHERE player_id = 100 AND match_id IN (101, 102)")
        output = self.capture_stdout(battle.handle_command, "draw", ["--event", str(TARGET), "--dry-run"])
        self.assertIn("* nicht im Vorevent gefahren", output)
        self.assertIn("Probe-Auslosung", output)

    def test_errors_carry_the_error_prefix(self) -> None:
        output = self.capture_stdout(battle.handle_command, "draw", ["--event", "999"])
        self.assertTrue(output.startswith("❌"))
        battle_service.draw(TARGET)
        output = self.capture_stdout(battle.handle_command, "draw", ["--event", str(TARGET)])
        self.assertTrue(output.startswith("❌"))

    def test_missing_event_prints_usage(self) -> None:
        output = self.capture_stdout(battle.handle_command, "draw", [])
        self.assertEqual(output.strip(), battle.USAGE_DRAW)

    def test_standings_output(self) -> None:
        battle_service.draw(TARGET)
        output = self.capture_stdout(battle.handle_command, "show", [])
        self.assertIn("⚔️ Battle – Target · noch kein Match gefahren", output)
        pool, _ = battle_service.load_names()
        self.assertEqual(sum(f" 1. {name} " in output for name in pool), 3)  # all tied on rank 1
        self.assertIn("Pro Match 3 Punkte für Platz 1", output)


class NameTests(BattleTestCase):
    def test_the_real_pool_is_clean_and_covers_a_full_roster(self) -> None:
        names, problems = battle_service.load_names()
        self.assertEqual(problems, [])
        # 50 on the roster split into 12 teams; fewer names would repeat inside one battle.
        self.assertGreaterEqual(len(names), 12)

    def test_broken_entries_are_reported_and_left_out(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "names.json"
            path.write_text(json.dumps(["Nitro-Nudeln", "nitro-nudeln", "x" * 23, 7, " "]), encoding="utf-8")
            names, problems = battle_service.load_names(path)
        self.assertEqual(names, ["Nitro-Nudeln"])
        self.assertEqual(len(problems), 4)

    def test_fresh_names_first_then_the_longest_unused(self) -> None:
        pool = ["A", "B", "C", "D"]
        picked = battle_service.pick_names(pool, 3, seed=1, last_used={"A": 202130, "B": 202110})
        self.assertEqual(sorted(picked[:2]), ["C", "D"])
        self.assertEqual(picked[2], "B")
        self.assertEqual(picked, battle_service.pick_names(pool, 3, seed=1, last_used={"A": 202130, "B": 202110}))

    def test_a_short_pool_never_repeats_inside_one_battle(self) -> None:
        self.assertEqual(
            sorted(battle_service.pick_names(["A"], 3, seed=1, last_used={})), ["A", "Team 2", "Team 3"]
        )

    def test_the_next_battle_avoids_the_names_of_the_last(self) -> None:
        pool = [f"N{i}" for i in range(6)]
        first = battle_service.draw(TARGET, names=pool)
        self.sql("INSERT INTO teamevent (id, name, iso_year, iso_week) VALUES (12, 'Next', 2021, 32)")
        second = battle_service.draw(12, names=pool)
        self.assertFalse({t.name for t in first.teams} & {t.name for t in second.teams})

    def test_a_redraw_does_not_count_its_own_names_as_used(self) -> None:
        pool = ["N0", "N1", "N2"]
        battle_service.draw(TARGET, names=pool)
        again = battle_service.draw(TARGET, names=pool, redraw=True)
        self.assertEqual(sorted(t.name for t in again.teams), pool)


class AnnouncementTests(BattleTestCase):
    def test_public_post_ranks_nobody(self) -> None:
        self.sql("UPDATE players SET active = 0 WHERE id = 111")  # 11 players: three sit out
        battle_service.draw(TARGET, names=["Zeta", "Alpha"])
        post = battle_output.format_announcement(battle_service.standings(TARGET).battle)

        self.assertIn("⚔️ **Battle – Target**", post)
        self.assertLess(post.index("**Alpha**"), post.index("**Zeta**"))
        self.assertNotRegex(post, r"[+-]\d+(\.\d)?k")  # no ratings
        for name in ("P108", "P109", "P110"):  # the ones sitting out are not named
            self.assertNotIn(name, post)
        blocks = post.split("```")[1::2]  # the insides of the code blocks
        self.assertEqual(len(blocks), 2)
        for block in blocks:
            members = block.strip().splitlines()
            self.assertEqual(len(members), 4)
            self.assertEqual(members, sorted(members, key=str.casefold))
        self.assertLess(len(post), 2000)


class LatestTests(BattleTestCase):
    def test_latest_draws_for_the_newest_event_by_week(self) -> None:
        output = self.capture_stdout(battle.handle_command, "draw", ["--latest", "--dry-run"])
        self.assertIn("Probe-Auslosung (nichts gespeichert): Target", output)


class VideoApplyDrawTests(BattleTestCase):
    """The last match of the previous event, applied from a reading, draws the next battle."""

    def test_the_last_match_draws_the_battle_of_the_following_week(self) -> None:
        from hcr2.models.video import VideoEntry, VideoResults
        from hcr2.services import videos as video_service

        entries = [VideoEntry(pid=pid, score=40000 - 1000 * i, points=100 - i) for i, pid in enumerate(PLAYERS)]
        results = VideoResults(
            match_id=102, score_ladys=sum(e.points for e in entries), score_opponent=1, entries=entries,
            opponent="B", last_in_event=True, next_event="Target",
        )
        outcome = video_service.apply_results(results, match_id=102)

        self.assertEqual(outcome.status, "APPLIED", outcome.errors)
        self.assertEqual((outcome.transition.next_id, outcome.transition.next_status), (TARGET, "reused"))
        self.assertEqual(outcome.battle.status, "ok")
        self.assertEqual(outcome.battle.basis_teamevent_name, "Previous")
        self.assertEqual(self.count("battle_team"), 3)


class AfterMatchTests(BattleTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.drawn = battle_service.draw(TARGET, names=["Alpha", "Beta", "Gamma"])
        self.sql("INSERT INTO match (id, teamevent_id, season_number, start, opponent, score_ladys, score_opponent) "
                 "VALUES (111, 11, 2, '2021-08-06', 'X', 100, 90)")
        self.sql("INSERT INTO match (id, teamevent_id, season_number, start, opponent, score_ladys, score_opponent) "
                 "VALUES (112, 11, 2, '2021-08-08', 'Y', 100, 90)")
        for match_id in (111, 112):
            for pid in PLAYERS:
                self.sql("INSERT INTO matchscore (match_id, player_id, score, points) VALUES (?, ?, 10000, 10)",
                         (match_id, pid))
        # In match 112 the first team's strongest member drives 5000 more.
        self.boosted = self.drawn.teams[2].members[0].player_id
        self.sql("UPDATE matchscore SET score = 15000 WHERE match_id = 112 AND player_id = ?", (self.boosted,))

    def test_the_table_stops_at_the_match_asked_for(self) -> None:
        # Three equal sums share the best place: 3 points each.
        result = battle_service.standings_after_match(111)
        self.assertEqual([row.points for row in result.standings], [3, 3, 3])
        self.assertFalse(result.final)
        output = self.capture_stdout(battle.handle_command, "show", ["--match", "111", "--discord"])
        self.assertIn("nach 1 Match", output)

    def test_only_the_closing_match_shows_the_final_table(self) -> None:
        self.sql("UPDATE teamevent SET closed_by_match_id = 112 WHERE id = 11")
        self.assertFalse(battle_service.standings_after_match(111).final)
        output = self.capture_stdout(battle.handle_command, "show", ["--match", "112", "--discord"])
        self.assertIn("Endstand 🏆", output)
        self.assertEqual(
            [row.name for row in battle_service.standings_after_match(112).winners], [self.drawn.teams[2].name]
        )

    def test_unknown_match_and_mixed_selectors(self) -> None:
        self.assertIn("❌ No match found for id 999", self.capture_stdout(battle.handle_command, "show", ["--match", "999"]))
        for args in (["--match"], ["--match", "x"], ["--match", "111", "--event", "11"]):
            with self.subTest(args=args):
                self.assertIn("Usage: battle show", self.capture_stdout(battle.handle_command, "show", args))

    def test_a_match_without_battle_is_no_error(self) -> None:
        output = self.capture_stdout(battle.handle_command, "show", ["--match", "101", "--discord"])
        self.assertIn("ℹ️ No battle for team event 10", output)

    def test_announce_without_event_takes_the_new_teams_not_the_old_battle(self) -> None:
        """`.battle start` announces without an event, before the new battle has a match."""
        self.sql("INSERT INTO teamevent (id, name, iso_year, iso_week) VALUES (12, 'Next', 2021, 32)")
        battle_service.draw(12, names=["Delta", "Epsilon", "Zeta"])
        output = self.capture_stdout(battle.handle_command, "announce", [])
        self.assertIn("⚔️ **Battle – Next**", output)
        self.assertIn("**Delta**", output)

    def test_the_recap_no_longer_carries_the_battle(self) -> None:
        """The standings have their own channel; the team chat gets only the match."""
        from modules import match

        output = self.capture_stdout(match.handle_command, "recap", ["--id", "112"])
        self.assertIn("Recap facts - match 112", output)
        self.assertNotIn("Battle", output)
        self.assertNotIn(self.drawn.teams[0].name, output)


class PointsTests(BattleTestCase):
    def test_placement_points_of_one_match(self) -> None:
        self.assertEqual(battle_service.match_points([50, 70, 60]), [1, 3, 2])
        self.assertEqual(battle_service.match_points([70, 70, 60]), [3, 3, 1])  # ties share the better place
        self.assertEqual(battle_service.match_points([0, 0, 0]), [0, 0, 0])  # no results yet

    def add_match(self, match_id: int, start: str, team_scores: dict[int, int]) -> None:
        self.sql("INSERT INTO match (id, teamevent_id, season_number, start, opponent) VALUES (?, 11, 2, ?, 'X')",
                 (match_id, start))
        for team_index, score in team_scores.items():
            for member in self.drawn.teams[team_index].members:
                self.sql("INSERT INTO matchscore (match_id, player_id, score, points) VALUES (?, ?, ?, 0)",
                         (match_id, member.player_id, score))

    def setUp(self) -> None:
        super().setUp()
        self.drawn = battle_service.draw(TARGET, names=["A", "B", "C"])

    def test_points_rank_and_the_score_sum_only_breaks_ties(self) -> None:
        # Team 0 wins match 1 by a mile, then comes last; team 1 is second twice.
        self.add_match(111, "2021-08-06", {0: 50000, 1: 11000, 2: 10000})
        self.add_match(112, "2021-08-08", {0: 9000, 1: 11000, 2: 12500})
        table = battle_service.standings(TARGET).standings
        by_team = {row.number: row for row in table}
        self.assertEqual(by_team[1].match_points, (3, 1))
        self.assertEqual(by_team[2].match_points, (2, 2))
        self.assertEqual(by_team[3].match_points, (1, 3))
        # All on 4 points: the sum decides (236k, 90k, 88k), and nobody shares a rank.
        self.assertEqual([row.number for row in table], [1, 3, 2])
        self.assertEqual([row.rank for row in table], [1, 2, 3])

    def test_final_only_once_a_shown_match_closed_the_event(self) -> None:
        self.add_match(111, "2021-08-06", {0: 30000, 1: 20000, 2: 10000})
        self.assertFalse(battle_service.standings(TARGET).final)
        self.sql("UPDATE teamevent SET closed_by_match_id = 111 WHERE id = 11")
        result = battle_service.standings(TARGET)
        self.assertTrue(result.final)
        self.assertEqual([row.number for row in result.winners], [1])
        output = self.capture_stdout(battle_output.print_standings, result)
        self.assertIn("· Endstand 🏆", output)
        self.assertIn("🏆 Sieger: A", output)

    def test_default_keeps_the_final_table_until_the_next_battle_starts(self) -> None:
        self.add_match(111, "2021-08-06", {0: 30000, 1: 20000, 2: 10000})
        self.sql("UPDATE teamevent SET closed_by_match_id = 111 WHERE id = 11")
        self.sql("INSERT INTO teamevent (id, name, iso_year, iso_week) VALUES (12, 'Next', 2021, 32)")
        battle_service.draw(12, names=["D", "E", "F"])

        result = battle_service.standings()
        self.assertEqual((result.teamevent_id, result.upcoming), (TARGET, (12, "Next")))
        self.assertIn("Neue Teams für Next stehen fest – .battle 12",
                      self.capture_stdout(battle_output.print_standings, result))

        self.sql("INSERT INTO match (id, teamevent_id, season_number, start, opponent) VALUES (121, 12, 2, '2021-08-13', 'Y')")
        self.assertEqual(battle_service.standings().teamevent_id, 12)

    def test_members_are_listed_without_scores(self) -> None:
        self.add_match(111, "2021-08-06", {0: 31234, 1: 20000, 2: 10000})
        output = self.capture_stdout(battle_output.print_standings, battle_service.standings(TARGET))
        self.assertNotIn("31234", output)
        self.assertNotIn("124.936", output)  # nor the team sum
        self.assertIn(" · ".join(m.name for m in self.drawn.teams[0].members), output)


class DiscordTableTests(BattleTestCase):
    def test_short_names_drop_clan_tags(self) -> None:
        cases = {
            "PL|Lebe|S2W": "Lebe", "PL|Turbo|G": "Turbo", "G| El B@rt0": "El B@rt0",
            "PL Mr.L": "Mr.L", "||Jahziel": "Jahziel", "TT|Energy 4K": "Energy 4K",
            "PL|1HP|AL": "1HP", "HDK#superior": "HDK#superior", "NKHanma love": "NKHanma love",
        }
        for name, expected in cases.items():
            with self.subTest(name=name):
                self.assertEqual(battle_output.short_name(name), expected)

    def table(self) -> str:
        return battle_output.format_standings_discord(battle_service.standings(TARGET))

    def test_colliding_short_names_keep_the_full_name(self) -> None:
        self.sql("UPDATE players SET name = 'J@n' WHERE id = 100")
        self.sql("UPDATE players SET name = 'PL|J@n' WHERE id = 105")
        self.sql("UPDATE players SET name = 'PL|Lebe|S2W' WHERE id = 106")
        battle_service.draw(TARGET, names=["A", "B", "C"])
        table = self.table()
        self.assertIn("PL\\|J@n", table)  # full, with the pipe escaped
        self.assertIn(" J@n", table)
        self.assertIn("Lebe", table)
        self.assertNotIn("S2W", table)

    def test_columns_line_up_inside_the_code_spans(self) -> None:
        battle_service.draw(TARGET, names=["A", "A Much Longer Name", "C"])
        spans = [line.split("`")[1] for line in self.table().splitlines() if line.startswith("`")]
        self.assertEqual(len(spans), 4)  # head + three teams
        self.assertEqual(len({len(span) for span in spans}), 1)
        self.assertFalse(any(ord(ch) > 0x2000 for span in spans for ch in span))  # no emoji in a span

    def test_winner_crown_sits_outside_the_span(self) -> None:
        drawn = battle_service.draw(TARGET, names=["A", "B", "C"])
        self.sql("INSERT INTO match (id, teamevent_id, season_number, start, opponent) VALUES (111, 11, 2, '2021-08-06', 'X')")
        for i, team in enumerate(drawn.teams):
            for m in team.members:
                self.sql("INSERT INTO matchscore (match_id, player_id, score, points) VALUES (111, ?, ?, 0)",
                         (m.player_id, 10000 * (i + 1)))
        self.sql("UPDATE teamevent SET closed_by_match_id = 111 WHERE id = 11")
        table = self.table()
        self.assertIn("· Endstand 🏆**", table)
        winner_line = next(line for line in table.splitlines() if "🏆 " in line and line.startswith("`"))
        self.assertIn("` 🏆 ", winner_line)
        self.assertLess(len(table), 1990)
