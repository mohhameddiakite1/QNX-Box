"""Idle shutdown watchdog for detached QEMU VMs."""

import json
import math
import sys
import time
from pathlib import Path
from typing import Any

from qnx_box.core.qemu_manager import QemuError, QemuManager


def _read_matching_state(path: Path, token: str) -> dict[str, Any] | None:
    try:
        state = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    if not isinstance(state, dict) or state.get("token") != token:
        return None
    return state


def _log(path: Path, message: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as stream:
        stream.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} {message}\n")


def run_watchdog(
    state_path: str | Path,
    token: str,
    poll_interval_sec: float = 10.0,
    warning_grace_sec: float = 60.0,
) -> None:
    """Wait for inactivity, warn, then stop only the same still-idle VM."""
    path = Path(state_path)
    while True:
        state = _read_matching_state(path, token)
        if state is None:
            return

        timeout_min = state.get("idle_timeout_min", 20)
        last_activity = state.get("last_activity")
        log_value = state.get("watchdog_log")
        log_path = (
            Path(log_value)
            if isinstance(log_value, str)
            else path.parent / "logs" / "vm-watchdog.log"
        )
        if (
            not isinstance(timeout_min, (int, float))
            or not math.isfinite(timeout_min)
            or timeout_min <= 0
            or not isinstance(last_activity, (int, float))
            or not math.isfinite(last_activity)
        ):
            return

        remaining = timeout_min * 60 - (time.time() - last_activity)
        if remaining > 0:
            time.sleep(min(poll_interval_sec, remaining))
            continue

        _log(
            log_path,
            f"WARNING: QEMU PID {state.get('pid')} has been idle for "
            f"{timeout_min:g} minutes; stopping in {warning_grace_sec:g} seconds "
            "unless QNX-Box activity resumes.",
        )
        grace_deadline = time.monotonic() + warning_grace_sec
        while time.monotonic() < grace_deadline:
            time.sleep(min(poll_interval_sec, grace_deadline - time.monotonic()))
            refreshed = _read_matching_state(path, token)
            if refreshed is None:
                return
            activity = refreshed.get("last_activity")
            if isinstance(activity, (int, float)) and (
                math.isfinite(activity)
                and time.time() - activity < timeout_min * 60
            ):
                break
        else:
            refreshed = _read_matching_state(path, token)
            if refreshed is None:
                return
            activity = refreshed.get("last_activity")
            if (
                isinstance(activity, (int, float))
                and math.isfinite(activity)
                and time.time() - activity >= timeout_min * 60
            ):
                try:
                    stopped = QemuManager.stop_state_vm(path, token)
                except QemuError as exc:
                    _log(log_path, f"ERROR: Idle QEMU shutdown failed: {exc}")
                    return
                if stopped:
                    _log(log_path, f"Stopped idle QEMU PID {refreshed.get('pid')}.")
                return


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if len(args) != 2:
        print(
            "usage: python -m qnx_box.core.vm_watchdog STATE_PATH TOKEN",
            file=sys.stderr,
        )
        return 2
    run_watchdog(args[0], args[1])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
