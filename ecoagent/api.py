"""Loopback-only FastAPI application for the existing dashboard."""

import asyncio
import json
import logging
import re
import threading
from contextlib import asynccontextmanager, suppress
from statistics import median

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse, Response, StreamingResponse

from .audit import Registry
from .benchmark import Runtime, benchmark, configure, cpu, csv_text, folder, reports, valid_id
from .codex import CODE_MODES, MODES, SCORED_MODES, run_codex, usage_csv, usage_report, validate_prompt
from .data import ready, records
from .lab import History, Lab
from .settings import LIMITS, MODELS, PROFILES, ROOT, Invalid, Stopped, encode, load, safe_hit

LOG = logging.getLogger("uvicorn.error")
WEB = ROOT / "web"
PDF_ROOT = ROOT / "output" / "pdf"
PDFS = ("EcoAgent-Benchmark-Report.pdf", "EcoAgent-Technical-Guide.pdf")
ASSETS = {"index.html", "app.js", "styles.css", "mark.svg", "manrope.woff2", "plex.woff2"}
EXPORTS = {
    "GreenAgentBench.jsonl",
    "GreenAgentBench.csv",
    "calibration.jsonl",
    "matrix.jsonl",
    "adaptive.jsonl",
    "report.json",
    "plan.json",
    "repeat-sample.json",
    "coverage.json",
    "local-check.json",
}


def published_pdf(run_id, name):
    if not valid_id(run_id) or name not in PDFS:
        return None
    path = PDF_ROOT / run_id / name
    if path.is_file() and not path.is_symlink() and path.resolve().parent == PDF_ROOT.resolve() / run_id:
        return path
    return None


def dashboard_reports():
    """Attach run-specific downloads and repeat diagnostics without changing the scored report."""
    results = reports()
    for report in results:
        run_id = report["id"]
        report["pdfs"] = [name for name in PDFS if published_pdf(run_id, name)]
        if report.get("protocol", 0) >= 8 and (folder(run_id) / "coverage.json").is_file():
            report["coverage"] = load(folder(run_id) / "coverage.json")["summary"]
            if (folder(run_id) / "local-check.json").is_file():
                report["followup"] = load(folder(run_id) / "local-check.json")["summary"]
        if report["repeatSample"]:
            sample = load(folder(run_id) / "repeat-sample.json")
            cvs = [row["cv"] for row in sample["within"] if row["cv"] is not None]
            report["repeatStats"] = {
                "calls": len(sample["rows"]),
                "questions": len(sample["items"]),
                "pairs": len(cvs),
                "medianCV": median(cvs) if cvs else None,
                "atLimit": sum(cv >= 0.10 for cv in cvs),
            }
    return results


def error(message, status):
    return JSONResponse({"error": message}, status_code=status)


async def body(req):
    if not req.headers.get("content-type", "").startswith("application/json"):
        raise Invalid("Expected JSON.")
    raw = bytearray()
    async for part in req.stream():
        if len(raw) + len(part) > 100000:
            raise Invalid("Request too large.")
        raw.extend(part)
    try:
        value = json.loads(raw)
    except (ValueError, RecursionError):
        raise Invalid("Malformed JSON.") from None
    if not isinstance(value, dict):
        raise Invalid("Expected an object.")
    return value


def create_app(port=4321, runtime_factory=Runtime, history_factory=History, registry_factory=Registry):
    state = {
        "ready": False,
        "loading": "Starting local models",
        "active": None,
        "cpu": cpu(),
        "models": MODELS,
        "defaults": PROFILES["Balanced"],
        "profiles": PROFILES,
        "limits": LIMITS,
        "questions": len(records(ROOT / "data/test.jsonl")),
        "training": len(records(ROOT / "data/calibration.jsonl")),
    }

    def loading(message):
        state["loading"] = message
        LOG.info(message)

    async def load_runtime():
        try:
            await asyncio.to_thread(app.state.rt.start)
            rt = app.state.rt
            state.update(
                ready=True,
                engine=rt.engine.info,
                loading=None,
                idle={key: rt.idle[key] for key in ("cpuW", "gpuW")},
            )
        except Exception as exc:
            LOG.exception("Runtime initialization failed")
            state.update(ready=False, loading=None, error=str(exc))

    async def clean():
        while True:
            await asyncio.sleep(3600)
            await asyncio.to_thread(app.state.lab.history.clean)

    @asynccontextmanager
    async def lifespan(app):
        rt = runtime_factory(loading)
        app.state.rt = rt
        state.update(documents=len(rt.corpus), sources=rt.meter.sources)
        app.state.lab = Lab(history_factory(), registry_factory())
        app.state.cancel = threading.Event()
        app.state.job = None
        initialization = asyncio.create_task(load_runtime())
        sweeper = asyncio.create_task(clean())
        try:
            yield
        finally:
            app.state.cancel.set()
            sweeper.cancel()
            with suppress(asyncio.CancelledError):
                await sweeper
            await initialization
            if app.state.job:
                await app.state.job
            await asyncio.to_thread(rt.close)
            app.state.lab.history.close()

    app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)

    @app.middleware("http")
    async def local(req: Request, call_next):
        host = req.headers.get("host", "")
        if (
            host not in (f"127.0.0.1:{port}", f"localhost:{port}")
            or req.headers.get("origin", "http://" + host) != "http://" + host
        ):
            return error("Local requests only", 403)
        response = await call_next(req)
        response.headers.update(
            {
                "Cache-Control": "no-store",
                "X-Content-Type-Options": "nosniff",
                "Content-Security-Policy": "default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; frame-ancestors 'none'; base-uri 'none'",
            }
        )
        return response

    @app.exception_handler(Invalid)
    async def invalid(req, exc):
        return error(str(exc), exc.status)

    @app.get("/api/{name}")
    async def get(name: str, batch: str | None = None):
        lab = app.state.lab
        if name == "state":
            return state | {
                "publicReady": ready(),
                "router": lab.registry.state(),
                "remaining": lab.session.remaining,
            }
        if name == "history":
            return lab.history.rows(200)
        if name == "history.csv":
            return Response(csv_text(lab.history.rows(), False), media_type="text/csv")
        if name == "codex":
            from .study import published, regression_report

            data = await asyncio.to_thread(usage_report)
            studies = data["routing"]["studies"]
            for coding, repair, refine in (
                (True, True, True),
                (True, True, False),
                (True, False, False),
                (False, False, False),
            ):
                if not any(
                    "previous" in item
                    and bool(item.get("coding")) == coding
                    and bool(item.get("repair")) == repair
                    and bool(item.get("refine")) == refine
                    and not item.get("pilot")
                    and item["summary"]["runs"] == item["size"]
                    for item in studies
                ):
                    archive = await asyncio.to_thread(published, coding, repair, refine)
                    if archive:
                        studies.append(archive)
            if any(item.get("refine") for item in studies):
                data["routing"]["regressions"] = await asyncio.to_thread(regression_report)
            return data
        if name == "codex.csv":
            return Response(await asyncio.to_thread(usage_csv), media_type="text/csv")
        if name == "codex-routes.csv":
            from .hybrid import routes_csv
            from .study import CODING, PUBLISHED, REFINE, REPAIR, export_study

            archives = {
                "published": PUBLISHED,
                "published-coding": CODING,
                "published-repair": REPAIR,
                "published-refine": REFINE,
            }
            if batch in archives:
                path = archives[batch]
                if not path.is_file() or path.is_symlink() or path.resolve() != path:
                    return error("Study unavailable", 404)
                return FileResponse(path, media_type="text/csv")
            if batch:
                return Response(await asyncio.to_thread(export_study, batch), media_type="text/csv")
            return Response(await asyncio.to_thread(routes_csv), media_type="text/csv")
        if name == "reports":
            return await asyncio.to_thread(dashboard_reports)
        if name == "corpus":
            return [safe_hit(d) for d in app.state.rt.corpus]
        return error("Not found", 404)

    @app.get("/export/{run_id}/{name}")
    async def export(run_id: str, name: str):
        if name in PDFS:
            pdf = published_pdf(run_id, name)
            if pdf is None:
                return error("Not found", 404)
            return FileResponse(pdf, filename=name, media_type="application/pdf")
        if name not in EXPORTS:
            return error("Not found", 404)
        path = folder(run_id) / name
        if not path.is_file() or path.is_symlink():
            return error("Not found", 404)
        return FileResponse(path, filename=name, media_type="application/octet-stream")

    @app.post("/api/{name}")
    async def post(name: str, request: Request):
        values = await body(request)
        lab = app.state.lab
        if name == "rate":
            rating = values.get("rating")
            if (
                not isinstance(values.get("id"), str)
                or "rating" not in values
                or (rating is not None and type(rating) != bool)
            ):
                raise Invalid("Invalid rating.")
            lab.cache.clear()
            return {"ok": lab.history.rate(values["id"], rating)}
        if name == "stop":
            app.state.cancel.set()
            return {"ok": True}
        if name == "codex-cache-clear":
            from .optimization import clear_cache

            if values or state["active"]:
                raise Invalid("Clear the answer cache while EcoAgent is idle.")
            return {"cleared": await asyncio.to_thread(clear_cache)}
        if (not state["ready"] and name != "codex") or state["active"]:
            return error(state.get("error", "Inference engine busy. Please wait."), 409)
        if name == "router":
            state["active"] = {"job": "router"}
            try:
                result = await asyncio.to_thread(lab.registry.switch, values.get("id"))
                lab.cache.clear()
                return result
            finally:
                state["active"] = None
        if name not in ("run", "benchmark", "codex"):
            return error("Not found", 404)
        lab.session.admit()
        if name == "codex":
            from .hybrid import validate_reference

            mode = values.get("mode", "standard")
            allowed = {"query", "mode", "expected"} if mode in SCORED_MODES else {"query", "mode"}
            if mode in CODE_MODES:
                from .checks import validate as validate_checks

                allowed.add("checks")
                validate_checks(values.get("checks"))
            if set(values) - allowed or "query" not in values or mode not in MODES:
                raise Invalid("Expected a Codex prompt and an optional supported mode.")
            validate_reference(mode, values.get("expected"))
            config = validate_prompt(values["query"])
        else:
            config = lab.prepare(values) if name == "run" else configure(values)
        signal = app.state.cancel = threading.Event()
        state["active"] = {"job": "query" if name == "run" else name}
        loop = asyncio.get_running_loop()
        events = asyncio.Queue()

        def emit(kind, data):
            if kind == "progress":
                state["active"] = {"job": "benchmark", **data}
            loop.call_soon_threadsafe(events.put_nowait, encode({"type": kind, "data": data}) + "\n")

        def run():
            try:
                if name == "codex":
                    encoder = getattr(app.state.rt.engine, "embed", False) if state["ready"] else False
                    emit(
                        "result",
                        run_codex(
                            config,
                            directory=ROOT,
                            source="dashboard",
                            cancel=signal,
                            mode=mode,
                            encoder=encoder,
                            engine=app.state.rt.engine if state["ready"] else False,
                            expected=values.get("expected"),
                            checks=values.get("checks"),
                            progress=lambda message: emit("phase", message),
                        ),
                    )
                elif name == "run":
                    emit("result", lab.run(app.state.rt, config, values, signal, emit))
                else:
                    emit(
                        "report",
                        benchmark(app.state.rt, config, lambda update: emit("progress", update), signal),
                    )
            except (Stopped, Invalid) as exc:
                emit("error", str(exc))
            except Exception:
                LOG.exception("Inference job failed")
                emit(
                    "error",
                    "Codex tracking failed. Check the local server and storage."
                    if name == "codex"
                    else "Local inference failed. Check the server and available memory.",
                )
            finally:
                state["active"] = None
                loop.call_soon_threadsafe(events.put_nowait, None)

        async def stream():
            try:
                while (item := await events.get()) is not None:
                    yield item
            finally:
                if name != "benchmark":
                    signal.set()

        app.state.job = asyncio.create_task(asyncio.to_thread(run))
        return StreamingResponse(stream(), media_type="application/x-ndjson")

    @app.get("/{name:path}")
    async def assets(name: str):
        name = name or "index.html"
        if name not in ASSETS and not re.fullmatch(r"icons/[a-z0-9-]+\.svg", name):
            return error("Not found", 404)
        if not (WEB / name).is_file():
            return error("Not found", 404)
        return FileResponse(WEB / name, media_type="text/javascript" if name == "app.js" else None)

    return app
