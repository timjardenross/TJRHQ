"""Host safeguards the runner applies to a local model before the first case and between cases. Read-only; no way to switch them off.

Resource pressure pauses a run (and stops it if it does not clear). A scheduled brief window, an inactive scheduler or a reading that
cannot be taken stops it. Before the first case anything wrong refuses the run.
"""
import os
import subprocess
import time
from dataclasses import dataclass
from datetime import datetime, timedelta
from datetime import time as clock_time
from pathlib import Path
from zoneinfo import ZoneInfo

SCHEDULER_UNIT = "intelligence-scheduler.service"
ZONE = ZoneInfo("Australia/Melbourne")
# Local wall-clock windows around intelligence/scheduler.py's jobs: collection, agent and morning brief (07:00 to 09:00 delivery) with its
# deadman; midday check; agent; evening brief. Add windows with --block if the host's schedule differs.
BRIEF_WINDOWS = (("05:30", "10:30"), ("12:00", "13:15"), ("14:45", "15:45"), ("17:30", "18:45"))


@dataclass
class Thresholds:
    min_available_mb_start: int = 8192
    min_available_mb_running: int = 2048       # the model is loaded by then
    max_swap_used_fraction: float = 0.5
    max_swap_growth_mb: int = 512              # since the run started
    max_psi_some_avg60: tuple = (("cpu", 40.0), ("memory", 5.0), ("io", 20.0))
    max_load_per_cpu: float = 1.0


def read_host():
    """Current readings. Raises when any of them cannot be taken."""
    mem = {line.split(":")[0]: int(line.split()[1]) // 1024 for line in Path("/proc/meminfo").read_text().splitlines()}
    psi = {}
    for name in ("cpu", "memory", "io"):
        some = Path("/proc/pressure/" + name).read_text().split("\n")[0].split()
        psi[name] = float(dict(part.split("=") for part in some[1:])["avg60"])
    state = subprocess.run(["systemctl", "is-active", SCHEDULER_UNIT], capture_output=True, text=True, timeout=10, check=False)
    return {"available_mb": mem["MemAvailable"], "swap_total_mb": mem["SwapTotal"], "swap_used_mb": mem["SwapTotal"] - mem["SwapFree"],
            "psi": psi, "load1": os.getloadavg()[0], "cpus": os.cpu_count() or 1, "scheduler": state.stdout.strip()}


def window_hit(now, horizon_s, windows):
    """The first window that [now, now + horizon] touches, else None. A call must not run into a window."""
    start = now.astimezone(ZONE)
    end = start + timedelta(seconds=horizon_s)
    for day in range(-1, (end.date() - start.date()).days + 2):
        date = start.date() + timedelta(days=day)
        for opens, closes in windows:
            a, b = (datetime.combine(date, clock_time.fromisoformat(t), ZONE) for t in (opens, closes))
            if b <= a:
                b += timedelta(days=1)
            if start < b and end >= a:
                return f"{opens}-{closes}"
    return None


def parse_window(text):
    opens, closes = text.split("-")
    for value in (opens, closes):
        clock_time.fromisoformat(value)
    return opens, closes


class Guard:
    def __init__(self, thresholds=None, windows=BRIEF_WINDOWS, *, read=None, now=None, sleep=time.sleep, pause_s=30, max_pause_s=900):
        self.limits, self.windows = thresholds or Thresholds(), tuple(windows)
        self.read, self.now = read, now or (lambda: datetime.now(ZONE))
        self.sleep, self.pause_s, self.max_pause_s = sleep, pause_s, max_pause_s
        self.swap_at_start = None

    def problems(self, horizon_s, *, starting):
        """(reasons that stop a run, reasons that may clear by waiting)."""
        try:
            host = (self.read or read_host)()
            limit, stop, wait = self.limits, [], []
            if host["scheduler"] != "active":
                stop.append(f"{SCHEDULER_UNIT} is {host['scheduler'] or 'in an unknown state'}")
            if hit := window_hit(self.now(), horizon_s, self.windows):
                stop.append(f"a call could run into the scheduled window {hit} {ZONE.key}")
            floor = limit.min_available_mb_start if starting else limit.min_available_mb_running
            if host["available_mb"] < floor:
                wait.append(f"available memory {host['available_mb']} MB is under {floor} MB")
            used, total = host["swap_used_mb"], host["swap_total_mb"]
            if total and used / total > limit.max_swap_used_fraction:
                wait.append(f"swap in use {used} of {total} MB is over {limit.max_swap_used_fraction:.0%}")
            if self.swap_at_start is None:
                self.swap_at_start = used
            elif used - self.swap_at_start > limit.max_swap_growth_mb:
                wait.append(f"swap grew {used - self.swap_at_start} MB during the run")
            for name, most in limit.max_psi_some_avg60:
                if host["psi"][name] > most:
                    wait.append(f"{name} pressure {host['psi'][name]} is over {most}")
            if host["load1"] > limit.max_load_per_cpu * host["cpus"]:
                wait.append(f"load {host['load1']:.1f} is over {limit.max_load_per_cpu * host['cpus']:.1f}")
        except Exception as error:  # noqa: BLE001 - fail closed: what cannot be read cannot be shown to be safe
            return [f"host readings unavailable ({type(error).__name__})"], []
        return stop, wait

    def check(self, horizon_s, *, starting, record):
        """None to go on, else why not. ``record(action, reasons)`` is told of every pause, refusal and stop."""
        waited = 0
        while True:
            stop, wait = self.problems(horizon_s, starting=starting)
            if not stop and not wait:
                return None
            if starting or stop or waited >= self.max_pause_s:
                reasons = stop + wait
                record("refused" if starting else "stopped", reasons)
                return "; ".join(reasons)
            record("paused", wait)
            self.sleep(self.pause_s)
            waited += self.pause_s
