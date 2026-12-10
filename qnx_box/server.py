"""Flask Web Control Studio and REST/SSE API."""

import platform
import queue
import sys
import threading
import time
from pathlib import Path
from typing import Any, Callable

from flask import Flask, Response, jsonify, request, send_from_directory

from qnx_box.core.build import BuildError, build_project
from qnx_box.core.config import (
    ConfigError,
    discover_sdp,
    init_project,
    load_project,
    resolve_architecture,
)
from qnx_box.core.orchestrator import RunError, run_project, test_project

# The Studio controls the project in the directory it was launched from;
# every core call is relative to the current directory (see README).
PROJECT_DIR = "."

_log_queue: "queue.Queue[str]" = queue.Queue()
_job_lock = threading.Lock()


class _TeeStream:
    """Mirror completed stdout lines into the Studio log queue.

    The core reports progress with print(); while a Studio job runs, those
    blocks are pushed to /api/logs/stream so the page shows them as they are
    produced. Output still goes to the real stdout unchanged.
    """

    def __init__(self, real: Any) -> None:
        self._real = real
        self._buffer = ""

    def write(self, data: str) -> int:
        written = self._real.write(data)
        self._buffer += data
        while "\n" in self._buffer:
            line, self._buffer = self._buffer.split("\n", 1)
            if line.strip():
                _log_queue.put(line)
        return written

    def flush(self) -> None:
        if self._buffer.strip():
            _log_queue.put(self._buffer)
        self._buffer = ""
        return self._real.flush()

    def __getattr__(self, name: str) -> Any:
        return getattr(self._real, name)


def _push_block(text: Any) -> None:
    """Push a block of text (e.g. a run result's stdout) to the log queue."""
    if not text:
        return
    for line in str(text).splitlines():
        _log_queue.put(line)


def _run_job(name: str, operation: Callable[[], dict[str, Any]]):
    """Run one core operation under the global job lock.

    QemuManager shares a single global state file and one warm VM, and the
    project's .qnx-box/build directory is shared too, so Studio jobs are
    serialized: a concurrent call gets a clean 409 instead of corrupting
    shared state.
    """
    if not _job_lock.acquire(blocking=False):
        return (
            jsonify(
                {
                    "success": False,
                    "error": "Another qnx-box job is already running",
                }
            ),
            409,
        )
    try:
        _log_queue.put(f"[studio] {name} started")
        started = time.monotonic()
        try:
            result = operation()
        except (ConfigError, BuildError, RunError, OSError, RuntimeError) as exc:
            _log_queue.put(f"[studio] {name} failed: {exc}")
            return jsonify({"success": False, "error": str(exc)}), 400
        elapsed_ms = int((time.monotonic() - started) * 1000)
        if isinstance(result, dict):
            _push_block(result.get("stdout"))
            _push_block(result.get("stderr"))
            result = {**result, "duration_ms": elapsed_ms}
        _log_queue.put(
            f"[studio] {name} finished: success={result.get('success', True)}"
            f" ({elapsed_ms} ms)"
        )
        return jsonify(result)
    finally:
        _job_lock.release()


def _real_status() -> dict[str, Any]:
    """Best-effort live status: SDP discovery and warm-VM state, read-only."""
    payload: dict[str, Any] = {
        "host_os": platform.system() or "Unknown",
        "arch": "x86_64",
        "sdp_found": False,
        "qemu_running": False,
        "ssh_port": None,
    }
    config = None
    try:
        config = load_project(PROJECT_DIR)
        payload["arch"] = resolve_architecture(config)
    except Exception:
        config = None
    try:
        discover_sdp(PROJECT_DIR, config)
        payload["sdp_found"] = True
    except Exception:
        pass
    try:
        # Read-only: _read_state/is_pid_alive never mutate the state file,
        # unlike reuse_or_clear_state() which would clear it.
        from qnx_box.core.qemu_manager import QemuManager

        manager = QemuManager(PROJECT_DIR)
        state = manager._read_state()
        pid = state.get("pid")
        if pid and manager.is_pid_alive(pid):
            payload["qemu_running"] = True
            payload["ssh_port"] = state.get("ssh_port")
    except Exception:
        pass
    return payload


def create_app() -> Flask:
    if not isinstance(sys.stdout, _TeeStream):
        sys.stdout = _TeeStream(sys.stdout)

    app = Flask(__name__, static_folder=None)
    studio_dir = Path(__file__).resolve().parents[1] / "studio-ui"

    @app.get("/")
    def index():
        return send_from_directory(studio_dir, "index.html")

    @app.get("/studio/<path:filename>")
    def studio_asset(filename: str):
        return send_from_directory(studio_dir, filename)

    @app.get("/api/status")
    def status():
        return jsonify(_real_status())

    @app.get("/api/project")
    def project():
        return jsonify(load_project())

    @app.post("/api/init")
    def init():
        def _do_init() -> dict[str, Any]:
            result = init_project(PROJECT_DIR)
            return {"success": True, **result}

        return _run_job("init", _do_init)

    @app.post("/api/build")
    def build():
        body = request.get_json(silent=True) or {}
        arch = body.get("arch") or None
        return _run_job("build", lambda: build_project(PROJECT_DIR, arch=arch))

    @app.post("/api/run")
    def run():
        body = request.get_json(silent=True) or {}
        mode = body.get("mode", "run")
        ci = bool(body.get("ci", False))
        if mode == "test":
            return _run_job("test", lambda: test_project(PROJECT_DIR, ci=ci))
        return _run_job("run", lambda: run_project(PROJECT_DIR, ci=ci))

    @app.post("/api/test")
    def test():
        body = request.get_json(silent=True) or {}
        ci = bool(body.get("ci", False))
        return _run_job("test", lambda: test_project(PROJECT_DIR, ci=ci))

    @app.get("/api/stats")
    def stats():
        return jsonify({"processes": []})

    @app.post("/api/export-ci")
    def export_ci():
        from qnx_box.core.ci_generator import export_ci as generate_export
        from qnx_box.core.config import ConfigError

        body = request.get_json(silent=True) or {}
        write_file = body.get("write_file", True)
        try:
            result = generate_export(".", write_file=bool(write_file))
            return jsonify(result)
        except (ConfigError, OSError) as exc:
            return jsonify({"yaml": "", "path": ".github/workflows/qnx-ci.yml", "written": False, "error": str(exc)}), 400

    @app.get("/api/logs/stream")
    def logs():
        def generate():
            yield "retry: 3000\n\n"
            while True:
                try:
                    line = _log_queue.get(timeout=15)
                except queue.Empty:
                    yield ": ping\n\n"
                    continue
                for chunk in str(line).splitlines() or [""]:
                    yield f"data: {chunk}\n\n"

        return Response(
            generate(),
            mimetype="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    return app
