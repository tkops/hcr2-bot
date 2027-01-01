"""Contract tests for the coupling between bot.py and the CLI.

bot.py does not import the package - it shells out to hcr2.py and parses the
printed output with regexes. That makes the output format a contract, and these
tests pin it: they render real CLI output through the same code paths the CLI
uses and then parse it with bot.py's own patterns. If someone reformats
hcr2/output/players.py, this fails instead of the Discord bot.

Importing bot.py needs a stubbed secrets_config and argv, because it validates
its config at import time.
"""

from __future__ import annotations

import sys
import types
from pathlib import Path
from unittest import mock

import asyncio

from modules import player, quote, stats
from tests.support import TemporaryDatabaseTestCase


def _import_bot():
    """Import bot.py with stubbed secrets so it works on a fresh checkout."""
    if "bot" in sys.modules:
        return sys.modules["bot"]

    stub = types.ModuleType("secrets_config")
    stub.CONFIG = {
        "dev": {
            "TOKEN": "test-token",
            "CHANNEL_IDS": [1],
            "ADMIN_CHANNEL_IDS": [2],
            "LEADER_ROLE_IDS": [3],
            "BIRTHDAY_CHANNEL_ID": 4,
            "TEAMCHAT_CHANNEL_ID": 5,
            "BATTLE_CHANNEL_ID": 6,
        }
    }
    stub.NEXTCLOUD_AUTH = ("user", "password")

    with mock.patch.dict(sys.modules, {"secrets_config": stub}), \
            mock.patch.object(sys, "argv", ["bot.py", "dev"]):
        import bot  # noqa: PLC0415 - deliberately imported under stubs
    return bot


bot = _import_bot()


class BotOutputContractTests(TemporaryDatabaseTestCase):
    def test_player_show_output_is_parsable_by_bot_regexes(self) -> None:
        output = self.capture_stdout(player.handle_command, "show", ["--id", "1"])

        self.assertIsNotNone(bot.ID_LINE_RE.search(output), output)
        self.assertEqual(bot.ID_LINE_RE.search(output).group(1), "1")
        self.assertIsNotNone(bot.NAME_LINE_RE.search(output), output)
        self.assertEqual(bot.NAME_LINE_RE.search(output).group(1).strip(), "Alice")

    def test_bot_helpers_extract_id_and_name_from_show_output(self) -> None:
        output = self.capture_stdout(player.handle_command, "show", ["--id", "1"])

        self.assertEqual(bot._parse_player_name_from_show(output), "Alice")
        fields = bot._parse_show_fields(output)
        self.assertEqual(fields.get("ID"), "1")
        self.assertEqual(fields.get("Name"), "Alice")

    def test_birthday_ids_marker_is_parsable(self) -> None:
        output = self.capture_stdout(player.handle_command, "bday", ["today"])

        # The marker line is only emitted when somebody has a birthday today,
        # so assert on the pattern itself rather than on today's data.
        # Returned as strings because they go straight back into a CLI call.
        self.assertEqual(bot._parse_birthday_ids("BIRTHDAY_IDS: 1, 2, 3"), ["1", "2", "3"])
        self.assertEqual(bot._parse_birthday_ids("no marker here"), [])
        if "BIRTHDAY_IDS:" in output:
            self.assertTrue(bot._parse_birthday_ids(output))

    def test_team_regex_matches_the_teams_the_cli_accepts(self) -> None:
        for team in ("PLTE", "PL1", "PL9", "plte"):
            self.assertIsNotNone(bot.TEAM_RE.match(team), team)
        for team in ("PL0", "PL10", "XX", ""):
            self.assertIsNone(bot.TEAM_RE.match(team), team)


class BotErrorDetectionTests(TemporaryDatabaseTestCase):
    def test_exit_code_decides_instead_of_substring_search(self) -> None:
        self.assertTrue(bot._output_is_error(bot.CliResult("anything", ok=False)))
        self.assertFalse(bot._output_is_error(bot.CliResult("✅ done", ok=True)))

    def test_success_output_containing_error_words_is_not_an_error(self) -> None:
        """Regression: player names, opponents and notes may contain these words."""
        for text in (
            "✅ Match saved against Invalid Crew",
            "Name           : invalid_hero",
            "✅ Sheet imported (opponent: Not Found Racers)",
        ):
            with self.subTest(text=text):
                self.assertFalse(bot._output_is_error(bot.CliResult(text, ok=True)))

    def test_plain_strings_fall_back_to_the_status_prefix(self) -> None:
        self.assertTrue(bot._output_is_error("❌ Player 8 still has 786 match scores"))
        self.assertFalse(bot._output_is_error("✅ all good"))
        self.assertFalse(bot._output_is_error(""))

    def test_blocked_delete_is_reported_as_an_error(self) -> None:
        output = self.capture_stdout(player.delete_player, 1)

        self.assertTrue(bot._output_is_error(output))
        self.assertEqual(
            bot._clean_status_text(output).splitlines()[0],
            "Player 1 still has 1 match score – nothing was deleted.",
        )

    def test_cli_result_behaves_like_the_string_it_replaces(self) -> None:
        result = bot.CliResult("line one\nline two", ok=True)

        self.assertIsInstance(result, str)
        self.assertEqual(result.splitlines(), ["line one", "line two"])
        self.assertIn("line one", result)
        self.assertTrue(bool(result))
        self.assertFalse(bool(bot.CliResult("", ok=False)))


class DiscordMessageLengthTests(TemporaryDatabaseTestCase):
    """Discord drops a message over 2000 characters, so long output has to be split."""

    def test_a_long_table_is_split_on_line_boundaries(self) -> None:
        bot = _import_bot()
        text = "\n".join(f"row {index:03d} " + "x" * 40 for index in range(200))

        chunks = bot.codeblock_chunks(text, budget=500)

        self.assertGreater(len(chunks), 1)
        for chunk in chunks:
            self.assertLessEqual(len(chunk), 500)
        # nothing lost and no row cut in half
        self.assertEqual("\n".join(chunks).split("\n"), text.split("\n"))

    def test_a_single_overlong_line_is_cut_rather_than_dropped(self) -> None:
        bot = _import_bot()
        chunks = bot.codeblock_chunks("y" * 1200, budget=500)

        self.assertEqual(len(chunks), 3)
        self.assertEqual("".join(chunks), "y" * 1200)

    def test_short_output_stays_one_chunk(self) -> None:
        bot = _import_bot()
        self.assertEqual(bot.codeblock_chunks("one\ntwo", budget=500), ["one\ntwo"])

    def test_a_full_roster_ranking_fits_one_message(self) -> None:
        """49 players is the real team size - it must not need splitting at all."""
        from hcr2.models.distance import DistanceRankRow
        from hcr2.output import distances as distance_output

        bot = _import_bot()
        rows = [
            DistanceRankRow(player_id=index, name=f"PL|Longish{index:02d}", km=900 - index * 7,
                            average=800 - index * 7, weeks=8)
            for index in range(49)
        ]
        output = self.capture_stdout(distance_output.print_ranking, 2026, 34, rows)

        self.assertLessEqual(len(output) + bot.CODEBLOCK_FENCE_LEN, bot.MAX_DISCORD_MSG_LEN)



class BroomShortcutTests(TemporaryDatabaseTestCase):
    """'.B' is the short form of '.stats broom'."""

    def test_digits_become_a_top_limit(self) -> None:
        bot = _import_bot()
        self.assertEqual(bot.broom_call(["10"]), ["stats", "broom", "--top", "10"])

    def test_words_map_to_the_flags_nobody_types_in_discord(self) -> None:
        bot = _import_bot()
        self.assertEqual(bot.broom_call(["s63"]), ["stats", "broom", "--season", "63"])

    def test_leader_is_gone_instead_of_silently_doing_nothing(self) -> None:
        """Leader stehen jetzt immer in der Grundmenge, also gibt es nichts mehr
        einzuschließen. Das Wort landet unverändert im Aufruf, damit die CLI die Usage
        zeigt, statt so zu tun, als hätte es gewirkt."""
        bot = _import_bot()
        for word in ("leader", "leaders"):
            self.assertEqual(bot.broom_call([word]), ["stats", "broom", word])

    def test_all_is_gone_instead_of_silently_doing_nothing(self) -> None:
        """'.B all' stand für '--all', und das steuerte die Begründungsblöcke. Die gibt
        es nicht mehr, die Tabelle zeigt ohnehin den ganzen Topf - das Flag tat also
        nichts. Ein Wort, das stillschweigend nichts tut, ist schlechter als keins:
        'all' geht jetzt unverändert durch und die CLI zeigt die Usage."""
        bot = _import_bot()
        self.assertEqual(bot.broom_call(["all"]), ["stats", "broom", "all"])
        self.assertNotIn("--all", stats.USAGE_BROOM)

    def test_no_arguments_means_the_cli_default(self) -> None:
        bot = _import_bot()
        self.assertEqual(bot.broom_call([]), ["stats", "broom"])

    def test_a_season_is_typed_as_s_plus_number(self) -> None:
        """Der Zeitraum ist sonst immer die laufende Saison - ohne diese Form käme
        eine abgeschlossene Saison in Discord gar nicht mehr an."""
        bot = _import_bot()
        self.assertEqual(bot.broom_call(["s63"]), ["stats", "broom", "--season", "63"])
        self.assertEqual(
            bot.broom_call(["s63", "3"]),
            ["stats", "broom", "--season", "63", "--top", "3"],
        )

    def test_unknown_arguments_are_passed_through(self) -> None:
        """So '--last 80' keeps working from Discord without a mapping per flag."""
        bot = _import_bot()
        self.assertEqual(
            bot.broom_call(["--last", "80"]), ["stats", "broom", "--last", "80"]
        )

    def test_a_digit_behind_a_flag_is_that_flags_value(self) -> None:
        """Not the top limit - '.B --last 80 3' has to mean both."""
        bot = _import_bot()
        self.assertEqual(
            bot.broom_call(["--last", "80", "3"]),
            ["stats", "broom", "--last", "80", "--top", "3"],
        )

    def test_the_shortcut_is_not_public(self) -> None:
        """Both entry points have to be leader-only, and they get there differently:
        '.B' is simply absent from PUBLIC_COMMANDS, so the channel and role check in
        on_message covers it. '.stats' *is* public, which is why the broom subcommand
        needs its own explicit gate - removing that gate would expose the list.
        """
        bot = _import_bot()
        self.assertFalse(bot.is_public(".B"))
        self.assertTrue(bot.is_public(".stats"))

        source = (Path(__file__).resolve().parent.parent / "bot.py").read_text(encoding="utf-8")
        self.assertIn('if sub == "broom" and not (leader and in_admin_channel):', source)


class QuoteOfTheDayContractTests(TemporaryDatabaseTestCase):
    """The bot posts whatever `quote today --for-post` prints, and nothing when it is empty."""

    def run_job(self, outputs: dict) -> tuple[list, list, list]:
        calls, sent, admin_sent = [], [], []

        async def fake_run(args):
            calls.append(args)
            return bot.CliResult(outputs.get(tuple(args), ""), ok=True)

        class Channel:
            def __init__(self, sink):
                self.sink = sink

            async def send(self, text, **kwargs):
                self.sink.append(text)

        channels = {bot.TEAMCHAT_CHANNEL_ID: Channel(sent), bot.ADMIN_CHANNEL_IDS[0]: Channel(admin_sent)}
        with mock.patch.object(bot, "run_hcr2", fake_run), \
                mock.patch.object(bot.client, "get_channel", side_effect=channels.get):
            asyncio.run(bot.post_quote_now())
        return calls, sent, admin_sent

    def test_the_text_is_posted_and_then_marked(self) -> None:
        calls, sent, _ = self.run_job({("quote", "today", "--for-post"): "☀️ **Guten Morgen**\n> „x“\n"})
        self.assertEqual(sent, ["☀️ **Guten Morgen**\n> „x“"])
        self.assertEqual(calls[0], ["quote", "sync"])
        self.assertIn(["quote", "posted"], calls)

    def test_empty_output_means_already_posted(self) -> None:
        calls, sent, _ = self.run_job({})
        self.assertEqual(sent, [])
        self.assertNotIn(["quote", "posted"], calls)

    def test_the_reminder_goes_to_the_leaders_only_when_printed(self) -> None:
        _, _, admin = self.run_job({
            ("quote", "today", "--for-post"): "text",
            ("quote", "reminder"): "📚 Nur noch 3 ungenutzte Sprüche",
        })
        self.assertEqual(admin, ["📚 Nur noch 3 ungenutzte Sprüche"])

    def test_for_post_is_empty_once_posted_through_the_real_cli(self) -> None:
        import json
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "q.json").write_text(json.dumps([{
                "id": 1, "text": "Ein Satz.", "lang": "de", "author": "Karl Valentin",
                "source": "https://de.wikiquote.org/wiki/Karl_Valentin", "category": "humor",
            }]), encoding="utf-8")
            self.capture_stdout(quote.handle_command, "sync", ["--dir", tmp])
        first = self.capture_stdout(quote.handle_command, "today", ["--for-post"])
        self.assertIn("„Ein Satz.“", first)
        self.capture_stdout(quote.handle_command, "posted", [])
        self.assertEqual(self.capture_stdout(quote.handle_command, "today", ["--for-post"]), "")


class BattleCommandTests(TemporaryDatabaseTestCase):
    """'.battle' is public for the standings; drawing is the leader part."""

    def test_words_map_to_the_cli(self) -> None:
        self.assertEqual(bot.battle_call([]), ("table", ["battle", "show", "--discord"]))
        self.assertEqual(
            bot.battle_call(["260"]), ("table", ["battle", "show", "--event", "260", "--discord"])
        )
        self.assertEqual(bot.battle_call(["list"]), ("show", ["battle", "list"]))
        self.assertEqual(bot.battle_call(["start"]), ("draw", ["battle", "draw", "--latest"]))
        self.assertEqual(bot.battle_call(["Start", "260"]), ("draw", ["battle", "draw", "--event", "260"]))
        self.assertEqual(
            bot.battle_call(["redraw"]), ("draw", ["battle", "draw", "--latest", "--redraw"])
        )

    def test_anything_else_is_the_usage_line(self) -> None:
        for args in (["start", "x"], ["foo"], ["260", "261"], ["start", "1", "2"]):
            with self.subTest(args=args):
                self.assertEqual(bot.battle_call(args), ("usage", []))

    def test_drawing_has_its_own_gate(self) -> None:
        """.battle is public, so without this gate any member could draw and post."""
        self.assertTrue(bot.is_public(".battle"))
        source = (Path(__file__).resolve().parent.parent / "bot.py").read_text(encoding="utf-8")
        self.assertIn('if kind == "draw":\n            if not (leader and in_admin_channel):', source)

    def run_draw(self, outputs: dict, call: list) -> tuple[list, list, list]:
        calls, admin, posted = [], [], []

        async def fake_run(args):
            calls.append(args)
            text, ok = outputs.get(tuple(args), ("", True))
            return bot.CliResult(text, ok=ok)

        class Channel:
            def __init__(self, sink):
                self.sink = sink

            async def send(self, text=None, **kwargs):
                self.sink.append(text)

        with mock.patch.object(bot, "run_hcr2", fake_run), \
                mock.patch.object(bot.client, "get_channel", side_effect={bot.BATTLE_CHANNEL_ID: Channel(posted)}.get):
            asyncio.run(bot.post_battle_draw(Channel(admin), call))
        return calls, admin, posted

    def test_a_draw_goes_to_the_leaders_and_the_list_to_the_battle_channel(self) -> None:
        calls, admin, posted = self.run_draw(
            {
                ("battle", "draw", "--latest"): ("✅ Battle ausgelost: X\nTeam +1.2k", True),
                ("battle", "announce"): ("⚔️ **Battle – X**\n", True),
            },
            ["battle", "draw", "--latest"],
        )
        self.assertEqual(calls[1], ["battle", "announce"])
        self.assertEqual(posted, ["⚔️ **Battle – X**"])
        self.assertIn("✅ Teams posted to the battle channel.", admin)
        self.assertTrue(any("+1.2k" in (text or "") for text in admin))  # ratings stay with the leaders

    def test_a_draw_for_a_named_event_announces_that_event(self) -> None:
        calls, _, _ = self.run_draw(
            {("battle", "draw", "--event", "260"): ("✅ ok", True)}, ["battle", "draw", "--event", "260"]
        )
        self.assertEqual(calls[1], ["battle", "announce", "--event", "260"])

    def test_a_refused_draw_posts_nothing(self) -> None:
        calls, admin, posted = self.run_draw(
            {("battle", "draw", "--latest"): ("❌ already has a battle", False)}, ["battle", "draw", "--latest"]
        )
        self.assertEqual(posted, [])
        self.assertEqual(len(calls), 1)

    def test_without_a_battle_channel_the_leaders_are_told(self) -> None:
        """No fallback to the team chat: that is exactly where the teams should not go."""
        with mock.patch.object(bot, "BATTLE_CHANNEL_ID", None):
            _, admin, posted = self.run_draw(
                {
                    ("battle", "draw", "--latest"): ("✅ ok", True),
                    ("battle", "announce"): ("⚔️ **Battle – X**", True),
                },
                ["battle", "draw", "--latest"],
            )
        self.assertEqual(posted, [])
        self.assertTrue(any("BATTLE_CHANNEL_ID" in (text or "") for text in admin))

    def send_message(self, channel_id: int, content: str, *, leader: bool) -> list:
        """One message through the real on_message; returns the CLI calls it caused."""
        calls = []

        async def fake_run(args):
            calls.append(args)
            return bot.CliResult("⚔️ **Battle – X**", ok=True)

        async def fake_leader(_author):
            return leader

        channel = mock.Mock(id=channel_id, parent_id=None, send=mock.AsyncMock())
        message = mock.Mock(channel=channel, content=content)
        message.author.bot = False
        with mock.patch.object(bot, "run_hcr2", fake_run), mock.patch.object(bot, "is_leader", fake_leader):
            asyncio.run(bot.on_message(message))
        return calls

    def test_the_battle_channel_answers_battle_and_nothing_else(self) -> None:
        show = [["battle", "show", "--discord"]]
        self.assertEqual(self.send_message(bot.BATTLE_CHANNEL_ID, ".battle", leader=False), show)
        self.assertEqual(self.send_message(bot.CHANNEL_IDS[0], ".battle", leader=False), show)
        for content in (".donations", ".stats", ".B", ".p", "hallo"):
            with self.subTest(content=content):
                self.assertEqual(self.send_message(bot.BATTLE_CHANNEL_ID, content, leader=True), [])

    def test_battle_mode_is_for_leaders_in_the_admin_channel(self) -> None:
        call = [["battle", "off", "312", "45"]]
        admin = bot.ADMIN_CHANNEL_IDS[0]
        self.assertEqual(self.send_message(admin, ".battle off 312 45", leader=True), call)
        self.assertEqual(self.send_message(admin, ".battle on", leader=True), [["battle", "on"]])
        self.assertEqual(self.send_message(admin, ".battle off 312 45", leader=False), [])
        for channel in (bot.BATTLE_CHANNEL_ID, bot.CHANNEL_IDS[0]):
            self.assertEqual(self.send_message(channel, ".battle off 312", leader=True), [])
        self.assertEqual(bot.battle_call(["off", "Solensia"]), ("usage", []))

    def test_drawing_stays_in_the_admin_channel(self) -> None:
        self.assertEqual(self.send_message(bot.BATTLE_CHANNEL_ID, ".battle start", leader=True), [])

    def test_the_team_chat_still_takes_no_commands(self) -> None:
        self.assertEqual(self.send_message(bot.TEAMCHAT_CHANNEL_ID, ".battle", leader=True), [])
