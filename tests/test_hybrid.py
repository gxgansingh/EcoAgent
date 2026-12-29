"""Offline routing regression tests. All Codex calls and Qwen engines here are simulated."""

import csv
import io
import json
import os
import subprocess
import tempfile
import threading
from pathlib import Path
from unittest import TestCase
from unittest.mock import Mock, patch

from ecoagent.codex import run_codex, usage_report
from ecoagent.hybrid import decide, matches, routes_csv, sequence_output, summarize
from ecoagent.settings import Invalid
from tests.test_codex import completed, fake_exec
from tests.test_core import StubEngine


class Decisions(TestCase):
    def test_capabilities_and_context_override_length(self):
        self.assertEqual(decide("What is HTTP?", None)[0], "small")
        self.assertEqual(decide("Explain binary search", None)[0], "large")
        self.assertEqual(decide("Why?", {"matches": [1], "chars": 40})[0], "large")
        for q, ctx in [
            ("What?", {"matches": []}),
            ("Debug this", None),
            ("Can you edit this file?", None),
            ("Compare one.py to two.py", None),
            ("x" * 2100, None),
        ]:
            self.assertEqual(decide(q, ctx)[0], "codex")

    def test_safe_trace_is_bounded_and_never_executes_code(self):
        self.assertEqual(sequence_output("What prints?\nxs = [9,3,6]\nprint(sorted(xs)[-2])"), "6")
        self.assertEqual(sequence_output("What prints?\nprint(len('abcd'))"), "4")
        for body in [
            "import sys\nprint(sys.version)",
            "print(open('missing'))",
            "print((lambda: 1)())",
            "x=[1]\nx.append(2)\nprint(x[1])",
            "print(sorted([4,2], reverse=True))",
            "print(1/0)",
            "print('x'*30000000)",
            "sorted=1\nprint(sorted([2]))",
        ]:
            self.assertIsNone(sequence_output("Trace this\n" + body))

    def test_whole_answer_not_substrings(self):
        self.assertTrue(matches("  hello\n", "hello"))
        self.assertTrue(matches("\x60key\x60", "key"))
        for answer in ["key is the answer", "KEY", "not key", "key."]:
            self.assertFalse(matches(answer, "key"))


class Hybrid(TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        base = Path(temp.name)
        self.root = base / "repo"
        self.root.mkdir()
        subprocess.run(["git", "init", "-q", str(self.root)], check=True)
        self.db = base / "metrics.sqlite"
        self.enterContext(
            patch(
                "os.environ",
                os.environ | {"ECO_CODEX_DB": str(self.db), "ECO_CODE_INDEX": str(base / "index")},
            )
        )
        self.engine = StubEngine(small="local-reference-27", large="longer answer")
        self.binary = self.enterContext(patch("ecoagent.codex.executable", return_value="codex.exe"))
        self.provider = self.enterContext(patch("ecoagent.codex._execute", side_effect=fake_exec))

    def call(self, query="What is a queue?", mode="route", **options):
        return run_codex(query, directory=self.root, mode=mode, engine=self.engine, **options)

    def test_local_only_and_standalone_do_not_create_provider_runs(self):
        self.binary.return_value = None
        row = self.call()["routing"]
        self.assertEqual(row["final"], "small")
        self.assertEqual(row["provider_tokens"], 0)
        self.assertGreater(row["local_input"], 0)
        self.assertGreater(row["local_output"], 0)
        self.assertEqual(self.call("Explain recursion", mode="local-only")["routing"]["final"], "large")
        report = usage_report()
        self.assertEqual(report["totals"]["runs"], 0)
        self.assertEqual(report["routing"]["summary"]["runs"], 2)
        self.assertIsNone(report["routing"]["summary"]["savings"])
        self.provider.assert_not_called()

    def test_read_only_scoring_and_privacy(self):
        prompt = "What is attention?"
        result = self.call(prompt, mode="compare-route", expected="local-reference-27")
        self.assertTrue(result["routing"]["correct"])
        self.assertFalse(result["routing"]["baseline_correct"])
        self.assertEqual(result["comparison"]["saved"], 110)
        self.provider.assert_called_once()
        command, text, *_ = self.provider.call_args.args
        self.assertIn("read-only", command)
        self.assertEqual(text, prompt)
        self.assertNotIn("local-reference-27", " ".join(self.engine.calls[0][1]))
        record = usage_report()
        self.assertEqual(record["totals"]["runs"], 1)
        self.assertEqual(record["routing"]["summary"]["scored"], 1)
        self.assertEqual(record["comparisons"]["count"], 0)
        self.assertEqual(record["optimization"]["count"], 0)
        self.assertEqual(len(list(csv.DictReader(io.StringIO(routes_csv())))), 1)
        for marker in ("attention", "private answer", "local-reference-27", str(self.root)):
            self.assertNotIn(marker, routes_csv() + json.dumps(record))
            self.assertNotIn(marker.encode(), self.db.read_bytes())

    def test_escalation_includes_all_attempts_and_never_uses_reference(self):
        self.engine = StubEngine("cannot determine", "42")
        result = self.call("What is 6 times 7?", mode="compare-route", expected="not the answer")
        row = result["routing"]
        self.assertFalse(row["correct"])
        self.assertEqual(row["final"], "large")
        self.assertEqual(row["local_input"], sum(a["input"] for a in row["attempts"]))
        self.assertEqual(len(row["attempts"]), 2)
        self.assertEqual(self.provider.call_count, 1)
        self.assertIsNone(self.call(mode="compare-route")["routing"]["correct"])
        self.assertEqual(usage_report()["routing"]["summary"]["scored"], 1)

    def test_high_confidence_disagreement_reaches_codex(self):
        self.engine.generate = Mock(return_value=("4", 1, "eos", 0.99999))
        result = self.call(
            "What prints?\nitems = [4,2,7]\nprint(sorted(items)[0])", mode="compare-route"
        )
        row = result["routing"]
        self.assertEqual(row["final"], "codex")
        self.assertIn("trace", row["attempts"][0]["issue"])
        self.assertEqual(self.provider.call_count, 2)
        self.assertNotEqual(row["baseline_id"], row["provider_id"])
        self.assertEqual(result["comparison"]["saved"], 0)
        self.assertEqual(usage_report()["totals"]["total_tokens"], 220)

    def test_missing_model_and_write_modes(self):
        self.engine = False
        with self.assertRaises(Invalid):
            self.call(mode="compare-route")
        self.provider.assert_not_called()
        self.assertEqual(self.call()["routing"]["final"], "codex")
        self.call(write=True)
        self.assertIn("workspace-write", self.provider.call_args.args[0])
        self.assertEqual(self.provider.call_count, 2)
        for mode in ("compare-route", "local-only"):
            with self.assertRaises(Invalid):
                self.call(mode=mode, write=True)
        self.assertEqual(self.provider.call_count, 2)

    def test_never_escalate_local_only_sensitive_or_cancelled_work(self):
        self.engine = StubEngine("", "")
        cancel = threading.Event()
        cancel.set()
        for kwargs in [
            {"mode": "local-only"},
            {"query": "Explain a@example.org"},
            {"mode": "compare-route", "query": "Debug a@example.org"},
            {"cancel": cancel},
            {"expected": "secret"},
            {"mode": "compare-route", "expected": " "},
        ]:
            with self.assertRaises(Invalid):
                self.call(**kwargs)
        self.provider.assert_not_called()

    def test_missing_or_partial_usage_cannot_appear_as_savings(self):
        def partial(command, prompt, directory, events, cancel, timeout):
            events.read(completed())
            events.read('{"type":"turn.completed"}')
            return fake_exec(command, prompt, directory, events, cancel, timeout)

        self.provider.side_effect = partial
        self.assertTrue(self.call(mode="compare-route")["error"])
        self.assertEqual(usage_report()["routing"]["summary"]["comparisons"], 0)
        self.assertFalse(self.engine.calls)

    def test_modified_workspace_drops_comparison(self):
        def edit(*args):
            (self.root / "new.py").write_text("v = 1", encoding="utf8")
            return fake_exec(*args)

        self.provider.side_effect = edit
        with self.assertRaisesRegex(Invalid, "changed"):
            self.call(mode="compare-route")
        self.assertEqual(usage_report()["routing"]["summary"]["runs"], 0)

    def test_weighted_signed_savings(self):
        def row(before, after):
            return {
                "final": "codex",
                "initial": "codex",
                "correct": None,
                "baseline_correct": None,
                "baseline_tokens": before,
                "provider_tokens": after,
                "local_input": 0,
                "local_output": 0,
            }

        summary = summarize([row(100, 90), row(20, 40), row(None, 170)])
        self.assertEqual(summary["comparisons"], 2)
        self.assertAlmostEqual(summary["savings"]["fraction"], -10 / 120)
        self.assertIsNone(summarize([row(0, 12)])["savings"]["fraction"])
