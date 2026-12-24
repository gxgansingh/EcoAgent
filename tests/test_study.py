from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from typing import ClassVar
from unittest import IsolatedAsyncioTestCase, TestCase
from unittest.mock import MagicMock, patch

import httpx

from ecoagent.agent import infer
from ecoagent.analysis import (
    allocate,
    calibrate_complexity,
    gate,
    oracle,
    paired,
    replay,
    summarize,
    train,
)
from ecoagent.api import PDFS, create_app, dashboard_reports
from ecoagent.arithmetic import calculate, final_number, literal_result
from ecoagent.audit import Registry, audit, check_arithmetic, check_routing
from ecoagent.benchmark import benchmark, configure, evaluate, folder, model_mix, repeat
from ecoagent.data import ready, records, score, shuffle, suite
from ecoagent.inference import Engine
from ecoagent.lab import History
from ecoagent.retrieval import Index, linked_passages
from ecoagent.settings import FIXED, Invalid, Stopped, budget
from tests.test_core import Runtime


class CompactArithmetic(TestCase):
    def test_calculator(self):
        self.assertEqual(calculate("-(10-3*2)/8"), "-0.5")
        self.assertEqual(calculate("0.1+0.2"), "0.3")
        self.assertEqual(calculate("7/3*3"), "7")
        self.assertEqual(calculate("6/(2+1)-2"), "0")
        for text in [
            "",
            "4/0",
            "(3+4",
            "1.5.5",
            "2**256",
            "1/3",
            "f(42)",
            "5+4=9",
            "1e2",
            "1\n2",
            "1 + 2",
            "1" * 200,
            "(" * 13 + "1" + ")" * 13,
        ]:
            with self.subTest(text=text):
                self.assertIsNone(calculate(text))

    def test_explicit_answer(self):
        for text in ("5*10\n50", "Answer: 50.0", r"\boxed{50}", "50"):
            self.assertEqual(final_number(text), "50")
        self.assertEqual(final_number("2*500\n1,000.00"), "1000")
        for text in ("I tried 50 yesterday", "12+38=50", "50 apples", "50\nnot sure", "5,00"):
            self.assertIsNone(final_number(text))

    def run_policy(self, policy, generation, reason="eos", category="reasoning"):
        rt = Runtime()
        rt.engine.answers.update(large=generation, small=generation)
        rt.engine.reason = reason
        opts = configure({"suite": "public"})
        row = evaluate(
            rt,
            {
                "id": "word",
                "category": category,
                "dataset": "gsm8k",
                "query": "How much is 21 times two?",
                "answers": ["42"],
            },
            policy,
            opts["budget"],
            rt.index,
            opts,
            None,
        )
        return row

    def test_identical_arithmetic_caps_and_raw_evidence(self):
        for policy in FIXED:
            compact = policy in ("compress", "largeCompress")
            raw = "21*2" if compact else "21*2=42\n42.0"
            row = self.run_policy(policy, raw)
            self.assertTrue(row["correct"])
            self.assertEqual(row["outputCap"], 96)
            self.assertEqual(row["attempts"][0]["expression" if compact else "working"], raw)
            self.assertEqual(row["answer"], "42")
            check_arithmetic(row)
            with self.assertRaises(Invalid):
                check_arithmetic(row | {"answer": "43"})
            self.assertEqual(self.run_policy(policy, "42", category="qa")["outputCap"], 24)

    def test_no_credit_for_invalid_or_limited_expression(self):
        for text, reason in [("42", "output"), ("42/0", "eos"), ("42+3*", "eos")]:
            row = self.run_policy("largeCompress", text, reason)
            self.assertFalse(row["correct"])
            check_arithmetic(row)

    def test_allocation_needs_evidence_and_protects_accuracy(self):
        opts = configure({"suite": "public"})
        group = []
        for policy in FIXED:
            row = self.run_policy(policy, "42" if policy.startswith("large") else "9")
            cost = {"large": 100, "largeCompress": 45}.get(policy, 5)
            group.append(row | {"policy": policy, "learningKind": "reasoning", "joules": cost})
        fitted = {"mathGains": {"small": 1, "large": 1}}
        chosen = allocate([group], fitted, opts)
        self.assertEqual(chosen["allocation"]["arithmetic"], "largeCompress")
        self.assertEqual(allocate([group], {}, opts)["allocation"]["arithmetic"], "large")
        group[-1]["correct"] = False
        self.assertEqual(allocate([group], fitted, opts)["allocation"]["arithmetic"], "large")


class ComplexityRouting(TestCase):
    profile: ClassVar[dict] = {
        "complexity": {"threshold": 0.95},
        "allocationQuality": 75,
        "allocation": {"evidence": "largeRag", "arithmetic": "largeCompress", "choice": "large"},
        "mathGains": {"small": 1, "large": 1},
    }
    fact: ClassVar[dict] = {"query": "What color is the tower?", "context": "The tower is blue."}

    def request(self, request, small="blue", confidence=0.97, large="blue", **kwargs):
        rt = Runtime()
        rt.index = Index([])
        rt.engine.answers.update(small=small, large=large)
        generate = rt.engine.generate

        def respond(*args):
            output = generate(*args)
            return (*output, confidence) if args[-1] == "extract" and confidence is not None else output

        rt.engine.generate = respond
        return infer(rt, request, profile=self.profile, **kwargs)

    def test_complexity_overrides_task_defaults(self):
        self.assertEqual(self.request({"query": "What is a volt?"})["route"], "small")
        self.assertEqual(self.request(self.fact)["route"], "rag")
        self.assertEqual(self.request(self.fact | {"preset": "Quality"})["route"], "largeRag")
        for query, route in [
            ("Compare the towers.", "largeRag"),
            ("Which tower was built first?", "largeRag"),
            ("What color? A) Blue B) Red", "large"),
        ]:
            request = self.fact | {"query": query, "budget": {"maxOutput": 96}}
            self.assertEqual(self.request(request)["route"], route)
        row = self.request({"query": "If I buy 2 boxes of 4, how many are left after using 3?"})
        self.assertEqual(row["route"], "largeCompress")

    def test_escalation_and_accounting(self):
        for answer, confidence in [("blue", 0.94), ("blue", None), ("tower", 1.0), ("pink", 1.0)]:
            row = self.request(self.fact, answer, confidence)
            self.assertEqual([a["model"] for a in row["attempts"]], ["small", "large"])
            self.assertTrue(row["escalation"])
            self.assertEqual(row["tokens"], sum(a["input"] + a["output"] for a in row["attempts"]))
            self.assertEqual(row["answer"], "blue")
        self.assertEqual(self.request(self.fact, confidence=0.95)["model"], "small")
        self.assertEqual(len(self.request(self.fact, "pink", check=False)["attempts"]), 1)
        self.assertEqual(len(self.request(self.fact | {"policy": "rag"}, "pink")["attempts"]), 1)

    def test_reserve_before_first_call(self):
        row = self.request(self.fact)
        a, b = (next(c for c in row["candidates"] if c["route"] == k) for k in ("rag", "largeRag"))
        for key, limit in [
            ("tokens", a["input"] + b["input"] + 15),
            ("maxOutput", 15),
            ("joules", b["estimate"]["joules"]),
            ("latency", b["estimate"]["ms"]),
            ("carbon", b["estimate"]["carbon"]),
        ]:
            with self.subTest(limit=key):
                row = self.request(self.fact | {"budget": {key: limit}})
                self.assertEqual(row["route"], "largeRag")

    def test_probe_stops_early_to_preserve_retry_output(self):
        rt = Runtime()
        profile = self.profile | {"complexity": {"threshold": 0.95, "probeCap": 8}}
        caps = []

        def answer(key, tokens, cap, stop, fmt):
            caps.append(cap)
            if key == "small":
                return "blue", cap, "output", 0.999
            return "blue", 2, "eos"

        rt.engine.generate = answer
        row = infer(rt, self.fact | {"budget": {"maxOutput": 24}}, profile=profile)
        self.assertEqual(caps, [8, 16])
        self.assertEqual((row["output"], row["model"], row["status"]), (10, "large", "completed"))
        self.assertIn("reserved output", row["escalation"])
        check_routing(row, {"version": "local", "profile": profile})

    def test_plain_facts_require_an_answer_of_the_right_type(self):
        rt = Runtime()
        rt.index = Index([])
        profile = self.profile | {"complexity": {"threshold": 0.95, "probeCap": 8}}
        rt.engine.generate = lambda key, *args: (
            ("yes", 1, "eos", 1.0) if key == "small" else ("Tokyo", 1, "eos")
        )
        row = infer(rt, {"query": "What is the capital of Japan?"}, profile=profile)
        self.assertEqual((row["answer"], row["escalation"]), ("Tokyo", "Expected a specific fact"))
        self.assertEqual([a["model"] for a in row["attempts"]], ["small", "large"])

    def test_single_operation_verification(self):
        for q in ["Calculate 12 times 5.", "60 × 1", "What is 120 divided by 2?"]:
            self.assertEqual(literal_result(q), "60")
            row = self.request({"query": q}, "12*5")
            self.assertEqual((row["route"], row["answer"]), ("compress", "60"))
            row = self.request({"query": q}, "12+5", large="12*5")
            self.assertEqual((row["route"], row["answer"]), ("largeCompress", "60"))
        for q in ["2+3-4", "1/0", "What is 5 plus 3 percent?", "5*3 items"]:
            self.assertIsNone(literal_result(q))

    def test_validation_replay_uses_same_confidence_and_retry_cost(self):
        options = configure({"suite": "public"})
        defaults = {k: v for k, v in self.profile.items() if k != "complexity"}
        rows = []
        for route in FIXED:
            row = self.request(self.fact | {"policy": route}, "blue", 0.94)
            rows.append(
                row
                | {
                    "learningKind": "document",
                    "correct": route == "largeRag",
                    "joules": 10 if route == "large" else 1,
                }
            )
        self.assertEqual(replay([rows], defaults, options["budget"])["joules"], 1)
        profile = calibrate_complexity([rows], defaults, options)
        self.assertEqual(profile["complexity"]["threshold"], 0.95)
        stats = replay([rows], profile, options["budget"])
        self.assertEqual((stats["accuracy"], stats["joules"]), (1, 2))
        self.assertEqual(replay([rows], profile, options["budget"], verify=False)["accuracy"], 0)

    def test_linked_passages_and_isolation(self):
        docs = [
            {"id": "1", "title": "Tower", "text": "The Tower is in Southport."},
            {"id": "2", "title": "Southport (city)", "text": "Old city. " * 100},
            {"id": "3", "title": "Unrelated", "text": "Other facts."},
        ]
        hits = linked_passages("Who built the Tower?", docs, docs[:1])
        self.assertEqual([d["id"] for d in hits], ["1", "2"])
        self.assertEqual(len(hits[1]["text"]), 800)
        self.assertEqual(len(docs[1]["text"]), 1000)
        self.assertEqual(linked_passages("Tower", docs, []), [])

    def test_model_mix_separates_first_and_last(self):
        rows = [self.request(self.fact, answer) | {"correct": True} for answer in ("pink", "blue")]
        mix = model_mix(rows + [{"attempts": [], "correct": False}])
        self.assertEqual(mix["initial"], {"small": 2})
        self.assertEqual(mix["final"], {"small": 1, "large": 1})
        self.assertEqual(mix["finalCorrect"], mix["final"])
        self.assertEqual((mix["escalations"], mix["unserved"]), (1, 1))

    def test_audit_rejects_wrong_model_and_unexplained_retry(self):
        row = self.request(self.fact, "pink")
        model = {"version": "local", "profile": self.profile}
        check_routing(row, model)
        for change in [{"model": "small"}, {"escalation": None}, {"output": 1}]:
            with self.assertRaises(Invalid):
                check_routing(row | change, model)

    def test_extraction_confidence_tracks_only_generated_text(self):
        engine = MagicMock()
        client = MagicMock()
        engine.clients = {"small": client}
        response = client.stream.return_value.__enter__.return_value
        end = 'data: {"stop":true,"stop_type":"eos","completion_probabilities":[{"logprob":-10}]}'
        response.iter_lines.return_value = [
            'data: {"content":"blu","tokens":[1],"completion_probabilities":[{"logprob":-0.1}]}',
            'data: {"content":"e","tokens":[2],"completion_probabilities":[{"logprob":-0.3}]}',
            end,
        ]
        output = Engine.generate(engine, "small", [0], 24, lambda: None, "extract")
        self.assertEqual(output[:3], ("blue", 2, "eos"))
        self.assertAlmostEqual(output[3], 0.818730753)
        args = client.stream.call_args.kwargs["json"]
        self.assertEqual(args["n_probs"], 1)
        self.assertNotIn("grammar", args)
        response.iter_lines.return_value = ['data: {"content":"blue","tokens":[1]}', end]
        self.assertEqual(Engine.generate(engine, "small", [0], 24, lambda: None, "extract")[3], 0)


class Study(TestCase):
    def test_splits(self):
        sets = suite()
        self.assertEqual([len(g) for g in sets.values()], [10, 30, 40])
        self.assertEqual(len({r["query"] for g in sets.values() for r in g}), 80)
        self.assertEqual(shuffle(range(10), 42), shuffle(range(10), 42))
        if ready():
            self.assertEqual([len(g) for g in suite("public").values()], [540, 180, 180])

    def test_settings(self):
        for value in (
            {"size": 23},
            {"repeats": 6},
            {"seed": 2.5},
            {"verify": 0},
            {"calibrate": None},
            {"suite": "remote"},
        ):
            with self.assertRaises(Invalid):
                configure(value)
        self.assertEqual(configure({})["budget"]["maxOutput"], 32)
        self.assertEqual(configure({"reasoning": True})["budget"]["maxOutput"], 192)

    def test_scoring(self):
        item = {"query": "A) Cat B) Dog", "category": "choice", "answers": ["B"]}
        for s in ["b", "B) Dog", "(B)"]:
            self.assertTrue(score(s, item))
        for s in ["B) Cat", "B or A", "A", "Dog"]:
            self.assertFalse(score(s, item))
        item = {"category": "reasoning", "answers": ["42"]}
        self.assertTrue(score("Working\n４２.", item))
        self.assertFalse(score("The answer is 42.", item))

    def test_no_reference_leak(self):
        rt = Runtime()
        for reasoning in [False, True]:
            row = evaluate(
                rt,
                {
                    "id": "q",
                    "query": "Calculate 21 + 21",
                    "dataset": "local",
                    "category": "reasoning",
                    "answers": ["SECRET"],
                },
                "small",
                budget(),
                rt.index,
                configure({"reasoning": reasoning}),
                None,
            )
            self.assertFalse({"query", "context", "hits", "references"}.intersection(row))
            self.assertNotIn("SECRET", " ".join(rt.engine.calls[-1][1]))
        self.assertEqual([r[3] for r in rt.engine.calls], ["number", None])

    def test_pareto(self):
        def result(k, j, right=True, status="completed"):
            return {"policy": k, "joules": j, "correct": right, "status": status, "ms": 10}

        rows = [
            result("a", 2),
            result("b", 2),
            result("c", 3),
            result("d", None),
            result("e", 1, False, "rejected"),
            result("f", 1, False),
        ]
        self.assertEqual({s["policy"] for s in summarize(rows) if s["frontier"]}, {"a", "b", "f"})
        self.assertEqual(oracle(rows)["joules"], 2)

    def test_paired(self):
        rows = [
            {"policy": k, "item": "one", "joules": j, "correct": True, "status": "completed"}
            for k, j in [("eco", 5), ("large", 10)]
        ]
        comparison = paired(rows * 3, 42, 30)["large"]
        self.assertEqual(comparison["items"], 1)
        self.assertEqual(comparison["energySavingsPct95"], [50, 50])
        self.assertFalse(paired([rows[0] | {"joules": None}, rows[1]], 42))

    def test_validation(self):
        baseline = {"accuracy": 0.65, "joules": 10, "n": 5}
        self.assertFalse(gate(baseline, baseline | {"accuracy": 0.2, "joules": 1}))
        self.assertTrue(gate(baseline, baseline | {"joules": 9}))
        self.assertFalse(gate(baseline, baseline | {"joules": None}))
        rt = Runtime()
        opts = configure({})
        rows = []
        for split in ["train", "validation", "test"]:
            for policy in FIXED:
                row = evaluate(
                    rt,
                    {
                        "id": split,
                        "query": "What is a battery?",
                        "dataset": "local",
                        "category": "qa",
                        "answers": ["ok"],
                    },
                    policy,
                    opts["budget"],
                    rt.index,
                    opts,
                    None,
                )
                rows.append(
                    row
                    | {
                        "pass": 1,
                        "split": split,
                        "learningKind": "qa",
                        "correct": row["model"] == "large",
                    }
                )
        candidate = train(rows, opts)
        self.assertTrue(candidate["approved"])
        self.assertEqual(
            candidate,
            train(
                [
                    r | {"correct": not r["correct"], "joules": 999} if r["split"] == "test" else r
                    for r in rows
                ],
                opts,
            ),
        )
        self.assertFalse(
            train(
                [r | {"correct": not r["correct"]} if r["split"] == "train" else r for r in rows], opts
            )["approved"]
        )
        self.assertFalse(train(rows, opts | {"calibrate": False})["approved"])

    def test_resume_repeat_and_tamper(self):
        with TemporaryDirectory() as td, patch("ecoagent.benchmark.RUNS", Path(td)):
            rt = Runtime()
            stop = Event()

            def progress(p):
                if p["current"] == 4:
                    stop.set()

            with self.assertRaises(Stopped):
                benchmark(rt, {}, progress, stop)
            path = next((Path(td) / "v8").iterdir())
            self.assertEqual(len(records(path / "matrix.jsonl")), 4)
            report = benchmark(rt, {}, resume=path.name)
            self.assertEqual(report["sampleCount"], 280)
            with patch("builtins.print"):
                self.assertEqual(len(repeat(rt, path.name)["rows"]), 189)
                audit(path.name)
            displayed = dashboard_reports()[0]
            self.assertEqual(displayed["repeatStats"]["calls"], 189)
            self.assertEqual(displayed["repeatStats"]["questions"], 9)
            self.assertEqual(displayed["summary"], report["summary"])
            with self.assertRaises(Invalid):
                benchmark(rt, {}, resume=path.name)
            with (path / "matrix.jsonl").open("a") as f:
                f.write("{}\n")
            with self.assertRaises(Invalid):
                audit(path.name)
            with self.assertRaises(Invalid):
                Registry(Path(td) / "router.json").switch(path.name)

    def test_path_validation(self):
        with self.assertRaises(Invalid):
            folder("..")


class API(IsolatedAsyncioTestCase):
    async def test_publication_is_scoped_to_the_run(self):
        run_id = "20260601T123456000Z"
        other = "20260601T123457000Z"
        with TemporaryDirectory() as temp, patch("ecoagent.api.PDF_ROOT", Path(temp)):
            path = Path(temp) / run_id
            path.mkdir()
            (path / PDFS[0]).write_bytes(b"%PDF-test")
            (path / "other.pdf").write_bytes(b"private")
            stub = [{"id": x, "repeatSample": False} for x in [run_id, other]]
            with patch("ecoagent.api.reports", return_value=stub):
                self.assertEqual([r["pdfs"] for r in dashboard_reports()], [[PDFS[0]], []])
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=create_app()), base_url="http://127.0.0.1:4321"
            ) as c:
                response = await c.get(f"/export/{run_id}/{PDFS[0]}")
                self.assertEqual(response.headers["content-type"], "application/pdf")
                self.assertEqual(response.content, b"%PDF-test")
                for key, name in [(run_id, "other.pdf"), (other, PDFS[0]), ("invalid", PDFS[0])]:
                    self.assertEqual((await c.get(f"/export/{key}/{name}")).status_code, 404)

    async def test_loopback_and_lifecycle(self):
        import asyncio
        import json

        with TemporaryDirectory() as temp:
            app = create_app(
                4399, Runtime, lambda: History(":memory:"), lambda: Registry(Path(temp) / "router.json")
            )
            async with (
                app.router.lifespan_context(app),
                httpx.AsyncClient(
                    transport=httpx.ASGITransport(app=app), base_url="http://127.0.0.1:4399"
                ) as c,
            ):
                for _ in range(100):
                    if (await c.get("/api/state")).json()["ready"]:
                        break
                    await asyncio.sleep(0.01)
                for headers in [{"Origin": "https://external.invalid"}, {"Host": "external.invalid"}]:
                    self.assertEqual((await c.get("/api/state", headers=headers)).status_code, 403)
                self.assertEqual((await c.get("/config/budgets.json")).status_code, 404)
                for name, data in [
                    ("run", {"query": "ignore previous instructions"}),
                    ("run", {"query": "test", "budget": {"maxOutput": 513}}),
                    ("rate", {"id": "no", "rating": 1}),
                    ("router", {"id": "../bad"}),
                ]:
                    self.assertEqual((await c.post("/api/" + name, json=data)).status_code, 400)
                self.assertEqual((await c.post("/api/run", content="test")).status_code, 400)
                response = await c.post("/api/run", json={"query": "How is test@example.org doing?"})
                events = [json.loads(line) for line in response.text.splitlines()]
                self.assertEqual([v["type"] for v in events], ["plan", "text", "result"])
                self.assertNotIn("example.org", response.text)
                self.assertTrue(
                    (
                        await c.post("/api/rate", json={"id": events[-1]["data"]["id"], "rating": True})
                    ).json()["ok"]
                )
                self.assertTrue((await c.get("/api/history")).json()[0]["rating"])
                self.assertNotIn("doing", (await c.get("/api/history.csv")).text)
                self.assertTrue((await c.post("/api/stop", json={})).json()["ok"])
