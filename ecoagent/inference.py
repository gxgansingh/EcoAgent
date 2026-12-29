"""Own the local llama.cpp servers. Only this adapter talks to the model runtime."""

import hashlib
import json
import math
import os
import re
import secrets
import socket
import subprocess
import tempfile
import time
import zipfile
from contextlib import ExitStack
from pathlib import Path

import httpx

from .settings import MODELS, ROOT, RUNTIME, sha256

LIB = ROOT / ".runtime" / "llama"
WEIGHTS = ROOT / "models"
HIDDEN = getattr(subprocess, "CREATE_NO_WINDOW", 0)
GRAMMARS = {"choice": "root ::= [ABCD]", "number": 'root ::= "-"? [0-9]+ ("." [0-9]+)?'}
GRAMMARS["expression"] = "root ::= [-+*/0-9.()]+"


def download(url, path, expected):
    path.parent.mkdir(exist_ok=True, parents=True)
    partial = path.with_suffix(path.suffix + ".part")
    subprocess.run(
        [
            "curl.exe" if os.name == "nt" else "curl",
            "-fLsS",
            "--retry",
            "3",
            "--connect-timeout",
            "20",
            "--speed-limit",
            "1024",
            "--speed-time",
            "90",
            "-C",
            "-",
            "-o",
            str(partial),
            url,
        ],
        check=True,
        creationflags=HIDDEN,
    )
    if sha256(partial) != expected:
        partial.unlink()
        raise RuntimeError(f"Checksum failed for {path.name}")
    partial.replace(path)


def executable():
    if os.name != "nt" or os.getenv("ECO_LLAMA_SERVER"):
        path = Path(os.environ.get("ECO_LLAMA_SERVER", "/usr/local/bin/llama-server"))
        if not path.is_file() or sha256(path) != os.environ.get("ECO_LLAMA_SHA256"):
            raise RuntimeError(
                "Set ECO_LLAMA_SERVER and ECO_LLAMA_SHA256 for your local llama-server build."
            )
        return path.resolve()
    for name, digest in RUNTIME["files"].items():
        path = LIB / name
        if not path.is_file() or sha256(path) != digest:
            raise RuntimeError(f"Missing or corrupt runtime file {name}. Run python -m ecoagent setup.")
    return LIB / "llama-server.exe"


def setup():
    if os.name == "nt" and not os.getenv("ECO_LLAMA_SERVER"):
        try:
            executable()
        except RuntimeError:
            version = RUNTIME["version"]
            LIB.mkdir(parents=True, exist_ok=True)
            with tempfile.TemporaryDirectory(dir=LIB.parent) as tmp:
                archive = Path(tmp) / "llama.zip"
                download(
                    f"https://github.com/ggml-org/llama.cpp/releases/download/{version}/llama-{version}-bin-win-vulkan-x64.zip",
                    archive,
                    RUNTIME["sha256"],
                )
                with zipfile.ZipFile(archive) as z:
                    for name, expected in RUNTIME["files"].items():
                        data = z.read(name)
                        if hashlib.sha256(data).hexdigest() != expected:
                            raise RuntimeError("Runtime verification failed.")
                        (LIB / name).write_bytes(data)
    executable()
    for model in MODELS.values():
        path = WEIGHTS / model["file"]
        if not path.exists():
            print("Downloading", model["name"], flush=True)
            download(
                f"https://huggingface.co/{model['repo']}/resolve/{model['rev']}/{model['file']}",
                path,
                model["sha256"],
            )
        verify(model)
        print("Verified", model["name"])


def verify(model):
    path = WEIGHTS / model["file"]
    if not path.is_file() or path.stat().st_size != model["bytes"] or sha256(path) != model["sha256"]:
        raise RuntimeError(
            f"Missing or invalid {model['file']}. Check the file and run python -m ecoagent setup."
        )


def chat(model, system, message):
    def escape(t):
        return t.replace("<|", "< |").replace("|>", "| >")

    result = f"<|im_start|>system\n{escape(system)}<|im_end|>\n<|im_start|>user\n{escape(message)}<|im_end|>\n<|im_start|>assistant\n"
    return result + ("<think>\n\n</think>\n\n" if model == "small" else "")


def select_device(binary):
    backend = os.getenv("ECO_BACKEND", "auto").lower()
    if backend not in ("cpu", "auto", "cuda", "vulkan"):
        raise RuntimeError("Unsupported ECO_BACKEND.")
    if backend == "cpu":
        return "none", "CPU"
    p = subprocess.run(
        [str(binary), "--list-devices"],
        check=True,
        capture_output=True,
        text=True,
        errors="replace",
        creationflags=HIDDEN,
        timeout=45,
    )
    devices = re.findall(r"^\s*((?:Vulkan|CUDA)\d+): (.+?) \(\d+ MiB", p.stdout + p.stderr, re.MULTILINE)
    matches = [
        d
        for d in devices
        if (backend == "auto" or d[0].lower().startswith(backend)) and "nvidia" in d[1].lower()
    ]
    if matches:
        return matches[0]
    if backend != "auto":
        for key, name in devices:
            if key.lower().startswith(backend):
                return key, name
        raise RuntimeError(f"No {backend} device found.")
    return "none", "CPU"


def _stop(p):
    if p.poll() is None:
        p.terminate()
        try:
            p.wait(8)
        except subprocess.TimeoutExpired:
            p.kill()
            p.wait()


class Engine(ExitStack):
    def __init__(self, progress=print, *, embedding_only=False, only_model=None):
        super().__init__()
        self.clients = {}
        progress("Verifying local models")
        binary = executable()
        if embedding_only or only_model:
            key = "embedding" if embedding_only else only_model
            verify(MODELS[key])
            device = "none" if key == "embedding" else select_device(binary)[0]
            try:
                self.clients[key] = self._start(binary, key, device)
            except BaseException:
                self.close()
                raise
            return
        for spec in MODELS.values():
            verify(spec)
        device, name = select_device(binary)
        self.info = {
            "backend": re.sub(r"\d+$", "", device) if device != "none" else "CPU",
            "devices": [name],
            "runtime": RUNTIME["version"]
            if not os.getenv("ECO_LLAMA_SERVER") and os.name == "nt"
            else sha256(binary),
        }
        try:
            for key, model in MODELS.items():
                progress("Loading " + model["name"])
                self.clients[key] = self._start(binary, key, device)
            for key in ("small", "large"):
                progress("Warming " + MODELS[key]["name"])
                for n in (1, 24, 90):
                    tokens = self.tokenize(
                        key, chat(key, "Reply briefly.", "Count to ten." + " Warmup." * n)
                    )
                    self.generate(key, tokens, 8, lambda: None)
        except BaseException:
            self.close()
            raise

    def _start(self, binary, key, device):
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            port = probe.getsockname()[1]
        token = secrets.token_urlsafe(32)
        embedding = key == "embedding"
        dev = "none" if embedding else device
        cmd = [
            str(binary),
            "--model",
            str(WEIGHTS / MODELS[key]["file"]),
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
            "--no-webui",
            "--parallel",
            "1",
            "--ctx-size",
            "512" if embedding else "4096",
            "--device",
            dev,
            "--gpu-layers",
            "0" if dev == "none" else "all",
            "--batch-size",
            "512",
            "--ubatch-size",
            "512",
            "--threads",
            "4",
            "--cache-ram",
            "0",
        ]
        if embedding:
            cmd += ["--embedding", "--pooling", "cls"]
        env = {k: v for k, v in os.environ.items() if not k.startswith(("LLAMA_ARG_", "LLAMA_API_KEY"))}
        env["LLAMA_API_KEY"] = token
        # Do not forward model output or prompts to the terminal or disk.
        p = subprocess.Popen(
            cmd,
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=HIDDEN,
        )
        self.callback(_stop, p)
        client = self.enter_context(
            httpx.Client(
                base_url=f"http://127.0.0.1:{port}",
                headers={"Authorization": "Bearer " + token},
                timeout=60,
                trust_env=False,
            )
        )
        deadline = time.monotonic() + 150
        while time.monotonic() < deadline:
            if p.poll() is not None:
                raise RuntimeError(
                    f"{key} model server stopped at startup ({p.returncode}). Check GPU memory or set ECO_BACKEND=cpu."
                )
            try:
                if client.get("/health", timeout=1).status_code == 200:
                    return client
            except httpx.HTTPError:
                pass
            time.sleep(0.2)
        raise RuntimeError(f"{key} model startup timed out.")

    def tokenize(self, key, text):
        return (
            self.clients[key]
            .post("/tokenize", json={"content": text, "parse_special": True, "add_special": False})
            .raise_for_status()
            .json()["tokens"]
        )

    def embed(self, text):
        # Token truncation keeps long passages within the BGE encoder's context.
        c = self.clients["embedding"]
        tokens = (
            c.post("/tokenize", json={"content": text, "add_special": True})
            .raise_for_status()
            .json()["tokens"]
        )
        if len(tokens) > 512:
            tokens = tokens[:511] + tokens[-1:]
        return (
            c.post("/v1/embeddings", json={"input": tokens, "encoding_format": "float"})
            .raise_for_status()
            .json()["data"][0]["embedding"]
        )

    def generate(self, key, tokens, cap, stop, fmt=None):
        args = {
            "prompt": tokens,
            "n_predict": cap,
            "temperature": 0,
            "seed": 42,
            "cache_prompt": False,
            "stream": True,
            "return_tokens": True,
        }
        probabilities = []
        if fmt == "extract":
            args["n_probs"] = 1
        elif fmt:
            args["grammar"] = GRAMMARS[fmt]
        parts = []
        count = 0
        reason = stop()
        if not reason:
            with self.clients[key].stream("POST", "/completion", json=args) as response:
                response.raise_for_status()
                for line in response.iter_lines():
                    if not line.startswith("data:"):
                        continue
                    raw = line[5:].strip()
                    if raw == "[DONE]":
                        break
                    d = json.loads(raw)
                    if "error" in d:
                        raise RuntimeError("Local generation failed.")
                    parts.append(d.get("content", ""))
                    if fmt == "extract" and parts[-1]:
                        for token in d.get("completion_probabilities") or []:
                            value = token.get("logprob")
                            if isinstance(value, (int, float)) and math.isfinite(value) and value <= 0:
                                probabilities.append(value)
                            else:
                                probabilities.append(-math.inf)
                    count += len(d.get("tokens") or [])
                    if d.get("stop"):
                        reason = "output" if d.get("stop_type") == "limit" else "eos"
                        if not count:
                            count = min(cap, d.get("tokens_predicted", 0))
                        # llama-server reports the terminal EOG in tokens_predicted.
                        if d.get("stop_type") == "eos" and count == d.get("tokens_predicted"):
                            count = max(0, count - 1)
                        break
                    reason = stop()
                    if reason:
                        break
        if not reason:
            raise RuntimeError("Local generation ended unexpectedly.")
        result = "".join(parts).strip(), count, reason
        if fmt == "extract":
            confidence = math.exp(sum(probabilities) / len(probabilities)) if probabilities else 0.0
            return *result, confidence
        return result
