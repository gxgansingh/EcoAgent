"""Offline coverage of Codex compression, exact and guarded semantic reuse."""

import csv
import io
import json
import os
import subprocess
import tempfile
import time
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch

from ecoagent.codex import run_codex, usage_csv, usage_report
from ecoagent.optimization import TTL, clear_cache, compress_prompt, prepare
from ecoagent.settings import Invalid
from tests.test_codex import completed, fake_exec


class Reduction(TestCase):
    def test_literal_code_layout_and_instructions(self):
        for task in [
            "Explain this verbatim.  Keep spaces.",
            "Please explain the following.\n    if ready:\n        return 12",
            "Explain 'why  this' and keep its exact text.",
            "Explain this.\n~~~py\ntext = '  an example'\n~~~",
            "Explain why.\n- output 1\n- output 1",
            'Explain the string "One  two". Thank you.',
            "Update the tests. Update the tests.",
        ]:
            self.assertEqual(compress_prompt(task), task)

    def test_guarded_prose(self):
        prompt = (
            "Could you please explain compute_limit? Never exceed 10 units. "
            "Never exceed 10 units. Do not change units. Thank you."
        )
        self.assertEqual(
            compress_prompt(prompt), "explain compute_limit? Never exceed 10 units. Do not change units."
        )

    def test_exact_paste_and_supplied_only(self):
        block = "def get_value():\n    return 1\n" + "# Example\n" * 10
        ctx = {"matches": [{"path": "score.py", "start": 1, "end": 12, "text": block}]}
        evidence = "score.py:1-12\n" + block
        compact, info = prepare("Review this code.\n" + block, ctx, evidence)
        self.assertEqual(compact.count("def get_value"), 1)
        self.assertEqual(info["deduplicated_excerpts"], 1)
        self.assertIn("score.py:1-12", compact)
        prompt = "Based only on this code, explain this.\n" + block
        compact, info = prepare(prompt, ctx, evidence)
        self.assertTrue(info["supplied_only"])
        self.assertEqual(compact, prompt)


class Optimized(TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base = Path(tmp.name)
        self.root = base / "project"
        self.root.mkdir()
        subprocess.run(["git", "init", "-q", str(self.root)], check=True)
        self.db = base / "usage.sqlite"
        self.enterContext(
            patch(
                "os.environ",
                os.environ | {"ECO_CODEX_DB": str(self.db), "ECO_CODE_INDEX": str(base / "index")},
            )
        )
        self.enterContext(patch("ecoagent.codex.executable", return_value="codex.exe"))
        self.execute = self.enterContext(patch("ecoagent.codex._execute", side_effect=fake_exec))
        self.task = "Explain compute_limit in battery.py in 50 words."
        self.other = "Describe compute_limit in battery.py in 50 words."
        self.file = self.root / "battery.py"
        self.file.write_text("def compute_limit(power):\n    return power * 12", encoding="utf8")

    def call(self, task=None, mode="optimize", encoder=lambda text: [1.0, 0.0], **kwargs):
        return run_codex(task or self.task, directory=self.root, mode=mode, encoder=encoder, **kwargs)

    def test_exact_semantic_and_telemetry(self):
        first = self.call()
        self.assertEqual(first["run"]["cache_status"], "stored")
        exact = self.call(encoder=False)
        semantic = self.call(self.other)
        self.assertEqual(exact["cache"]["kind"], "exact")
        self.assertEqual(semantic["cache"]["kind"], "semantic")
        self.assertEqual(semantic["cache"]["provider_tokens"], 0)
        self.assertEqual(semantic["answer"], first["answer"])
        self.execute.assert_called_once()
        report = usage_report()
        self.assertEqual(report["totals"]["runs"], 1)
        self.assertEqual(report["totals"]["total_tokens"], 110)
        self.assertEqual(report["optimization"]["cache"]["hits"], 2)
        for content in [self.task, "private answer", "compute_limit", str(self.root)]:
            self.assertNotIn(content, usage_csv() + json.dumps(report))
            self.assertNotIn(content.encode(), self.db.read_bytes())
            if os.name == "nt":
                self.assertNotIn(content.encode(), Path(str(self.db) + ".answers").read_bytes())
        self.assertEqual(clear_cache(), 1)
        self.assertIn("run", self.call())
        self.assertEqual(usage_report()["optimization"]["cache"]["hits"], 2)

    def test_constraints_similarity_snapshot_and_expiration(self):
        self.call()
        self.assertIn("run", self.call(self.other, encoder=lambda text: [0.0, 1.0]))
        for task in [
            self.task.replace("50", "51"),
            self.task + " Do not list constraints.",
            self.task + " In JSON.",
            self.task + " Include examples.",
        ]:
            self.assertIn("run", self.call(task))
        self.file.write_text("def compute_limit(power):\n    return power * 13", encoding="utf8")
        self.assertIn("run", self.call())
        with patch("ecoagent.optimization.time.time", return_value=time.time() + TTL + 1):
            self.assertIn("run", self.call())
        self.assertEqual(usage_report()["optimization"]["cache"]["hits"], 0)

    def test_no_reuse_for_dynamic_sensitive_write_and_fresh_requests(self):
        self.call()
        for options in [
            {"write": True},
            {"mode": "fresh"},
            {"task": self.task + " Check git status."},
            {"task": self.task + " Include the API key."},
            {"task": self.task + " Refer to a@example.net."},
        ]:
            for _ in range(2):
                result = self.call(**options)
                self.assertEqual(result["run"]["cache_status"], "bypass")
        with self.assertRaises(Invalid):
            self.call(mode="compare-optimized", write=True)
        self.assertEqual(self.execute.call_count, 11)

    def test_no_reuse_after_tool_call_partial_or_failure(self):
        def tools(command, prompt, directory, events, cancel, timeout):
            events.read('{"type":"item.started","item":{"type":"command_execution"}}')
            return fake_exec(command, prompt, directory, events, cancel, timeout)

        self.execute.side_effect = tools
        self.assertEqual(self.call()["run"]["cache_status"], "tools")
        self.execute.side_effect = lambda *_: "failed"
        self.assertTrue(self.call()["error"])
        self.execute.side_effect = lambda *_: "completed"
        self.assertIsNone(self.call()["run"]["total_tokens"])
        self.assertEqual(clear_cache(), 0)

    def test_fresh_three_way_comparison_is_separate(self):
        self.call(mode="compare")
        self.call()
        values = iter([200, 150, 160])

        def run(command, prompt, directory, events, cancel, timeout):
            events.read(completed(next(values) - 10, 10))
            return "completed"

        self.execute.side_effect = run
        result = self.call(mode="compare-optimized")
        self.assertEqual(self.execute.call_count, 6)
        self.assertEqual(result["comparison"]["saved"], 40)
        self.assertEqual(result["incremental"]["saved"], -10)
        report = usage_report()
        self.assertEqual(report["comparisons"]["count"], 1)
        self.assertEqual(report["optimization"]["count"], 1)
        self.assertEqual(report["optimization"]["totals"]["overall"]["fraction"], 0.2)
        exported = list(csv.DictReader(io.StringIO(usage_csv())))
        self.assertEqual([r["comparison_size"] for r in exported], ["3", "3", "3", "", "2", "2"])
        self.assertLess(int(exported[0]["sent_chars"]), int(exported[0]["original_chars"]))
        self.assertEqual({r["mode"] for r in exported[:3]}, {"standard", "rag", "optimized"})

    def test_failed_third_run_is_not_a_complete_pair(self):
        def fail(*args):
            return fake_exec(*args) if self.execute.call_count < 3 else "failed"

        self.execute.side_effect = fail
        self.assertTrue(self.call(mode="compare-optimized")["error"])
        report = usage_report()
        self.assertEqual(report["comparisons"]["count"], 0)
        self.assertEqual(report["optimization"]["count"], 0)
        self.assertEqual(report["totals"]["measured"], 2)
