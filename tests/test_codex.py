"""Offline checks for Codex accounting. No CLI authentication or provider calls."""

import csv
import io
import json
import os
import sys
import threading
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import IsolatedAsyncioTestCase, TestCase
from unittest.mock import patch

import httpx

from ecoagent.api import create_app
from ecoagent.audit import Registry
from ecoagent.codex import Events, _execute, run_codex, usage_csv, usage_report
from ecoagent.lab import History
from ecoagent.settings import ROOT, Invalid
from tests.test_core import Runtime


def completed(n=100, out=10, **extra):
    return json.dumps(
        {"type": "turn.completed", "usage": {"input_tokens": n, "output_tokens": out, **extra}}
    )


def fake_exec(command, prompt, directory, events, cancel, timeout):
    events.read('{"type":"item.completed","item":{"type":"agent_message","text":"private answer"}}')
    events.read(completed(cached_input_tokens=70, reasoning_output_tokens=3))
    return "completed"


class Accounting(TestCase):
    def test_multiple_turns_and_included_counters(self):
        events = Events()
        events.read(completed(100, 50, cached_input_tokens=77, reasoning_output_tokens=25))
        events.read(completed(300, 60, cached_input_tokens=55, reasoning_output_tokens=35))
        events.read('{"type":"item.completed","usage":{"input_tokens":12345}}')
        events.read('{"type":"token_count","usage":{"input_tokens":54321}}')
        row = events.usage()
        self.assertEqual(row["turns"], 2)
        self.assertEqual(row["input_tokens"], 400)
        self.assertEqual(row["output_tokens"], 110)
        self.assertEqual(row["cached_input_tokens"], 132)
        self.assertEqual(row["reasoning_output_tokens"], 60)
        self.assertEqual(row["total_tokens"], 510)

    def test_unavailable_is_distinct_from_zero(self):
        events = Events()
        for raw in [
            "",
            "not json",
            "{}",
            "[]",
            '{"type":"turn.completed"}',
            completed(-1),
            completed(True),
            completed(1.5),
            completed(1, None),
        ]:
            events.read(raw)
        self.assertEqual(events.usage()["reported_turns"], 0)
        self.assertIsNone(events.usage()["total_tokens"])
        events.read(completed(0, 0, cached_input_tokens=7, reasoning_output_tokens=-2))
        row = events.usage()
        self.assertEqual(row["total_tokens"], 0)
        self.assertEqual(row["reported_turns"], 1)
        self.assertIsNone(row["cached_input_tokens"])
        self.assertIsNone(row["reasoning_output_tokens"])

    def test_only_the_final_message_is_returned(self):
        events = Events()
        for kind, text in [
            ("agent_message", "Starting"),
            ("reasoning", "test"),
            ("agent_message", "Done"),
        ]:
            events.read(json.dumps({"type": "item.completed", "item": {"type": kind, "text": text}}))
        events.read('{"type":"error","message":"Network retry"}')
        events.read('{"type":"item.completed","item":{"type":"command_execution","text":"test"}}')
        self.assertFalse(events.failed)
        self.assertEqual(events.answer, "Done")

    def test_real_subprocess_piped_utf8_and_failure(self):
        events = Events()
        script = (
            "import sys;assert sys.stdin.buffer.read().decode()=='π --write';"
            "print('ignored');print(" + repr(completed(8, 6)) + ")"
        )
        status = _execute(
            [sys.executable, "-c", script], "π --write", ROOT, events, threading.Event(), 5
        )
        self.assertEqual((status, events.usage()["total_tokens"]), ("completed", 14))
        failed = Events()
        script = """print('{"type":"turn.failed","error":{"message":"not logged in secret"}}')"""
        status = _execute([sys.executable, "-c", script], "test", ROOT, failed, threading.Event(), 5)
        self.assertEqual(status, "failed")
        self.assertIn("codex login", failed.problem)
        self.assertNotIn("secret", failed.problem)

    def test_subprocess_timeout_and_stop(self):
        cancel = threading.Event()
        command = [sys.executable, "-c", "import time;time.sleep(30)"]
        self.assertEqual(_execute(command, "test", ROOT, Events(), cancel, 0.01), "timeout")
        cancel.set()
        self.assertEqual(_execute(command, "test", ROOT, Events(), cancel, 5), "cancelled")


class Integration(IsolatedAsyncioTestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        # Restoring the native Windows environment can drop empty Git config variables.
        self.enterContext(
            patch("os.environ", os.environ | {"ECO_CODEX_DB": str(self.root / "codex.sqlite")})
        )
        self.binary = self.enterContext(patch("ecoagent.codex.executable", return_value="codex.exe"))
        self.execute = self.enterContext(patch("ecoagent.codex._execute", side_effect=fake_exec))

    def test_cli_dashboard_share_metrics_without_text(self):
        self.assertEqual(usage_report()["totals"]["runs"], 0)
        query = "--write ; private prompt"
        for source in ["terminal", "dashboard"]:
            result = run_codex(query, directory=self.root, source=source, write=True)
            self.assertEqual(result["answer"], "private answer")
            command, text, *_ = self.execute.call_args.args
            self.assertEqual(text, query)
            self.assertNotIn(query, command)
            self.assertEqual(command[-1], "-")
            self.assertIn("--ephemeral", command)
            self.assertIn("workspace-write" if source == "terminal" else "read-only", command)
        report = usage_report()
        self.assertEqual(report["totals"]["total_tokens"], 220)
        self.assertEqual(report["totals"]["cached_input_tokens"], 140)
        self.assertEqual(report["totals"]["reasoning_output_tokens"], 6)
        self.assertEqual(report["totals"]["measured"], 2)
        rows = list(csv.DictReader(io.StringIO(usage_csv())))
        self.assertEqual([r["source"] for r in rows], ["dashboard", "terminal"])
        self.assertNotIn("private", usage_csv() + json.dumps(report))
        self.assertNotIn(b"private", (self.root / "codex.sqlite").read_bytes())

    def test_failed_runs_and_missing_usage(self):
        self.execute.side_effect = None
        self.execute.return_value = "timeout"
        row = run_codex("test", directory=self.root)["run"]
        self.assertEqual(row["status"], "timeout")
        self.assertIsNone(row["total_tokens"])
        self.assertIsNone(usage_report()["totals"]["total_tokens"])
        self.assertEqual(usage_report()["totals"]["measured"], 0)
        self.binary.return_value = None
        with self.assertRaises(Invalid):
            run_codex("test", directory=self.root)
        self.assertFalse(usage_report()["installed"])

    def test_storage_error_preserves_the_answer_and_counts(self):
        with patch("ecoagent.codex.record", side_effect=OSError("private path")):
            result = run_codex("test", directory=self.root)
        self.assertEqual(result["answer"], "private answer")
        self.assertEqual(result["run"]["total_tokens"], 110)
        self.assertIn("could not be saved", result["error"])
        self.assertNotIn("private path", result["error"])

    def test_incomplete_turn_is_labeled_and_known_totals_survive(self):
        def partial(command, prompt, directory, events, cancel, timeout):
            events.read(completed(9, 4))
            events.read('{"type":"turn.completed"}')
            return "completed"

        run_codex("first", directory=self.root)
        self.execute.side_effect = partial
        run_codex("second", directory=self.root)
        totals = usage_report()["totals"]
        self.assertEqual((totals["runs"], totals["measured"], totals["partial"]), (2, 2, 1))
        self.assertEqual(totals["total_tokens"], 123)
        self.assertIsNone(totals["cached_input_tokens"])

    def test_invalid_prompts_do_not_start_processes(self):
        for text in [None, " ", "a\0b", "a" * 24001]:
            with self.assertRaises(Invalid):
                run_codex(text, directory=self.root)
        self.execute.assert_not_called()

    async def test_loopback_guard_and_isolation(self):
        app = create_app(
            4399, Runtime, lambda: History(":memory:"), lambda: Registry(self.root / "router.json")
        )
        async with (
            app.router.lifespan_context(app),
            httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app), base_url="http://127.0.0.1:4399"
            ) as client,
        ):
            url = "/api/codex"
            for value in [
                {},
                {"query": " "},
                {"query": "x", "write": True},
                {"query": "x", "cd": "/"},
                {"query": "x", "mode": "write"},
                {"query": "x", "mode": "compare", "write": True},
                {"query": "x", "mode": "preview", "cd": "/"},
                {"query": "x", "mode": ["rag"]},
                {"query": "x", "mode": "route", "write": True},
                {"query": "x", "mode": "local-only", "cd": "/"},
                {"query": "x", "mode": "compare-route", "expected": ["x"]},
                {"query": "x", "mode": "route", "expected": "x"},
            ]:
                self.assertEqual((await client.post(url, json=value)).status_code, 400)
            other = await client.post(url, json={"query": "x"}, headers={"Origin": "http://other.test"})
            self.assertEqual(other.status_code, 403)
            self.execute.assert_not_called()
            response = await client.post(url, json={"query": "private prompt"})
            result = json.loads(response.text)["data"]
            self.assertEqual(result["run"]["source"], "dashboard")
            self.assertEqual(self.execute.call_args.args[2], ROOT)
            self.assertIn("read-only", self.execute.call_args.args[0])
            self.assertEqual((await client.get(url)).json()["rows"][0], result["run"])
            self.assertNotIn("private", (await client.get(url + ".csv")).text)
            self.assertEqual((await client.get("/api/history")).json(), [])
