"""Offline routing regression tests. All Codex calls and Qwen engines here are simulated."""

import csv
import io
import json
import os
import subprocess
import tempfile
import threading
from contextlib import closing, nullcontext
from pathlib import Path
from unittest import TestCase
from unittest.mock import Mock, patch

from ecoagent import adaptive, codex, hybrid, verified
from ecoagent.codex import run_codex, usage_report
from ecoagent.hybrid import decide, matches, routes_csv, sequence_output, summarize
from ecoagent.settings import Invalid
from ecoagent.study import export_study, published
from tests.test_codex import completed, fake_exec
from tests.test_core import StubEngine


class Decisions(TestCase):
    def test_adaptive_thresholds_and_mandatory_routes(self):
        poor = {"wins": 2, "n": 6, "estimate": 3 / 8}
        strong = {"wins": 6, "n": 6, "estimate": 7 / 8}
        few = {"wins": 4, "n": 4, "estimate": 5 / 6}

        def pick(default="small", family="fact", restricted=False, **stats):
            profile = {"cells": {family: stats}}
            return adaptive.choose(default, "rule", family, profile, restricted)[0]

        self.assertEqual(pick(small=few, large=few), "small")
        self.assertEqual(pick(small=poor, large=strong), "large")
        self.assertEqual(pick(small=poor, large=poor), "codex")
        self.assertEqual(pick(small=poor, large=poor, restricted=True), "large")
        self.assertEqual(pick("large", "literal", small=strong), "small")
        self.assertEqual(pick("large", "source", small=strong), "large")
        self.assertEqual(pick("codex", "tools", small=strong), "codex")

    def test_separate_suites_with_no_overlap(self):
        unique = set()
        for suite, size in [("routing", 9), ("calibration", 30), ("holdout", 40), ("verified", 72)]:
            tasks = adaptive.cases(suite)
            self.assertEqual(len(tasks), size)
            for _, prompt, reference in tasks:
                self.assertTrue(reference.strip())
                key = " ".join(prompt.casefold().split())
                self.assertNotIn(key, unique)
                unique.add(key)
                trace = sequence_output(prompt)
                if trace is not None:
                    self.assertEqual(trace, reference)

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

    def test_copy_resolution_reads_destination_and_abstains_on_ambiguity(self):
        q = "Which output key in normalize stores the original CPU joules?"
        source = """def normalize(raw):
    measurements.update(after=raw['gpuJ'], before=raw['cpuJ'])
    return measurements
"""
        self.assertEqual(verified.lookup(q, source)[0], "before")
        renamed = source.replace("before=", "rawMeasurement=")
        self.assertEqual(verified.lookup(q, renamed)[0], "rawMeasurement")
        for text in [
            source.replace("gpuJ", "cpuJ"),
            source * 2,
            source.replace("cpuJ", "diskJ"),
            "def nope(",
        ]:
            self.assertIsNone(verified.lookup(q, text))

    def test_branch_resolution_requires_every_relevant_flag(self):
        code = """def levels(noisy, bright):
    return {'label': 'skip' if noisy else 'day' if bright else 'night'}
"""
        ask = "Which label does levels return when "
        for flags, result in [
            ("noisy is true", "skip"),
            ("noisy=false and bright=true", "day"),
            ("bright is false and noisy == false", "night"),
        ]:
            self.assertEqual(verified.lookup(ask + flags, code)[0], result)
        for flags in [
            "noisy is false",
            "bright is true",
            "noisy is true and noisy is false",
            "noisy is not true",
        ]:
            self.assertIsNone(verified.lookup(ask + flags, code))

    def test_supported_expressions_are_bounded(self):
        self.assertEqual(verified.trace("x = 'hello'\nprint(x[::-1].upper())"), "OLLEH")
        self.assertEqual(verified.trace("print((-19 // 3) % 4)"), "1")
        self.assertEqual(verified.trace("print('banana'.find('na'))"), "2")
        for code in [
            "print(1//0)",
            "print(10**1000000)",
            "print('x'*20000)",
            "print(open('sample'))",
            "print(12345678901234567890123)",
            "print([][0])",
            "print('a'[::-0])",
            "print((1).__class__)",
            "print([x for x in range(10)])",
            "import time\nprint(2)",
            "print('A'.format())",
            "len = 1\nprint(len('a'))",
            "print(5)\nprint(6)",
            "print('z')\n" + "#" * 2000,
            "print('ab'.upper(**{}))",
        ]:
            self.assertIsNone(verified.trace(code), code)

    def test_parameter_lookup_distinguishes_defaults_from_positions(self):
        source = "def dispatch(src, dst=8, *, log=False): pass"
        self.assertEqual(verified.lookup("What is the second parameter of dispatch?", source)[0], "dst")
        self.assertEqual(verified.lookup("What is the default for log in dispatch?", source)[0], "False")
        self.assertEqual(verified.lookup("How many parameters does dispatch have?", source)[0], "3")
        self.assertIsNone(verified.lookup("What is the default for src in dispatch?", source))
        self.assertIsNone(
            verified.lookup("Which value does dispatch pass as the second argument?", source)
        )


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

    def test_both_original_source_misses_are_corrected_offline(self):
        pkg = self.root / "ecoagent"
        pkg.mkdir()
        for name in hybrid.SOURCES:
            (pkg / name).write_bytes((hybrid.ROOT / "ecoagent" / name).read_bytes())
        for index in (28, 30):
            _, prompt, expected = adaptive.cases("holdout")[index]
            for mode in ("route", "adaptive", "local-only", "verified"):
                result = self.call(prompt, mode=mode)
                self.assertEqual(result["answer"], expected)
                row = result["routing"]
                self.assertEqual(row["final"], "static")
                self.assertIn("line", row["reason"])
                self.assertEqual(row["local_input"] + row["local_output"] + row["provider_tokens"], 0)
        self.assertFalse(self.engine.calls)
        self.provider.assert_not_called()
        self.assertEqual(usage_report()["routing"]["summary"]["mix"]["static"], 8)

    def test_source_lookup_tracks_edits_and_ambiguous_file_names(self):
        question = "In sample.py, what is the default value of n in clamp? Reply with only the integer."
        code = "def clamp(n=10):\n    return n\n"
        (self.root / "sample.py").write_text(code, encoding="utf8")
        self.assertEqual(self.call(question, "verified")["answer"], "10")
        (self.root / "sample.py").write_text(code.replace("10", "25"), encoding="utf8")
        self.assertEqual(self.call(question, "verified")["answer"], "25")
        self.provider.assert_not_called()
        (self.root / "other").mkdir()
        (self.root / "other/sample.py").write_text(code, encoding="utf8")
        self.assertEqual(self.call(question, "verified")["routing"]["final"], "codex")
        self.provider.assert_called_once()

    def test_agreement_requires_two_accepted_local_answers(self):
        prompt = "Which value? Reply with only the integer."
        self.engine = StubEngine("25", "25")
        result = self.call(prompt, "compare-verified", expected="25")
        self.assertTrue(result["routing"]["correct"])
        self.assertEqual(result["routing"]["provider_tokens"], 0)
        self.assertEqual(len(self.engine.calls), 2)
        self.assertEqual(self.provider.call_count, 1)
        self.engine = StubEngine("15", "25")
        result = self.call(prompt, "compare-verified", expected="25")
        self.assertEqual(self.provider.call_count, 3)
        self.assertEqual(result["routing"]["final"], "codex")
        self.assertIn("disagree", result["routing"]["attempts"][-1]["issue"])
        scores = usage_report()["routing"]["history"]["cells"]["fact"]
        self.assertEqual(scores["small"]["wins"], 1)
        self.assertEqual(scores["large"]["wins"], 2)
        self.assertEqual(scores["large"]["n"], 2)

    def test_verified_mode_keeps_privacy_and_write_rules(self):
        with self.assertRaises(Invalid):
            self.call("Debug a@example.org", "verified")
        with self.assertRaises(Invalid):
            self.call(mode="compare-verified", write=True)
        with self.assertRaises(Invalid):
            self.call(mode="verified", expected="unwanted")
        self.provider.assert_not_called()
        prompt = "Which HTTP status code means Not Found? Reply with only the integer."
        self.assertEqual(self.call(prompt, "verified")["answer"], "404")
        self.provider.assert_not_called()
        self.call(prompt, "verified", write=True)
        self.assertIn("workspace-write", self.provider.call_args.args[0])

    def test_verified_study_preserves_phase_five_and_never_trains_on_results(self):
        self.engine = StubEngine(large="17")
        tasks = [
            [
                "Expression",
                "What does this Python code print? Reply with only the integer.\nprint(73 // 4)",
                "18",
            ],
            ["External", "Debug the scheduler", "unseen-reference"],
        ]
        original = adaptive.cases

        def cases(suite):
            return tasks if suite == "verified" else original(suite)

        with (
            patch("ecoagent.hybrid._checkout", side_effect=lambda: nullcontext(self.root)),
            patch("ecoagent.hybrid.Engine", side_effect=lambda _: nullcontext(self.engine)),
            patch("ecoagent.adaptive.cases", side_effect=cases),
        ):
            study = hybrid.benchmark(lambda _: None, verify_run=True)
            self.assertEqual(study["summary"]["mix"]["static"], 1)
            self.assertEqual(study["previous"]["mix"]["large"], 1)
            self.assertEqual(study["previous"]["correct"], 0)
            self.assertEqual(study["summary"]["correct"], 1)
            self.assertEqual(study["calls"], 3)
            self.assertEqual(study["used"], 330)
            self.assertEqual(study["changes"], 1)
            self.assertNotIn("unseen-reference", str(self.provider.call_args_list))
            report = usage_report()["routing"]
            self.assertEqual(report["history"]["cells"], {})
            self.assertEqual(report["studies"][0]["previous"], study["previous"])
            saved = hybrid.benchmark(lambda _: None, verify_run=True, resume=study["batch"])
            self.assertEqual(saved["summary"], study["summary"])
            self.assertEqual(self.provider.call_count, 3)
            with self.assertRaises(Invalid):
                hybrid.benchmark(lambda _: None, held_out=True, resume=study["batch"])
            rows = list(csv.DictReader(io.StringIO(routes_csv())))
            self.assertEqual(rows[1]["phase5_final"], "large")
            self.assertEqual(rows[1]["fixed_final"], "")
            self.assertEqual(rows[1]["final"], "static")
            self.assertNotIn("unseen-reference", routes_csv())
            export = export_study(study["batch"])
            for value in (
                "unseen-reference",
                "Which day?",
                study["batch"],
                "private answer",
                str(self.root),
            ):
                self.assertNotIn(value, export)
            with patch("ecoagent.study.PUBLISHED", self.root.parent / "results.csv") as file:
                file.write_text(export, encoding="utf8")
                archive = published()
                for field in ("summary", "previous", "calls", "used", "changes"):
                    self.assertEqual(archive[field], study[field])
                file.write_text("incomplete", encoding="utf8")
                self.assertIsNone(published())
            with self.assertRaises(Invalid):
                export_study("unknown")
            tasks[0][1] = original("holdout")[0][1]
            with self.assertRaises(Invalid):
                hybrid.benchmark(lambda _: None, verify_run=True)

    def test_published_study_is_separate_from_live_history(self):
        self.assertFalse(usage_report()["routing"]["studies"])
        with patch("ecoagent.study.PUBLISHED", self.root / "missing.csv"):
            self.assertIsNone(published())
        self.assertEqual(usage_report()["totals"]["runs"], 0)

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

    def test_learns_only_after_scoring_and_keeps_fixed_policy(self):
        self.call(mode="compare-adaptive")
        self.assertEqual(usage_report()["routing"]["history"]["cells"], {})
        for i in range(5):
            row = self.call(f"Which value is number {i}?", mode="compare-adaptive", expected="wrong")
            self.assertEqual(row["routing"]["initial"], "small")
        chosen = self.call(mode="adaptive")["routing"]
        self.assertEqual(chosen["initial"], "large")
        self.assertEqual(chosen["default_model"], "small")
        self.assertIn("0/5", chosen["reason"])
        self.assertEqual(self.call(mode="route")["routing"]["initial"], "small")
        self.assertEqual(self.call("Which SQL keyword?", mode="adaptive")["routing"]["initial"], "small")
        self.assertEqual(self.provider.call_count, 6)
        self.assertEqual(usage_report()["routing"]["history"]["custom"], 5)
        self.assertNotIn("wrong", routes_csv())

    def test_recent_history_replaces_old_outcomes(self):
        with patch("ecoagent.adaptive.WINDOW", 5):
            for i in range(10):
                expected = "incorrect" if i < 5 else "local-reference-27"
                self.call(f"Which element is {i}?", mode="compare-route", expected=expected)
            history = usage_report()["routing"]["history"]
            self.assertEqual(history["cells"]["fact"]["small"]["n"], 5)
            self.assertEqual(history["cells"]["fact"]["small"]["wins"], 5)
            self.assertEqual(self.call(mode="adaptive")["routing"]["initial"], "small")

    def test_calibration_refresh_is_local_and_atomic(self):
        with (
            patch("ecoagent.hybrid._checkout", side_effect=lambda: nullcontext(self.root)),
            patch("ecoagent.hybrid.Engine", side_effect=lambda _: nullcontext(self.engine)),
            patch("ecoagent.adaptive.cases", return_value=[["sample", "Who?", "longer answer"]]),
        ):
            for _ in range(2):
                result = hybrid.calibrate(lambda _: None)
                self.assertEqual(result["history"]["cells"]["fact"]["large"]["n"], 1)
                self.assertEqual(result["history"]["cells"]["fact"]["large"]["wins"], 1)
            self.engine.generate = Mock(side_effect=RuntimeError("model down"))
            with self.assertRaises(Invalid):
                hybrid.calibrate(lambda _: None)
        self.assertEqual(usage_report()["routing"]["history"], result["history"])
        self.provider.assert_not_called()

    def test_legacy_repeated_study_scored_once_and_unscored_attempts_ignored(self):
        for _ in range(2):
            self.call(mode="compare-route", expected="local-reference-27")
        with closing(codex._database()) as db, db:
            db.execute("DELETE FROM codex_adaptive")
            db.execute("UPDATE codex_routes SET batch=id,task=1")
        self.call(mode="local-only")
        h = usage_report()["routing"]["history"]
        self.assertEqual(h["prior"], 1)
        self.assertEqual(h["cells"]["fact"]["small"]["wins"], 1)

    def test_privacy_capabilities_and_incomplete_comparison(self):
        with self.assertRaises(Invalid):
            self.call("Debug a@example.org", mode="adaptive")
        with self.assertRaises(Invalid):
            self.call(mode="compare-adaptive", write=True)
        self.provider.assert_not_called()
        self.assertEqual(self.call(mode="adaptive", write=True)["routing"]["final"], "codex")
        self.assertIn("workspace-write", self.provider.call_args.args[0])
        self.provider.side_effect = lambda *args: "failed"
        self.assertTrue(self.call(mode="compare-adaptive", expected="x")["error"])
        self.assertEqual(usage_report()["routing"]["summary"]["comparisons"], 0)

    def test_holdout_freeze_resume_and_shared_charges(self):
        tasks = [
            ["First", "Which day?", "local-reference-27"],
            ["Next", "Debug something", "private answer"],
        ]
        actual = adaptive.cases

        def cases(suite):
            return tasks if suite == "holdout" else actual(suite)

        with (
            patch("ecoagent.hybrid._checkout", side_effect=lambda: nullcontext(self.root)),
            patch("ecoagent.hybrid.Engine", side_effect=lambda _: nullcontext(self.engine)),
            patch("ecoagent.adaptive.cases", side_effect=cases),
        ):

            def interrupt(message):
                if message.startswith("2/2"):
                    raise Invalid("Paused")

            with self.assertRaisesRegex(Invalid, "Paused"):
                hybrid.benchmark(interrupt, held_out=True)
            first = usage_report()["routing"]["studies"][0]
            self.assertEqual(first["summary"]["scored"], 1)
            self.assertEqual(first["size"], 2)
            self.assertEqual(first["history"]["cells"], {})
            self.assertEqual(self.provider.call_count, 1)
            self.assertEqual(len(self.engine.calls), 1)
            self.call(mode="compare-route", expected="another")
            for _ in range(2):
                result = hybrid.benchmark(lambda _: None, held_out=True, resume=first["id"])
                self.assertEqual(result["history"], first["history"])
                self.assertEqual(result["used"], 330)
                self.assertEqual(result["calls"], 3)
                self.assertEqual(result["fixed"]["correct"], 2)
                self.assertEqual(result["summary"]["correct"], 2)
                self.assertEqual(self.provider.call_count, 4)
            self.assertEqual(usage_report()["routing"]["history"]["custom"], 1)
            self.assertEqual(usage_report()["routing"]["studies"][0]["rows"][1]["label"], "Next")
            tasks[0][1] = "Revised"
            with self.assertRaises(Invalid):
                hybrid.benchmark(lambda _: None, held_out=True, resume=first["id"])
            tasks[0][1] = actual("routing")[0][1]
            with self.assertRaises(Invalid):
                hybrid.benchmark(lambda _: None, held_out=True)

    def test_model_divergence_and_reference_isolation(self):
        profile = {"cells": {"fact": {"small": {"n": 6, "wins": 1, "estimate": 0.25}}}}
        result = hybrid.route(
            "Question?",
            "compare-adaptive",
            {
                "directory": self.root,
                "cancel": threading.Event(),
                "write": False,
                "source": "terminal",
                "timeout": 10,
            },
            self.engine,
            "not-revealed",
            lambda _: None,
            batch="example",
            task=1,
            profile=profile,
        )
        row = result["routing"]
        self.assertEqual(row["initial"], "large")
        self.assertEqual(row["fixed"]["initial"], "small")
        self.assertEqual(len(self.engine.calls), 2)
        self.assertEqual(self.provider.call_count, 1)
        self.assertNotIn(
            "not-revealed", str(self.engine.calls) + str(self.provider.call_args) + routes_csv()
        )
        self.assertEqual(usage_report()["routing"]["history"]["cells"], {})
