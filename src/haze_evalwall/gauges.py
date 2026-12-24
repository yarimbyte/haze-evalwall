"""The gauges of the computer the AI runs on, beside its test.

One long-lived read-only SSH connection prints one line of numbers every five seconds: the graphics card's
temperature, load and memory, and the processor's, memory's and disk's counters. Only numbers cross the
connection: no disk, path or computer name. With a file the readings are kept, one JSON object a line, so a replay
shows the computer as it was then.
"""

from __future__ import annotations

import ctypes
import json
import subprocess
import sys
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

EVERY_S = 5
# Older than this a value says nothing about now, and the line has a gap.
STALE_S = 3 * EVERY_S
RETRY_S = 10
POINTS = 150
SECTOR = 512
# How much of the load's history the screen gets: it is drawn reading by reading.
LOAD_S = 600
# nvidia-smi's own loop sets the pace; everything else is read by the shell itself, but for one `df`.
QUERY = (
    "export LC_ALL=C; nvidia-smi -i 0 --query-gpu=temperature.gpu,utilization.gpu,memory.used,memory.total"
    f" --format=csv,noheader,nounits --loop={EVERY_S} | while IFS= read -r g; do "
    "read -r _ u n s i w q k t _ </proc/stat; "
    "mt=0; ma=0; while read -r a b _; do case $a in MemTotal:) mt=$b;; MemAvailable:) ma=$b; break;; esac; done </proc/meminfo; "
    # Whole disks only: a partition has no entry of its own in /sys/block.
    "r=0; v=0; while read -r _ _ d _ _ x _ _ _ y _; do case $d in loop*|ram*|zram*|dm-*|md*|sr*) continue;; esac; "
    "[ -e /sys/block/$d ] && r=$((r+x)) && v=$((v+y)); done </proc/diskstats; "
    "set -- $(df -P -B1 / | tail -n 1); "
    "echo \"$g, $((u+n+s+q+k+t)), $((u+n+s+i+w+q+k+t)), $mt, $ma, $r, $v, $3, $(($3+$4))\"; done"
)


def ssh_command(host: str) -> list[str]:
    return [
        "ssh", "-T", "-o", "BatchMode=yes", "-o", "ConnectTimeout=10",
        "-o", "ServerAliveInterval=5", "-o", "ServerAliveCountMax=2", host, QUERY,
    ]  # fmt: skip


class Lines:
    """Turns the connection's lines into readings. Rates need two lines of the same connection."""

    def __init__(self) -> None:
        self._before: tuple[float, list[int]] | None = None

    def read(self, line: str, now: float) -> dict[str, Any] | None:
        parts = [part.strip() for part in line.split(",")]
        if len(parts) != 12 or not parts[0].isdigit() or int(parts[0]) >= 150:
            return None
        # A value the card does not tell ("[N/A]") is left out, not taken for 0.
        c, load, card_used, card_total = (int(part) if part.isdigit() else None for part in parts[:4])
        if not all(part.isdigit() for part in parts[4:]):
            return None
        busy, ticks, mem_total, mem_free, read, written, disk_used, disk_total = map(int, parts[4:])
        found: dict[str, Any] = {
            "c": c, "load": load, "card_used": card_used, "card_total": card_total,
            "mem_used": mem_total - mem_free, "mem_total": mem_total, "disk_used": disk_used, "disk_total": disk_total,
        }  # fmt: skip
        if self._before:
            at, (busy0, ticks0, read0, written0) = self._before
            passed = now - at
            if ticks > ticks0 and passed > 0 and read >= read0 and written >= written0:
                found["cpu"] = round(100 * (busy - busy0) / (ticks - ticks0))
                found["disk_read"] = round((read - read0) * SECTOR / passed)
                found["disk_write"] = round((written - written0) * SECTOR / passed)
        self._before = now, [busy, ticks, read, written]
        return {key: value for key, value in found.items() if value is not None}


class Gauges:
    """The readings of the AI's computer, kept in a file when there is one."""

    def __init__(self, keep: Path | None = None) -> None:
        self.keep = keep
        self.samples: list[tuple[float, dict[str, Any]]] = []
        self.live = False
        self._lock = threading.Lock()
        if keep and keep.is_file():
            for line in keep.read_text(encoding="utf-8").splitlines():
                try:
                    value = json.loads(line)
                    at = float(value.pop("at"))
                    int(value["c"])
                except (ValueError, TypeError, KeyError):
                    continue  # The line a stopped server left half written.
                self.samples.append((at, value))

    def add(self, reading: dict[str, Any], now: float) -> None:
        with self._lock:
            self.samples.append((now, reading))
            if self.keep:
                self.keep.parent.mkdir(parents=True, exist_ok=True)
                with self.keep.open("a", encoding="utf-8") as handle:
                    handle.write(json.dumps({"at": round(now, 1), **reading}) + "\n")

    def state(self, began: float | None, then: float | None = None) -> dict[str, Any] | None:
        """What a screen draws since the test ``began``, as of ``then`` or of now; ``None`` when there is nothing
        measured and nothing measuring."""
        now, live = then or time.time(), then is not None or self.live
        since = (began or 0) - STALE_S
        with self._lock:
            shown = [(at, value) for at, value in self.samples if since <= at <= now]
        if not live and not shown:
            return None
        last = shown[-1] if shown else None
        fresh = live and last is not None and now - last[0] <= STALE_S
        before = [value["c"] for at, value in shown if began is not None and at <= began]
        lines: list[list[list[float]]] = []
        width = (shown[-1][0] - shown[0][0]) / POINTS if shown else 0
        kept = previous = 0.0
        for at, value in shown:
            if not lines or at - previous > STALE_S:
                lines.append([])
            elif at - kept < width and at != shown[-1][0]:
                previous = at
                continue
            lines[-1].append([round(at - shown[0][0]), value["c"]])
            kept = previous = at
        latest = last[1] if fresh and last else {}
        newest = now if live else last[0] if last else now
        return {
            "live": live,
            "then": then is not None,
            "now": latest.get("c"),
            "start": before[-1] if before else None,
            "highest": max((value["c"] for _, value in shown), default=None),
            "lines": lines,
            # By the seconds before the newest moment, so a screen can place them without knowing the clock.
            "load": [[round(at - newest, 1), value["load"]] for at, value in shown if "load" in value and newest - at <= LOAD_S],
            "load_highest": max((value["load"] for _, value in shown if "load" in value), default=None),
            "gauges": {key: value for key, value in latest.items() if key != "c"},
        }


def end_with_this(process: subprocess.Popen[str]) -> Any | None:
    """Windows ends ``process`` when this one ends, however it ends: the job that holds it closes with its last
    handle, which is the returned one."""
    if sys.platform != "win32":
        return None

    class Limits(ctypes.Structure):  # JOBOBJECT_EXTENDED_LIMIT_INFORMATION
        _fields_ = [
            ("times", ctypes.c_int64 * 2), ("flags", ctypes.c_uint32), ("sizes", ctypes.c_size_t * 2), ("count", ctypes.c_uint32),
            ("affinity", ctypes.c_size_t), ("classes", ctypes.c_uint32 * 2), ("io", ctypes.c_uint64 * 6), ("memory", ctypes.c_size_t * 4),
        ]  # fmt: skip

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateJobObjectW.restype = ctypes.c_void_p
    kernel.SetInformationJobObject.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p, ctypes.c_uint32]
    kernel.AssignProcessToJobObject.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
    job = kernel.CreateJobObjectW(None, None)
    limits = Limits(flags=0x2000)  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
    told = kernel.SetInformationJobObject(job, 9, ctypes.byref(limits), ctypes.sizeof(limits))
    if not told or not kernel.AssignProcessToJobObject(job, int(process._handle)):  # type: ignore[attr-defined]
        raise OSError("the query cannot be tied to this process")
    return Job(kernel, job)


class Job:
    def __init__(self, kernel: Any, handle: int) -> None:
        self._close = kernel.CloseHandle
        self._close.argtypes = [ctypes.c_void_p]
        self._handle = handle

    def __del__(self) -> None:
        self._close(self._handle)


class Reader(threading.Thread):
    """Keeps one query running while a test runs or is waited for, and reconnects after a pause; a failed reading only
    leaves the values unknown. Nothing is asked of that computer while the test is ``over``, until the next one begins."""

    def __init__(self, gauges: Gauges, host: str, over: Callable[[], bool]) -> None:
        super().__init__(daemon=True)
        self.gauges, self.command, self.over = gauges, ssh_command(host), over
        self._stop_asked = threading.Event()
        self._wanted = threading.Event()  # set by _watch, and by stop() to let the thread end
        self._lock = threading.Lock()  # a query is either not begun after stop(), or there for stop() to end
        self._query: subprocess.Popen[str] | None = None
        self._job: Job | None = None

    def _begin(self) -> subprocess.Popen[str] | None:
        with self._lock:
            if self._stop_asked.is_set() or not self._wanted.is_set():
                return None
            self._query = subprocess.Popen(
                self.command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )  # fmt: skip
            try:
                self._job = end_with_this(self._query)
            except OSError:
                self._query.kill()
                raise
            return self._query

    def run(self) -> None:
        threading.Thread(target=self._watch, daemon=True).start()
        while not self._stop_asked.is_set():
            self._wanted.wait()
            lines = Lines()
            try:
                if (begun := self._begin()) is None:
                    continue
                with begun as query:
                    for line in query.stdout or ():
                        now = time.time()
                        if (reading := lines.read(line, now)) is not None:
                            self.gauges.add(reading, now)
            except OSError:
                pass
            self._stop_asked.wait(RETRY_S)

    def _watch(self) -> None:
        while not self._stop_asked.is_set():
            over = self.over()
            with self._lock:
                if self._stop_asked.is_set():
                    return
                self.gauges.live = not over
                if not over:
                    self._wanted.set()
                elif self._wanted.is_set():
                    self._wanted.clear()
                    if self._query:
                        self._query.terminate()
            self._stop_asked.wait(1)

    def stop(self) -> None:
        self._stop_asked.set()
        with self._lock:
            self.gauges.live = False
            self._wanted.set()
            if self._query:
                self._query.terminate()
        if self.is_alive():
            self.join()
