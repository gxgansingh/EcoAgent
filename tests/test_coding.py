"""Offline tests for checked coding, provider accounting and the portable report."""

import csv
import io
import os
import tempfile
import threading
from contextlib import nullcontext
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch

from ecoagent import checks, codex, coding, coding_study, hybrid, study
from ecoagent.settings import Invalid, encode
from tests.test_codex import completed
from tests.test_core import StubEngine

TASK = "Implement double the integer x."
PUBLIC = {"language": "python", "cases": [[{"x": 19843}, 39686], [{"x": -1}, -2]]}
PRIVATE = {"language": "python", "cases": [[{"x": 58173}, 116346], [{"x": 0}, 0]]}
SQL = {
    "language": "sqlite",
    "schema": {"queue": {"name": "TEXT", "pending": "INTEGER"}},
    "cases": [
        [{"queue": [["load", 1], ["copy", 0], ["build", 1]]}, [["build"], ["load"]]],
        [{"queue": []}, []],
    ],
}


class Checks(TestCase):
    def test_distinct_splits_and_frozen_prompts(self):
        tasks = coding_study.tasks()
        self.assertEqual(len(tasks), 96)
        self.assertEqual(sum(t[3]["language"] == "python" for t in tasks), 48)
        for name, prompt, family, public, private in tasks:
            with self.subTest(name):
                self.assertEqual(len(public["cases"]), 4)
                self.assertGreaterEqual(len(private["cases"]), 4)
                self.assertFalse(
                    {encode(x) for x, _ in public["cases"]} & {encode(x) for x, _ in private["cases"]}
                )
                self.assertTrue(family.startswith(("py-", "sql-")))
                text = coding.request(prompt, public)
                self.assertEqual(hybrid.decide(text, None)[0], "codex")

    def test_types_and_supported_expression(self):
        self.assertTrue(checks.passes("x + x", PUBLIC))
        self.assertFalse(checks.passes("x * x", PUBLIC))
        self.assertFalse(checks.equal(True, 1))
        self.assertFalse(checks.equal([False], [0]))
        self.assertTrue(checks.equal([3 / 10], [0.1 + 0.2]))
        self.assertEqual(
            checks.expression("sorted(items,reverse=True)[:2]", {"items": [3, 2, 4]}), [4, 3]
        )
        self.assertEqual(checks.expression("name.strip().lower()", {"name": " APP "}), "app")
        self.assertEqual(
            checks.clean_answer("\x60\x60\x60python\nreturn x+x\n\x60\x60\x60", "python"), "x+x"
        )

    def test_coverage_rule_uses_examples_only(self):
        decisions = {
            "language": "python",
            "cases": [[{"a": 1, "b": 0}, False], [{"a": 1, "b": 1}, True]],
        }
        self.assertIn("Boolean", coding.coverage_issue(decisions))
        decisions["cases"].append([{"a": 0, "b": 1}, False])
        self.assertIsNone(coding.coverage_issue(decisions))
        for left, right, again, result in [
            ("key:foo", "foo", "key:key:foo", "key:foo"),
            ("a.log", "a", "a.log.log", "a.log"),
        ]:
            cases = {"language": "python", "cases": [[{"s": left}, right], [{"s": "plain"}, "plain"]]}
            self.assertIn("repeated", coding.coverage_issue(cases))
            cases["cases"].append([{"s": again}, result])
            self.assertIsNone(coding.coverage_issue(cases))
        self.assertIsNone(coding.coverage_issue(SQL))
        events = {
            "language": "sqlite",
            "schema": {"logs": {"city": "TEXT", "timestamp": "TEXT", "seq": "INTEGER"}},
            "cases": [
                [{"logs": []}, []],
                [{"logs": [["A", "10:40", 1], ["B", "10:40", 2]]}, [["A", 1], ["B", 2]]],
            ],
        }
        task = "Find the latest event per city. Break ties by lowest seq."
        self.assertIn("tie", coding.coverage_issue(events, task))
        events["cases"][1][0]["logs"].append(["A", "10:40", 3])
        self.assertIsNone(coding.coverage_issue(events, task))

    def test_untrusted_expressions(self):
        for line in [
            "import os",
            "x.__class__",
            "__import__('os')",
            "open('missing')",
            "x**999999",
            "x/0",
            "'a'*1000000",
            "(lambda: 1)()",
            "[k for k in []]",
            "x " + "+1" * 200,
        ]:
            self.assertFalse(checks.passes(line, PUBLIC))

    def test_in_memory_sql_and_order(self):
        text = checks.prompt("Write a query", checks.validate(SQL))
        self.assertIn('CREATE TABLE "queue"', text)
        self.assertNotIn("build", text)
        good = "SELECT name FROM queue WHERE pending=1 ORDER BY name"
        self.assertTrue(checks.passes(good, SQL))
        self.assertFalse(checks.passes("SELECT name FROM queue WHERE pending=1", SQL))
        for query in [
            good + "; DELETE FROM queue",
            "PRAGMA user_version",
            "SELECT * FROM codex_runs",
            "SELECT load_extension('x')",
            "ATTACH DATABASE 'x' AS leak",
            "SELECT * FROM sqlite_schema",
            "WITH t AS (SELECT 1) DELETE FROM queue",
        ]:
            with self.subTest(query), self.assertRaises((ValueError, checks.sqlite3.Error)):
                checks.query(query, SQL["schema"], SQL["cases"][0][0])
        self.assertTrue(checks.passes(good, SQL))

    def test_invalid_contracts(self):
        for c in [
            None,
            {},
            {"language": "java", "cases": []},
            PUBLIC | {"cases": [PUBLIC["cases"][0]] * 2},
            PUBLIC | {"cases": [[{"x": 1}, 2], [{"y": 2}, 4]]},
            SQL | {"schema": {"other": {}}},
            SQL | {"schema": {"queue": {"name": "TEXT);", "pending": "INTEGER"}}},
        ]:
            with self.assertRaises(Invalid):
                checks.validate(c)


class Coding(TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(
            patch("os.environ", os.environ | {"ECO_CODEX_DB": str(self.folder / "test.sqlite")})
        )
        self.enterContext(patch("ecoagent.codex.executable", return_value="codex.exe"))
        self.engine = StubEngine("x*2", "x+x")

        def answer(command, prompt, directory, events, cancel, timeout):
            self.assertIn("read-only", command)
            self.assertNotEqual(directory, self.folder)
            events.read(
                encode({"type": "item.completed", "item": {"type": "agent_message", "text": "2*x"}})
            )
            events.read(completed(cached_input_tokens=50))
            return "completed"

        self.provider = self.enterContext(patch("ecoagent.codex._execute", side_effect=answer))

    def run_task(self, mode="coding", **opts):
        return codex.run_codex(
            TASK, directory=self.folder, mode=mode, engine=self.engine, checks=PUBLIC, **opts
        )

    def test_small_acceptance_and_second_chance(self):
        self.assertEqual(self.run_task()["routing"]["final"], "small")
        self.engine.answers["small"] = "42"
        row = self.run_task()["routing"]
        self.assertEqual(row["final"], "large")
        self.assertEqual(row["local_output"], 4)
        self.assertTrue(row["attempts"][0]["issue"])
        self.assertTrue(row["correct"])
        self.provider.assert_not_called()

    def test_provider_is_independent_and_checks_stay_private(self):
        self.engine.answers = dict.fromkeys(("small", "large"), "0")
        row = self.run_task("compare-coding")["routing"]
        self.assertNotEqual(row["baseline_id"], row["provider_id"])
        self.assertEqual(self.provider.call_count, 2)
        self.assertTrue(row["correct"])
        self.assertEqual(row["provider_tokens"], 110)
        self.assertEqual(row["baseline_tokens"], 110)
        self.assertNotIn("19843", str(self.provider.call_args_list))
        self.assertNotIn("39686", str(self.engine.calls))
        self.assertNotIn("19843", hybrid.routes_csv())
        self.assertEqual(codex.usage_report()["routing"]["history"]["cells"], {})

    def test_failed_provider_checks_are_visible(self):
        self.engine.answers = dict.fromkeys(("small", "large"), "0")
        with patch("ecoagent.codex._execute", side_effect=lambda *args: "failed"):
            result = self.run_task()
            self.assertTrue(result["error"])
            self.assertNotIn("routing", result)
        self.assertEqual(codex.usage_report()["routing"]["summary"]["runs"], 0)
        row = codex.run_codex(
            "Implement triple the integer x.",
            directory=self.folder,
            mode="coding",
            engine=self.engine,
            checks={"language": "python", "cases": [[{"x": 1}, 3], [{"x": 3}, 9]]},
        )["routing"]
        self.assertFalse(row["correct"])
        self.assertIn("failed validation", row["reason"])

    def test_valid_sql_answer_can_finish_locally(self):
        self.engine.answers["small"] = "SELECT name FROM queue WHERE pending=1 ORDER BY name"
        result = codex.run_codex(
            "Write a query for all pending names in order.",
            directory=self.folder,
            mode="coding",
            engine=self.engine,
            checks=SQL,
        )
        self.assertEqual(result["routing"]["final"], "small")
        self.assertNotIn("build", str(self.engine.calls))
        self.provider.assert_not_called()

    def test_pilot_recheck_reuses_identical_paths_and_counts_baseline_once(self):
        ambiguous = {
            "language": "python",
            "cases": [[{"x": -1, "y": 0}, False], [{"x": 5, "y": 3}, True]],
        }
        cases = [
            ("Double", TASK, "py-numeric", PUBLIC, PRIVATE),
            ("Gate", "Implement a decision.", "py-logic", ambiguous, ambiguous),
        ]
        pilot = "initial"
        hybrid.freeze_study(pilot, coding_study.fingerprint(["coding-v1", cases]), 2, False)

        def run(resume=None, recheck=None):
            return coding_study.benchmark(lambda _: None, resume, recheck)

        with (
            patch.object(coding_study, "Engine", return_value=nullcontext(self.engine)),
            patch.object(coding_study, "tasks", return_value=cases),
        ):
            with self.assertRaises(Invalid):
                run(recheck=pilot)
            old = run(resume=pilot)
            calls = self.provider.call_count
            local = len(self.engine.calls)
            new = run(recheck=pilot)
            self.assertEqual(new["rows"][0]["previous"]["revision"], "unchanged")
            self.assertEqual(new["rows"][1]["previous"]["revision"], "rechecked")
            self.assertEqual(new["rows"][1]["initial"], "codex")
            self.assertEqual(
                [r["baseline_id"] for r in old["rows"]], [r["baseline_id"] for r in new["rows"]]
            )
            self.assertNotEqual(new["rows"][1]["provider_id"], old["rows"][1]["provider_id"])
            self.assertEqual(len(self.engine.calls), local)
            self.assertEqual(run(new["batch"], pilot)["summary"], new["summary"])
            self.assertEqual(self.provider.call_count, calls + 1)
            routed = codex.usage_report()["routing"]
            self.assertEqual(routed["summary"]["runs"], 2)
            self.assertEqual(len(routed["studies"]), 2)
            self.assertTrue(routed["studies"][1]["pilot"])
            self.assertFalse(routed["studies"][0]["pilot"])

    def test_no_writes_or_sensitive_inputs(self):
        for opts in [{"write": True}, {"expected": "wrong"}, {"mode": "standard"}]:
            with self.assertRaises(Invalid):
                self.run_task(**opts)
        with self.assertRaises(Invalid):
            coding.request("Contact a@example.org", PUBLIC)
        cancel = threading.Event()
        cancel.set()
        with self.assertRaises(Invalid):
            self.run_task(cancel=cancel)
        self.provider.assert_not_called()
        self.assertFalse(self.engine.calls)

    def test_hidden_failure_does_not_trigger_retry_and_resume_is_free(self):
        self.engine.answers["small"] = "x*2 if x else 1"
        cases = [("Double", TASK, "py-numeric", PUBLIC, PRIVATE)]
        with (
            patch.object(coding_study, "Engine", return_value=nullcontext(self.engine)),
            patch.object(coding_study, "tasks", return_value=cases),
            patch.object(coding.subprocess, "run"),
        ):
            result = coding_study.benchmark(lambda _: None)
            again = coding_study.benchmark(lambda _: None, result["batch"])
            self.assertEqual(again["summary"], result["summary"])
            self.assertEqual(result["summary"]["mix"]["small"], 1)
            self.assertEqual(result["summary"]["correct"], 0)
            self.assertEqual(result["previous"]["correct"], 1)
            self.assertEqual(result["calls"], 1)
            self.assertEqual(result["used"], 110)
            self.assertEqual(self.provider.call_count, 1)
            self.assertNotIn("58173", str(self.provider.call_args_list) + str(self.engine.calls))
            self.assertTrue(codex.usage_report()["routing"]["studies"][0]["coding"])
            cases[0] = ("Changed", TASK, "py-numeric", PUBLIC, PRIVATE)
            with self.assertRaises(Invalid):
                coding_study.benchmark(lambda _: None, result["batch"])
        with (
            patch.object(study, "coding_labels", return_value=[("Double", TASK, None)]),
            patch.object(study, "CODING", self.folder / "results.csv"),
        ):
            text = study.export_study(result["batch"])
            data = next(csv.DictReader(io.StringIO(text)))
            self.assertEqual(data["phase7_final"], "small")
            self.assertEqual(data["phase6_total"], data["baseline_total"])
            self.assertNotIn(TASK, text)
            study.CODING.write_text(text, encoding="utf-8")
            report = study.published(True)
            for field in ("summary", "previous", "calls", "used", "changes"):
                self.assertEqual(report[field], result[field])
