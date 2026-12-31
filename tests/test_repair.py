"""Offline Phase 8 regressions and experiment accounting."""

import csv
import io
import os
import tempfile
import threading
from contextlib import closing, nullcontext
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch

from ecoagent import checks, codex, coding_study, repair, repair_study, study
from ecoagent.settings import Invalid, encode
from tests.test_codex import completed
from tests.test_core import StubEngine


class ValidatorTests(TestCase):
    def test_extended_interpreter(self):
        values = {"x": [0, 1, 0, -4]}
        cases = {
            "sum(1 for n in x if n==0)": 2,
            "[a*2 for a in x if a]": [2, -8],
            "next(iter(x),None)": 0,
            "next((y for y in x if y<0),None)": -4,
            "any(n<0 for n in x)": True,
            "all(n>0 for n in x)": False,
            "len(set(x))": 3,
            "1 << (5-1).bit_length()": 8,
        }
        for code, expected in cases.items():
            self.assertEqual(checks.expression(code, values, extended=True), expected)
        self.assertEqual(values, {"x": [0, 1, 0, -4]})
        self.assertEqual(checks.expression("next(iter(x),None)", {"x": []}, extended=True), None)
        with self.assertRaises(ValueError):
            checks.expression("sum(1 for n in x if n==0)", values)

    def test_extended_evaluation_stays_bounded(self):
        c = {"language": "python", "cases": [[{"v": [1, 2]}, [1, 2]]]}
        for code in (
            "[x for x in v for y in v]",
            "[x for x in range(200000)]",
            "next(open('missing'))",
            "[__import__('os') for n in v]",
            "1<<2000000",
            "[x for x in v if v.append(4)]",
            "sum(sum(y for y in v) for x in v)",
            "v.__class__",
        ):
            self.assertFalse(checks.passes(code, c, extended=True), code)

    def test_original_misses_and_new_suite_are_separate(self):
        cases = coding_study.tasks()
        code = {
            "Oldest pending": "queue[0] if queue else None",
            "Failures in window": "sum(1 for code in codes if code == 0)",
            "Nearest hits": "SELECT id,similarity FROM codex_cache_hits WHERE kind='semantic' AND similarity>=0.95 ORDER BY similarity DESC,id",
        }
        old = {name: (task, public, hidden) for name, task, _, public, hidden in cases}
        self.assertIn("kind", repair.guidance(*old["Nearest hits"][:2]))
        for label, source in code.items():
            for c in old[label][1:]:
                self.assertTrue(checks.passes(source, c, extended=True))
        fresh = repair_study.tasks()
        self.assertEqual(len(fresh), 120)
        self.assertEqual(len({name for name, *_ in fresh}), 120)
        self.assertFalse({task for _, task, *_ in cases} & {task for _, task, *_ in fresh})
        for name, _, _, public, reserved in fresh:
            test = lambda c: {encode(d) for d, _ in c["cases"]}
            self.assertFalse(test(public) & test(reserved), name)
            self.assertGreaterEqual(len(test(reserved)), 5)

    def test_diagnostic_uses_only_task_literals(self):
        c = {
            "language": "sqlite",
            "schema": {"orders": {"status": "TEXT"}},
            "cases": [[{"orders": [["waiting"], ["internal"]]}, [["internal"]]]],
        }
        hint = repair.guidance("List waiting orders", c)
        self.assertIn("orders.status", hint)
        self.assertIn("waiting", hint)
        self.assertNotIn("internal", hint)


class RepairTests(TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(
            patch("os.environ", os.environ | {"ECO_CODEX_DB": str(self.folder / "results.sqlite")})
        )
        self.enterContext(patch("ecoagent.codex.executable", return_value="codex.exe"))
        self.engine = StubEngine("0", "0")
        self.public = {"language": "python", "cases": [[{"x": 5546}, 11092], [{"x": 3}, 6]]}
        self.hidden = {"language": "python", "cases": [[{"x": 0}, 0], [{"x": 11}, 22]]}
        self.task = "Return double x."

        def answer(command, prompt, directory, events, cancel, timeout):
            self.assertIn("read-only", command)
            self.assertNotIn("5546", prompt)
            self.assertNotIn("Rejected draft", prompt)
            events.read(
                encode({"type": "item.completed", "item": {"type": "agent_message", "text": "x*2"}})
            )
            events.read(completed(cached_input_tokens=35))
            return "completed"

        self.provider = self.enterContext(patch("ecoagent.codex._execute", side_effect=answer))

    def call(self, mode="repair", **kw):
        return codex.run_codex(
            self.task, directory=self.folder, engine=self.engine, mode=mode, checks=self.public, **kw
        )

    def test_frozen_modes_do_not_gain_new_acceptance(self):
        self.engine.answers["large"] = "sum(a for a in [x,x])"
        self.assertEqual(self.call()["routing"]["final"], "large")
        self.provider.assert_not_called()
        self.assertEqual(self.call("coding")["routing"]["final"], "codex")

    def test_early_success_skips_repair(self):
        self.engine.answers["small"] = "x+x"
        row = self.call()["routing"]
        self.assertEqual(row["final"], "small")
        self.assertEqual(len(row["attempts"]), 1)
        self.provider.assert_not_called()

    def test_repair_then_independent_control(self):
        with patch.object(
            self.engine, "generate", side_effect=[("0", 1, "eos"), ("x", 2, "eos"), ("x+x", 3, "eos")]
        ) as generate:
            result = self.call("compare-repair")
        row = result["routing"]
        self.assertNotIn("5546", str(generate.call_args_list))
        self.assertNotIn("11092", str(generate.call_args_list))
        self.assertTrue(row["correct"] and row["baseline_correct"])
        self.assertTrue(row["attempts"][-1]["repair"])
        self.assertEqual(row["local_output"], 6)
        self.assertEqual(result["comparison"]["saved"], 110)
        self.assertEqual(self.provider.call_count, 1)

    def test_two_retry_limit(self):
        row = self.call("compare-repair")["routing"]
        self.assertEqual(row["final"], "codex")
        self.assertEqual(len(row["attempts"]), 4)
        self.assertEqual(self.provider.call_count, 2)
        self.assertNotEqual(row["provider_id"], row["baseline_id"])
        self.assertEqual(row["provider_tokens"], 110)

    def test_protected_input(self):
        for kwargs in ({"write": True}, {"expected": "reference"}):
            with self.assertRaises(Invalid):
                self.call(**kwargs)
        cancel = threading.Event()
        cancel.set()
        with self.assertRaises(Invalid):
            self.call(cancel=cancel)
        self.provider.assert_not_called()
        self.assertFalse(self.engine.calls)

    def test_reserved_case_cannot_trigger_repair(self):
        self.engine.answers["small"] = "2*x if x else 1"
        with (
            patch.object(
                repair_study,
                "tasks",
                return_value=[("Double", self.task, "py-commerce", self.public, self.hidden)],
            ),
            patch.object(repair_study, "Engine", return_value=nullcontext(self.engine)),
        ):
            result = repair_study.benchmark(lambda _: None)
        self.assertEqual(result["summary"]["correct"], 0)
        self.assertEqual(result["previous"]["correct"], 0)
        self.assertEqual(len(self.engine.calls), 1)
        self.assertEqual(result["calls"], 1)

    def test_paired_counters_resume_and_archive(self):
        cases = [("Double", self.task, "py-commerce", self.public, self.hidden)]
        with (
            patch.object(repair_study, "tasks", return_value=cases),
            patch.object(repair_study, "Engine", return_value=nullcontext(self.engine)),
            patch.object(repair_study, "labels", return_value=[("Double", self.task, None)]),
            patch.object(study, "REPAIR", self.folder / "result.csv"),
        ):
            result = repair_study.benchmark(lambda _: None)
            self.assertEqual(result["used"], 220)
            self.assertEqual(result["calls"], 2)
            repeat = repair_study.benchmark(lambda _: None, result["batch"])
            self.assertEqual(result["summary"], repeat["summary"])
            self.assertEqual(self.provider.call_count, 2)
            live = codex.usage_report()["routing"]["studies"][0]
            self.assertTrue(live["repair"])
            text = study.export_study(result["batch"])
            self.assertNotIn("5546", text)
            self.assertNotIn("x*2", text)
            row = next(csv.DictReader(io.StringIO(text)))
            self.assertEqual(row["phase7_total"], row["phase8_total"])
            self.assertEqual(row["phase8_saved_vs_phase7"], "0")
            study.REPAIR.write_text(text, encoding="utf8")
            loaded = study.published(repair=True)
            for key in ("previous", "summary", "used", "calls"):
                self.assertEqual(loaded[key], live[key])
            self.assertEqual(loaded["rows"][0]["attempts"], live["rows"][0]["attempts"])
            with closing(codex._database()) as db, db:
                db.execute("UPDATE codex_routes SET provider_id=baseline_id")
            with self.assertRaises(Invalid):
                study.export_study(result["batch"])
            cases[0] = ("Edited", self.task, "py-commerce", self.public, self.hidden)
            with self.assertRaises(Invalid):
                repair_study.benchmark(lambda _: None, result["batch"])
