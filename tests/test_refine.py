"""Phase 9 regression, isolation, benchmark and accounting tests. No live provider calls."""

import csv
import io
import os
import tempfile
import threading
from collections import Counter
from contextlib import closing, nullcontext
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch

from ecoagent import (
    checks,
    codex,
    coding,
    hybrid,
    refine,
    refine_study,
    repair_study,
    sequence_checks,
    study,
)
from ecoagent.settings import Invalid, encode
from tests.test_codex import completed
from tests.test_core import StubEngine


class VerificationTests(TestCase):
    def test_regression_metrics_stay_separate(self):
        replay = study.regression_report()
        self.assertEqual([r["task"] for r in replay], [40, 52, 57, 117])
        self.assertTrue(all(r["correct"] and not r["calls"] for r in replay))
        self.assertEqual(sum(r["hidden"] for r in replay), 24)

    def test_bounded_operations(self):
        data = {"xs": [-2, 4, 3], "ys": [0, 2], "s": "db:ALERT"}
        for expression, expected in (
            ("max((abs(n) for n in xs), default=0)", 4),
            ("min(map(abs, xs), default=0)", 2),
            ("[xs[i] for i in range(len(xs)-1,-1,-1)]", [3, 4, -2]),
            ("all(a <= b for a,b in zip(xs,xs[1:]))", False),
            ("[a-b for a,b in zip(xs,ys)]", [-2, 2]),
            ("sum(i*n for i,n in enumerate(xs,1))", 15),
            ("next((i for i,n in enumerate(xs) if n > 0),-1)", 1),
            ("s.split(':')[0] in {'db','web'}", True),
            ("'-'.join(x.lower() for x in s.split(':'))", "db-alert"),
        ):
            with self.subTest(expression=expression):
                self.assertEqual(sequence_checks.evaluate(expression, data), expected)

    def test_unsupported_expressions_fail_closed(self):
        contract = {"language": "python", "cases": [[{"xs": [1, 2]}, 0]]}
        for code in (
            "sum(x*0 for x in range(129))",
            "sum(0 for x in range(10**12))",
            "sum(0 for n in xs for m in xs)",
            "sum(0 for a,b in zip(xs, xs, xs))",
            "sum(0 for a,b in zip(xs, xs, strict=True))",
            "sum(0 for x in map(eval,xs))",
            "sum(0 for x in ().__class__.__bases__)",
            "sum(0 for x in enumerate(xs, 1.5))",
            "sum(0 for x in open('private'))",
            "sum(0 for x in range(1,2,0))",
            "sum(0 for x in _bounded_0)",
            "sum(0 for x in map(abs,range(500)))",
            "sum(0 for x in xs if __import__('sys'))",
            "sum(0 for x in range(2))" + " " * 1600,
        ):
            with self.subTest(expression=code):
                self.assertFalse(sequence_checks.passes(code, contract))

    def test_original_misses(self):
        examples = repair_study.tasks()
        for num, code in (
            (40, "'eu' in region.lower() or 'ap' in region.lower() or 'us' in region.lower()"),
            (52, "max((abs(s) for s in samples), default=0) if samples else 0"),
            (
                57,
                "len(readings) <= 1 or all(readings[i] <= readings[i+1] for i in range(len(readings)-1))",
            ),
            (117, "SELECT receipt, SUM(units) FROM sales GROUP BY receipt ORDER BY receipt"),
        ):
            with self.subTest(task=num):
                _, task, _, public, reserved = examples[num - 1]
                engine = StubEngine(code, code)

                def draft(key, text, *args, code=code, public=public):
                    sql = "SELECT receipt, SUM(units) OVER (PARTITION BY shop ORDER BY receipt) FROM sales ORDER BY receipt"
                    candidate = sql if "UNBOUNDED PRECEDING" in text else code
                    return candidate, {
                        "model": key,
                        "input": 10,
                        "output": 4,
                        "ms": 1,
                        "issue": None if checks.passes(candidate, public) else "Functional check failed",
                    }

                with patch.object(coding, "draft", side_effect=draft):
                    old, current, answer, _, original = refine.plan(
                        task,
                        coding.request(task, public),
                        public,
                        engine,
                        threading.Event(),
                        lambda _: None,
                    )
                self.assertEqual(original, code)
                self.assertNotEqual(current["final"], "codex")
                self.assertTrue(all(sequence_checks.passes(answer, c) for c in (public, reserved)))
                if num == 40:
                    self.assertFalse(checks.passes(original, reserved, extended=True))
                    self.assertNotEqual(answer, original)
                else:
                    self.assertEqual(old["final"], "codex")
                    self.assertTrue(old["attempts"][-1]["issue"])

    def test_category_repair_is_narrow(self):
        public = {"language": "python", "cases": [[{"level": "BETA"}, True], [{"level": "none"}, False]]}
        task = "Accept a trimmed lowercase level if it is beta or prod."
        draft = "'beta' in level.lower() or 'prod' in level.lower()"
        self.assertTrue(refine.category_contract(task, public))
        self.assertFalse(refine.category_contract("Check if it is a prefix or contains beta.", public))
        repaired = refine.exact_match(task, draft, public)
        self.assertTrue(sequence_checks.passes(repaired, public))
        self.assertFalse(sequence_checks.evaluate(repaired, {"level": "betamax"}))
        self.assertIsNone(refine.exact_match(task, draft.replace("prod", "unlisted"), public))
        self.assertIsNone(refine.exact_match(task, draft.replace(" or ", " and "), public))

    def test_suite_separation(self):
        tasks = refine_study.tasks()
        self.assertEqual(len({n for n, *_ in tasks}), 144)
        self.assertEqual(Counter(t[2] for t in tasks), dict.fromkeys(refine_study.GROUPS, 24))
        for name, task, _, public, reserved in tasks:
            with self.subTest(task=name):
                self.assertEqual((len(public["cases"]), len(reserved["cases"])), (6, 6))
                self.assertFalse(
                    {encode(x) for x, _ in public["cases"]} & {encode(x) for x, _ in reserved["cases"]}
                )
                self.assertNotIn("cases", coding.request(task, public))
        with (
            patch.object(refine_study, "labels", return_value=repair_study.labels()[:1]),
            self.assertRaises(Invalid),
        ):
            refine_study.tasks()


class RoutingTests(TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(
            patch("os.environ", os.environ | {"ECO_CODEX_DB": str(self.folder / "results.sqlite")})
        )
        self.enterContext(patch("ecoagent.codex.executable", return_value="codex.exe"))
        self.code = "max((abs(v) for v in xs), default=0)"
        self.engine = StubEngine("0", self.code)
        self.public = {"language": "python", "cases": [[{"xs": [-8193, 3]}, 8193], [{"xs": []}, 0]]}
        self.reserved = {"language": "python", "cases": [[{"xs": [2, -3]}, 3], [{"xs": [19]}, 19]]}
        self.task = "Return the largest absolute sample or zero if empty."

        def answer(command, prompt, directory, events, cancel, timeout):
            self.assertIn("read-only", command)
            self.assertNotIn("8193", prompt)
            self.assertNotIn("Rejected draft", prompt)
            self.assertNotIn("paired sequences", prompt)
            self.assertNotEqual(directory, self.folder)
            events.read(
                encode({"type": "item.completed", "item": {"type": "agent_message", "text": self.code}})
            )
            events.read(completed(cached_input_tokens=35))
            return "completed"

        self.provider = self.enterContext(patch("ecoagent.codex._execute", side_effect=answer))

    def call(self, mode="refine", **kw):
        return codex.run_codex(
            self.task, directory=self.folder, engine=self.engine, mode=mode, checks=self.public, **kw
        )

    def test_modes_independent(self):
        result = self.call()
        self.assertTrue(result["routing"]["correct"])
        self.assertEqual(result["routing"]["final"], "large")
        self.provider.assert_not_called()
        self.assertEqual(self.call("repair")["routing"]["final"], "codex")
        self.assertEqual(self.call("compare-refine")["comparison"]["saved"], 110)
        self.assertEqual(self.provider.call_count, 2)

    def test_fallback_and_limit(self):
        self.engine.answers["large"] = "0"
        row = self.call("compare-refine")["routing"]
        self.assertEqual(len(row["attempts"]), 5)
        self.assertTrue(row["attempts"][-1]["refine"])
        self.assertTrue(row["correct"] and row["baseline_correct"])
        self.assertEqual(row["final"], "codex")
        self.assertNotEqual(row["provider_id"], row["baseline_id"])
        self.assertEqual(self.provider.call_count, 2)

    def test_protected_requests(self):
        cancel = threading.Event()
        cancel.set()
        for opts in ({"write": True}, {"expected": "x"}, {"cancel": cancel}):
            with self.assertRaises(Invalid):
                self.call(**opts)
        self.provider.assert_not_called()
        self.assertFalse(self.engine.calls)

    def test_coverage_abstention(self):
        self.task = "Return a Boolean for matching pairs."
        self.public = {
            "language": "python",
            "cases": [[{"a": 1, "b": 1}, True], [{"a": 2, "b": 3}, False]],
        }
        row = self.call()["routing"]
        self.assertEqual(row["final"], "codex")
        self.assertEqual(row["attempts"], [])
        self.assertEqual(self.provider.call_count, 1)

    def test_actual_prior_handoff_and_resume(self):
        cases = [("Peak", self.task, "py-series", self.public, self.reserved)]
        with (
            patch.object(refine_study, "tasks", return_value=cases),
            patch.object(repair_study, "Engine", return_value=nullcontext(self.engine)),
            patch.object(refine_study, "labels", return_value=[("Peak", self.task, None)]),
            patch.object(study, "REFINE", self.folder / "result.csv"),
        ):
            result = repair_study.benchmark(lambda _: None, refining=True)
            self.assertEqual(result["used"], 220)
            self.assertEqual(result["calls"], 2)
            self.assertTrue(result["rows"][0]["previous"]["correct"])
            repeated = repair_study.benchmark(lambda _: None, result["batch"], refining=True)
            self.assertEqual(repeated["summary"], result["summary"])
            self.assertEqual(self.provider.call_count, 2)
            live = codex.usage_report()["routing"]["studies"][0]
            self.assertTrue(live["refine"])
            self.assertEqual(live["rows"][0]["label"], "Peak")
            report = study.export_study(result["batch"])
            self.assertNotIn("8193", report)
            self.assertNotIn(self.code, report)
            row = next(csv.DictReader(io.StringIO(report)))
            self.assertEqual(row["phase9_saved_vs_phase8"], "110")
            self.assertEqual(row["phase9_total"], "0")
            self.assertEqual(
                next(csv.DictReader(io.StringIO(hybrid.routes_csv())))["phase8_provider_tokens"], "110"
            )
            study.REFINE.write_text(report, encoding="utf8")
            saved = study.published(refine=True)
            for key in ("summary", "previous", "calls", "used", "changes"):
                self.assertEqual(saved[key], live[key])
            self.assertEqual(saved["rows"][0]["attempts"], live["rows"][0]["attempts"])
            self.assertEqual(
                saved["rows"][0]["previous"]["attempts"], live["rows"][0]["previous"]["attempts"]
            )
            row["phase9_saved_vs_phase8"] = "9999"
            with study.REFINE.open("w", encoding="utf8", newline="") as f:
                writer = csv.DictWriter(f, fieldnames=list(row))
                writer.writeheader()
                writer.writerow(row)
            self.assertIsNone(study.published(refine=True))
            with closing(codex._database()) as db, db:
                db.execute("UPDATE codex_routes SET baseline_tokens=5")
            with self.assertRaises(Invalid):
                study.export_study(result["batch"])
            cases[0] = ("Changed", *cases[0][1:])
            with self.assertRaises(Invalid):
                repair_study.benchmark(lambda _: None, result["batch"], refining=True)

    def test_reserved_cases_cannot_change_route(self):
        self.engine.answers["small"] = "8193 if xs else 0"
        with (
            patch.object(
                refine_study,
                "tasks",
                return_value=[("Peak", self.task, "py-series", self.public, self.reserved)],
            ),
            patch.object(repair_study, "Engine", return_value=nullcontext(self.engine)),
        ):
            result = repair_study.benchmark(lambda _: None, refining=True)
        self.assertEqual(result["summary"]["correct"], 0)
        self.assertEqual(result["previous"]["correct"], 0)
        self.assertEqual(len(self.engine.calls), 1)
        self.assertEqual(result["calls"], 1)

    def test_local_fix_scored_separately_from_accepted_prior_answer(self):
        draft = "'red' in hue.lower() or 'green' in hue.lower()"
        public = {"language": "python", "cases": [[{"hue": "red"}, True], [{"hue": "blue"}, False]]}
        hidden = {"language": "python", "cases": [[{"hue": "credit"}, False], [{"hue": "green"}, True]]}
        self.engine.answers["small"] = draft
        with (
            patch.object(
                refine_study,
                "tasks",
                return_value=[
                    (
                        "Colors",
                        "Accept a lowercase hue if it is red or green.",
                        "py-logs",
                        public,
                        hidden,
                    )
                ],
            ),
            patch.object(repair_study, "Engine", return_value=nullcontext(self.engine)),
        ):
            result = repair_study.benchmark(lambda _: None, refining=True)
        self.assertEqual(result["summary"]["correct"], 1)
        self.assertEqual(result["previous"]["correct"], 0)
        self.assertEqual(self.provider.call_count, 1)
        self.assertEqual(result["rows"][0]["provider_tokens"], 0)

    def test_rejected_substring_can_escalate_independently(self):
        self.engine.answers["small"] = "'green' in hue"
        self.engine.answers["large"] = "'green' in hue"
        self.code = "hue in ('green','orange')"
        public = {"language": "python", "cases": [[{"hue": "green"}, True], [{"hue": "blue"}, False]]}
        hidden = {
            "language": "python",
            "cases": [[{"hue": "greener"}, False], [{"hue": "orange"}, True]],
        }
        task = "A hue is allowed if it is green or orange."
        with (
            patch.object(
                refine_study, "tasks", return_value=[("Colors", task, "py-logs", public, hidden)]
            ),
            patch.object(refine_study, "labels", return_value=[("Colors", task, None)]),
            patch.object(repair_study, "Engine", return_value=nullcontext(self.engine)),
        ):
            result = repair_study.benchmark(lambda _: None, refining=True)
            record = next(csv.DictReader(io.StringIO(study.export_study(result["batch"]))))
        self.assertEqual(result["summary"]["correct"], 1)
        self.assertEqual(result["previous"]["correct"], 0)
        self.assertEqual(result["used"], 220)
        self.assertEqual(self.provider.call_count, 2)
        self.assertEqual(record["phase9_saved_vs_phase8"], "-110")
