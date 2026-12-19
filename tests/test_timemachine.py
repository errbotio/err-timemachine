import importlib.metadata
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest
from errbot.backends.base import Message
from errbot.backends.test import TestPerson
from errbot.utils import entry_point_plugins, find_roots

from timemachine.timemachine import SUBDIR, _extract_identity_parts

pytest_plugins = ["errbot.backends.test"]


class TestPackaging:
    def test_entry_point_registered(self):
        eps = importlib.metadata.entry_points(group="errbot.plugins")
        names = [ep.name for ep in eps]
        assert "timemachine" in names

        ep = next(ep for ep in eps if ep.name == "timemachine")
        plugin_cls = ep.load()
        assert plugin_cls.__name__ == "TimeMachine"

    def test_entry_point_discovers_plug_file(self):
        paths = entry_point_plugins("errbot.plugins")
        plug_files = [Path(p) / "timemachine.plug" for p in paths if (Path(p) / "timemachine.plug").exists()]
        assert plug_files, "Expected timemachine.plug to be discoverable via errbot.plugins entry point"

    def test_repo_root_discovers_plug_file(self):
        repo_root = Path(__file__).resolve().parent.parent
        roots = find_roots(str(repo_root))
        expected = str(repo_root / "src" / "timemachine")
        assert expected in roots


class TestHelpers:
    @pytest.mark.parametrize(
        ("identity", "expected"),
        [
            (None, ("", "", "")),
            (
                SimpleNamespace(node="alice", domain="example.com", resource="mobile"),
                ("alice", "example.com", "mobile"),
            ),
            (
                SimpleNamespace(node="alice", domain="example.com", resource=None),
                ("alice", "example.com", ""),
            ),
            (TestPerson("alice@localhost"), ("alice", "localhost", "")),
            (TestPerson("alice@localhost", client="web"), ("alice", "localhost", "web")),
            (TestPerson("alice@localhost/desktop"), ("alice", "localhost", "desktop")),
            (TestPerson("@alice", nick="alice"), ("alice", "", "")),
            (TestPerson("bob"), ("bob", "", "")),
        ],
    )
    def test_extract_identity_parts(self, identity, expected):
        assert _extract_identity_parts(identity) == expected


class TestTimeMachineCommands:
    def _plugin(self, testbot):
        return testbot.bot.plugin_manager.plugins["TimeMachine"]

    def _add_doc(
        self,
        plugin,
        *,
        ts,
        body,
        from_node="alice",
        from_domain="example.com",
        from_resource="res",
        to_node="room",
        to_domain="conf.example.com",
        to_resource="",
    ):
        with plugin._write_lock:
            with plugin.ix.writer(timeout=5.0) as writer:
                writer.add_document(
                    ts=ts,
                    from_node=from_node,
                    from_domain=from_domain,
                    from_resource=from_resource,
                    to_node=to_node,
                    to_domain=to_domain,
                    to_resource=to_resource,
                    body=body,
                )

    def test_plugin_loads_and_shows_in_status(self, testbot):
        testbot.push_message("!status plugins")
        assert "TimeMachine" in testbot.pop_message()

    def test_index_created_in_bot_data_dir_and_reopened(self, testbot):
        plugin = self._plugin(testbot)
        index_dir = Path(plugin.bot_config.BOT_DATA_DIR) / SUBDIR
        assert index_dir.is_dir()

        ts = datetime(2026, 8, 26, 12, 0, 0)
        self._add_doc(plugin, ts=ts, body="persisted message")

        plugin.deactivate()
        plugin.activate()

        results = plugin.search(plugin.parser.parse("persisted"))
        assert len(results) == 1
        assert results[0]["body"] == "persisted message"

    def test_callback_message_indexes_messages_and_skips_empty(self, testbot):
        plugin = self._plugin(testbot)
        sender = TestPerson("alice@example.com", client="laptop")
        recipient = TestPerson("bot@example.com")

        plugin.callback_message(Message(body="", frm=sender, to=recipient))
        plugin.callback_message(Message(body="hello timemachine", frm=sender, to=recipient))

        results = plugin.search(plugin.parser.parse("timemachine"))
        assert len(results) == 1
        doc = results[0]
        assert doc["body"] == "hello timemachine"
        assert doc["from_node"] == "alice"
        assert doc["from_domain"] == "example.com"
        assert doc["from_resource"] == "laptop"
        assert doc["to_node"] == "bot"
        assert doc["to_domain"] == "example.com"
        assert doc["to_resource"] == ""

    def test_callback_message_handles_concurrent_writes(self, testbot):
        plugin = self._plugin(testbot)
        sender = TestPerson("alice@example.com")
        recipient = TestPerson("bot@example.com")

        def index_msg(i):
            plugin.callback_message(Message(body=f"concurrentmsg token{i}", frm=sender, to=recipient))

        with ThreadPoolExecutor(max_workers=4) as pool:
            list(pool.map(index_msg, range(8)))

        results = plugin.search(plugin.parser.parse("concurrentmsg"))
        assert len(results) == 8

    def test_q_command_searches_body_fields_and_dates(self, testbot):
        plugin = self._plugin(testbot)
        self._add_doc(
            plugin,
            ts=datetime(2026, 8, 26, 10, 30, 0),
            from_node="alice",
            body="first blah message",
        )
        self._add_doc(
            plugin,
            ts=datetime(2026, 8, 26, 9, 15, 0),
            from_node="bob",
            body="earlier blah message",
        )
        self._add_doc(
            plugin,
            ts=datetime(2026, 8, 28, 14, 0, 0),
            from_node="carol",
            body="later blah message",
        )

        testbot.push_message("!q blah AND ts:[20260826 TO 20260827]")
        response = testbot.pop_message()
        assert "Interpreted your query as" in response
        assert "2026-08-26 09:15:00 bob : earlier blah message" in response
        assert "2026-08-26 10:30:00 alice : first blah message" in response
        assert "later blah message" not in response
        assert response.index("earlier blah message") < response.index("first blah message")

        testbot.push_message("!q from_node:carol")
        response = testbot.pop_message()
        assert "2026-08-28 14:00:00 carol : later blah message" in response
        assert "first blah message" not in response

        testbot.push_message("!q nonexistentterm")
        response = testbot.pop_message()
        assert "Interpreted your query as" in response
        assert "first blah message" not in response

    def test_justnow_lasthour_lastday_commands(self, testbot):
        plugin = self._plugin(testbot)
        now = datetime.now()

        self._add_doc(plugin, ts=now - timedelta(minutes=2), from_node="alice", body="recent two minutes")
        self._add_doc(plugin, ts=now - timedelta(minutes=30), from_node="bob", body="half hour ago")
        self._add_doc(plugin, ts=now - timedelta(hours=5), from_node="carol", body="five hours ago")
        self._add_doc(plugin, ts=now - timedelta(days=2), from_node="dave", body="two days ago")

        testbot.push_message("!justnow")
        justnow_resp = testbot.pop_message()
        assert "recent two minutes" in justnow_resp
        assert "half hour ago" not in justnow_resp
        assert "five hours ago" not in justnow_resp
        assert "two days ago" not in justnow_resp

        testbot.push_message("!lasthour")
        lasthour_resp = testbot.pop_message()
        assert "recent two minutes" in lasthour_resp
        assert "half hour ago" in lasthour_resp
        assert "five hours ago" not in lasthour_resp
        assert "two days ago" not in lasthour_resp

        testbot.push_message("!lastday")
        lastday_resp = testbot.pop_message()
        assert "recent two minutes" in lastday_resp
        assert "half hour ago" in lastday_resp
        assert "five hours ago" in lastday_resp
        assert "two days ago" not in lastday_resp
