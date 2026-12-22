"""CPU package and discrete GPU energy, in joules. Missing channels remain null."""

import ctypes as ct
import sys
from contextlib import ExitStack
from pathlib import Path
from statistics import median
from threading import Event, Lock, Thread
from time import perf_counter, sleep

import pynvml as nv

from .settings import now


def carbon(joules, intensity):
    return None if joules is None else joules * intensity / 3600


def delta(start, end, span=0):
    if start is None or end is None:
        return None
    value = end - start + (span if end < start else 0)
    return value if value > 0 else None


def read(fn):
    try:
        return fn()
    except (OSError, ValueError, nv.NVMLError):
        return None


def corrected(raw, idle):
    result = raw.copy()
    result.update(
        accounting="net",
        grossJ=raw["joules"],
        grossCpuJ=raw["cpuJ"],
        grossGpuJ=raw["gpuJ"],
        idleCpuW=idle["cpuW"],
        idleGpuW=idle["gpuW"],
        belowIdle=False,
    )
    for name in ("cpu", "gpu"):
        j, w = raw[name + "J"], idle[name + "W"]
        net = None if j is None or w is None else j - w * raw["ms"] / 1000
        if net is not None and net < 0:
            result["belowIdle"] = True
        result[name + "J"] = None if net is None else max(0.0, net)
    result["joules"] = (
        None if None in (result["cpuJ"], result["gpuJ"]) else result["cpuJ"] + result["gpuJ"]
    )
    return result


def windows_cpu(stack):
    lib = ct.WinDLL("pdh.dll")
    query, handle = ct.c_void_p(), ct.c_void_p()

    def check(code):
        if code:
            raise OSError(f"PDH status {code:#x}")

    check(lib.PdhOpenQueryW(None, 0, ct.byref(query)))
    stack.callback(lib.PdhCloseQuery, query)
    check(
        lib.PdhAddEnglishCounterW(query, r"\Energy Meter(RAPL_Package0_PKG)\Energy", 0, ct.byref(handle))
    )

    class Sample(ct.Structure):
        _fields_ = [("status", ct.c_uint32), ("value", ct.c_double)]

    def counter():
        result = Sample()
        check(lib.PdhCollectQueryData(query))
        check(lib.PdhGetFormattedCounterValue(handle, 0x200, None, ct.byref(result)))
        if result.status > 1:
            raise OSError("Invalid energy sample.")
        return result.value * 3.6e-9

    return counter


class Meter(ExitStack):
    def __init__(self):
        super().__init__()
        self.sources = {"cpu": None, "gpu": None}
        self.errors = {}
        self.cpu = self.power = self.gpu = lambda: None
        self.span = 0
        try:
            if sys.platform == "win32":
                self.cpu = windows_cpu(self)
                self.cpu()
                self.sources["cpu"] = "Windows RAPL package 0"
            else:
                root = next(
                    p
                    for p in Path("/sys/class/powercap").glob("*-rapl:0")
                    if p.name.split("-")[0] in ("intel", "amd")
                )
                self.span = float((root / "max_energy_range_uj").read_text()) / 1e6
                self.cpu = lambda: float((root / "energy_uj").read_text()) / 1e6
                self.cpu()
                self.sources["cpu"] = "Linux RAPL package 0"
        except (StopIteration, OSError, ValueError) as e:
            self.errors["cpu"] = str(e) or "No RAPL counter."
        try:
            nv.nvmlInit()
            self.callback(nv.nvmlShutdown)
            h = nv.nvmlDeviceGetHandleByIndex(0)
            self.gpu = lambda: nv.nvmlDeviceGetTotalEnergyConsumption(h) / 1000

            def power():
                value = nv.nvmlDeviceGetFieldValues(h, [186])[0]
                if value.nvmlReturn or value.valueType != 1:
                    raise ValueError("No instantaneous power field")
                return value.value.uiVal / 1000

            if read(power) is not None:
                self.power = power
                self.sources["gpu"] = "NVML instantaneous power"
            else:
                self.power = lambda: nv.nvmlDeviceGetPowerUsage(h) / 1000
                self.power()
                self.sources["gpu"] = "NVML averaged power"
        except (OSError, nv.NVMLError, ValueError) as e:
            self.errors["gpu"] = str(e)

    def start(self):
        return Window(self)

    def idle(self, count=9, duration=0.6):
        sleep(4.5)
        samples = []
        for _ in range(count):
            with self.start() as window:
                sleep(duration)
            samples.append(window.result)

        def watts(k):
            valid = [s[k] * 1000 / s["ms"] for s in samples if s[k] is not None]
            return median(valid) if len(valid) > count / 2 else None

        return {"cpuW": watts("cpuJ"), "gpuW": watts("gpuJ"), "samples": samples, "timestamp": now()}


class Window:
    def __init__(self, meter):
        self.m = meter
        self.done = Event()
        self.lock = Lock()
        self.g0 = read(meter.gpu)
        self.c0 = read(meter.cpu)
        self.power = read(meter.power)
        self.start = self.prev = perf_counter()
        self.integral = 0.0
        self.samples = 1
        self.worker = Thread(target=self._poll, daemon=True)
        self.worker.start()

    def _poll(self):
        while not self.done.wait(0.012):
            with self.lock:
                self._sample()

    def _sample(self):
        watts = read(self.m.power)
        stamp = perf_counter()
        if None in (self.power, watts):
            self.integral = None
        elif self.integral is not None:
            self.integral += (self.power + watts) * (stamp - self.prev) / 2
        self.samples += 1
        self.prev, self.power = stamp, watts

    def read(self, idle=None):
        with self.lock:
            self._sample()
            ms = (self.prev - self.start) * 1000
            cpu = delta(self.c0, read(self.m.cpu), self.m.span)
            integral = self.integral or None
            counter = delta(self.g0, read(self.m.gpu))
            use = (
                ms >= 1000
                and counter is not None
                and (integral is None or abs(counter - integral) <= 0.25 * integral)
            )
            gpu = counter if use else integral
            raw = {
                "ms": ms,
                "cpuJ": cpu,
                "gpuJ": gpu,
                "joules": None if None in (cpu, gpu) else cpu + gpu,
                "gpuMethod": "NVML energy counter" if use else self.m.sources["gpu"],
                "integralJ": integral,
                "counterJ": counter,
                "gpuSamples": self.samples,
                "shortWindow": ms < (1000 if self.m.sources["gpu"] == "NVML averaged power" else 100),
                "sources": self.m.sources,
            }
            return corrected(raw, idle) if idle is not None else raw

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.done.set()
        self.worker.join()
        self.result = self.read()
