"""Slot 1 status and bounded, pre-ModemManager initialization for the external SIM."""
import json
import os
import sqlite3
from pathlib import Path
import re
import subprocess
import time

QMI = "/dev/wwan0qmi0"
OFF = "/etc/ufi-manager/sim-radio-off"
ATTEMPT = Path("/run/ufi-slot1-attempt")
SETTINGS = Path("/var/lib/ufi-manager/ufi.db")
HISTORY = Path("/var/lib/ufi-manager/sim-startup.log")


def slot_state(text: str, slot: int = 1) -> str:
    """Parse only the requested slot. Never return card identifiers or PIN counters."""
    blocks = re.split(r"(?m)^\s*Slot\s+\[(\d+)\]:\s*$", text)
    for number, body in zip(blocks[1::2], blocks[2::2]):
        if int(number) != slot:
            continue
        card = re.search(r"Card state:\s*'([^']+)'", body)
        if not card:
            break
        state = card[1].lower()
        if state == "present":
            apps = re.findall(r"Application state:\s*'([^']+)'", body.lower(), re.I)
            if any("pin" in s or "puk" in s or "blocked" in s for s in apps):
                return "locked"
            return "ready" if "ready" in apps else "initializing"
        if state == "absent":
            return "absent"
        for reason in ("power-down", "no-atr-received", "possibly-removed"):
            if state == "error: " + reason or state.startswith("error: " + reason + " ("):
                return reason
        return "error"
    return "unknown"


def qmi(option):
    try:
        p = subprocess.run(["qmicli", "-d", QMI, "-p", option], timeout=7, capture_output=True,
                           encoding="utf-8", errors="replace", env={**os.environ, "LC_ALL": "C"})
        return p.returncode, p.stdout
    except subprocess.TimeoutExpired:
        return 124, ""
    except OSError:
        return 127, ""


def claim_attempt():
    """Only one automated electrical intervention per boot, shared with the web worker."""
    try:
        ATTEMPT.touch(mode=0o600, exist_ok=False)
        return True
    except OSError:
        return False


def inhibited():
    if os.path.exists(OFF):
        return True
    if not SETTINGS.exists():
        return False
    try:
        db = sqlite3.connect(SETTINGS.as_uri() + "?mode=ro", uri=True, timeout=1)
        try:
            rows = db.execute("SELECT value FROM settings WHERE key IN ('airplane_mode','sim_radio_disabled')")
            return any(json.loads(row[0]) for row in rows)
        finally:
            db.close()
    except (sqlite3.Error, ValueError):
        return True


def radio_mode(text):
    match = re.search(r"(?m)^\s*Mode:\s*'([^']+)'", text)
    return match[1] if match else "unknown"


def initialize():
    """Only before MM starts. An absent, locked, starting or unknown card is never cycled."""
    if inhibited():
        return "off", ["off"]
    trace = []
    for _ in range(48):
        if os.path.exists(QMI):
            break
        time.sleep(0.25)
    else:
        return "no-port", ["no-port"]
    if os.path.exists(OFF):
        return "off", ["off"]
    rc, mode = qmi("--dms-get-operating-mode")
    # This firmware can boot into DMS 5 (shutting-down) indefinitely. A
    # successful GET then only confirms transport, not radio readiness.
    def mode_label():
        name = radio_mode(mode)
        return name if name in ("online", "low-power", "shutting-down", "offline") else "unknown"

    trace.append(f"dms={mode_label()}/{rc}")
    if rc or mode_label() == "shutting-down":
        time.sleep(1.5)
        rc, mode = qmi("--dms-get-operating-mode")
        trace.append(f"dms={mode_label()}/{rc}")
    if rc == 0 and mode_label() in ("low-power", "shutting-down") and not inhibited():
        set_rc, _ = qmi("--dms-set-operating-mode=online")
        trace.append(f"wake={set_rc}")
        for _ in range(2):
            time.sleep(1)
            rc, mode = qmi("--dms-get-operating-mode")
            trace.append(f"dms={mode_label()}/{rc}")
            if not rc and mode_label() == "online":
                break
    if rc or mode_label() != "online":
        return "unknown", trace

    def read():
        rc, output = qmi("--uim-get-card-status")
        state = slot_state(output) if rc == 0 else "unknown"
        trace.append(f"slot1={state}/{rc}")
        return state

    previous = None
    for _ in range(4):
        time.sleep(2)
        state = read()
        if state in ("ready", "locked", "unknown", "error"):
            return state, trace
        stable = previous == state
        previous = state

    # A missing card is not evidence that a power cycle will help. Reserve one
    # retry per Linux boot for an explicit, stable, recoverable electrical fault.
    if not stable or state not in ("power-down", "no-atr-received", "possibly-removed"):
        return state, trace
    if inhibited():
        return "off", trace
    if not claim_attempt():
        return state, trace + ["retry-suppressed"]
    was_down = state == "power-down"
    if was_down:
        rc, _ = qmi("--uim-sim-power-on=1")
    else:
        # Even a timed-out request may have removed power. Always finish
        # the pair. Record what the modem actually reported in between.
        try:
            rc, _ = qmi("--uim-sim-power-off=1")
            trace.append(f"off={rc}")
            time.sleep(1.5)
            read()
            time.sleep(1.5)
        finally:
            rc, _ = qmi("--uim-sim-power-on=1")
    trace.append(f"on={rc}")
    for _ in range(3):
        time.sleep(2)
        state = read()
        if state in ("ready", "locked", "unknown", "absent"):
            break
    if state == "power-down" and not was_down:
        # The modem may ACK the ON but leave the slot off for minutes. Allow
        # the worker one delayed ON only after observing that exact failure.
        try:
            ATTEMPT.write_text(str(time.monotonic() + 120), encoding="ascii")
        except OSError:
            pass
    return state, trace


def wake_allowed():
    if not ATTEMPT.exists():
        return True
    try:
        deadline = float(ATTEMPT.read_text(encoding="ascii"))
        return 0 < deadline <= time.monotonic()
    except (ValueError, OSError):
        return False


def claim_wake():
    """Only under the shared flock. Never authorize a second OFF operation."""
    if not ATTEMPT.exists():
        return claim_attempt()
    if not wake_allowed():
        return False
    try:
        ATTEMPT.write_text("", encoding="ascii")
        return True
    except OSError:
        return False


def main():
    if os.path.exists(OFF):
        return 0
    started = time.monotonic()
    state, steps = initialize()
    line = (f"{time.strftime('%Y-%m-%dT%H:%M:%S%z')} uptime={time.monotonic():.1f} "
            f"elapsed={time.monotonic() - started:.1f} {' '.join(steps)} result={state}")
    print(line, flush=True)
    # journald lives in RAM. Retain at most 12 short, sanitized summaries across power loss.
    try:
        HISTORY.parent.mkdir(exist_ok=True, parents=True)
        old = HISTORY.read_text().splitlines() if HISTORY.exists() else []
        tmp = HISTORY.with_suffix(".tmp")
        with tmp.open("w", encoding="utf-8") as f:
            if hasattr(os, "fchmod"):
                os.fchmod(f.fileno(), 0o600)
            f.write("\n".join(old[-11:] + [line]) + "\n")
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, HISTORY)
    except (OSError, UnicodeError):
        print("sim-startup: could not store summary", flush=True)
    return 0 if state in ("ready", "off") else 2


if __name__ == "__main__":
    raise SystemExit(main())
