"""Flask Web Control Studio and REST/SSE API."""

import json
import os
import platform
import queue
import secrets
import sys
import threading
import time
from pathlib import Path
from typing import Any, Callable

from flask import Flask, Response, jsonify, request, send_from_directory
import paramiko

from qnx_box.core.build import BuildError, build_project
from qnx_box.core.compilers.mac_docker import MacDockerCompiler
from qnx_box.core.config import (
    ConfigError,
    discover_sdp,
    init_project,
    load_project,
    resolve_architecture,
)
from qnx_box.core.deployer import Deployer, DeployError
from qnx_box.core.orchestrator import RunError, run_project, test_project
from qnx_box.core.qemu_manager import QemuError, QemuManager
from qnx_box.core.target_agent import ensure_target_agent

# The Studio controls the project in the directory it was launched from;
# every core call is relative to the current directory (see README).
PROJECT_DIR = "."

_log_queue: "queue.Queue[str]" = queue.Queue()
_job_lock = threading.Lock()
_shell_lock = threading.RLock()
_shell_session: dict[str, Any] | None = None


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
        "ssh_ready": False,
        "qemu_pid": None,
        "qemu_arch": None,
        "uptime_sec": None,
        "idle_sec": None,
    }
    config = None
    try:
        config = load_project(PROJECT_DIR)
        payload["arch"] = resolve_architecture(config)
    except (ConfigError, OSError) as exc:
        payload["config_error"] = str(exc)
        config = None
    try:
        docker = config.get("docker", {}) if config else {}
        if platform.system() == "Darwin" and config and (
            (isinstance(docker, dict) and docker.get("container"))
            or os.environ.get("QNX_BOX_DOCKER_CONTAINER")
        ):
            compiler = MacDockerCompiler(config)
            info = compiler.inspect()
            payload["container_status"] = "running" if info["running"] else "stopped"
            if info["running"]:
                compiler.environment_script(compiler.workdir(PROJECT_DIR))
                payload["sdp_found"] = True
        else:
            discover_sdp(PROJECT_DIR, config)
            payload["sdp_found"] = True
    except (ConfigError, OSError) as exc:
        payload["sdp_error"] = str(exc)
    try:
        # Read-only: _read_state/is_pid_alive never mutate the state file,
        # unlike reuse_or_clear_state() which would clear it.
        manager = QemuManager(None)
        state = manager._read_state()
        pid = state.get("pid")
        if pid and manager.is_pid_alive(pid):
            payload["qemu_running"] = True
            payload["ssh_port"] = state.get("ssh_port")
            payload["qemu_pid"] = pid
            payload["qemu_arch"] = state.get("arch")
            payload["ssh_ready"] = bool(
                isinstance(state.get("ssh_port"), int)
                and manager.is_ssh_ready(state["ssh_port"])
            )
            now = time.time()
            started_at = state.get("started_at")
            last_activity = state.get("last_activity")
            payload["uptime_sec"] = (
                max(0, int(now - started_at))
                if isinstance(started_at, (int, float))
                else None
            )
            payload["idle_sec"] = (
                max(0, int(now - last_activity))
                if isinstance(last_activity, (int, float))
                else None
            )
    except Exception:
        pass
    return payload


def _close_shell_session() -> bool:
    """Close the active browser shell and its SSH resources, if any."""
    global _shell_session
    with _shell_lock:
        session = _shell_session
        if session is None:
            return False
        try:
            session["deployer"].close()
            _log_queue.put("[studio] shell session closed")
        except (OSError, paramiko.SSHException) as exc:
            raise DeployError(f"Could not close the Studio shell: {exc}") from exc
        finally:
            _shell_session = None
        return True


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

    @app.post("/api/stop")
    def stop():
        def _do_stop() -> dict[str, Any]:
            _close_shell_session()
            stopped = QemuManager(None).stop_vm()
            return {"success": True, "stopped": stopped}

        return _run_job("stop", _do_stop)

    @app.get("/api/project")
    def project():
        try:
            return jsonify(load_project(PROJECT_DIR))
        except (ConfigError, OSError) as exc:
            return jsonify({"success": False, "error": str(exc)}), 400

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
        if mode == "test":
            return _run_job("test", lambda: test_project(PROJECT_DIR))
        if mode != "run":
            return (
                jsonify(
                    {
                        "success": False,
                        "error": "mode must be 'run' or 'test'",
                    }
                ),
                400,
            )
        return _run_job(
            "run",
            lambda: run_project(PROJECT_DIR, interactive=False),
        )

    @app.post("/api/test")
    def test():
        return _run_job("test", lambda: test_project(PROJECT_DIR))

    @app.post("/api/shell")
    def shell_open():
        global _shell_session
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
        manager = None
        deployer = None
        try:
            with _shell_lock:
                if _shell_session is not None:
                    return (
                        jsonify(
                            {
                                "success": False,
                                "error": "A shell session is already open",
                            }
                        ),
                        409,
                    )

            manager = QemuManager(PROJECT_DIR)
            vm = manager.ensure_vm()
            deployer = Deployer(ssh_port=int(vm["ssh_port"]))
            deployer.connect()
            if deployer.client is None:
                raise DeployError("Not connected to the QNX target")
            channel = deployer.client.invoke_shell(term="xterm")
            session_id = secrets.token_urlsafe(24)
            with _shell_lock:
                _shell_session = {
                    "id": session_id,
                    "channel": channel,
                    "deployer": deployer,
                    "manager": manager,
                    "token": str(vm.get("token", "")),
                }
            _log_queue.put("[studio] shell session opened")
            return jsonify({"success": True, "session_id": session_id})
        except (
            ConfigError,
            DeployError,
            QemuError,
            OSError,
            paramiko.SSHException,
        ) as exc:
            if deployer is not None:
                deployer.close()
            _log_queue.put(f"[studio] shell failed: {exc}")
            return jsonify({"success": False, "error": str(exc)}), 400
        finally:
            _job_lock.release()

    @app.get("/api/shell/<session_id>/output")
    def shell_output(session_id: str):
        with _shell_lock:
            session = _shell_session
            if session is None or session["id"] != session_id:
                return jsonify({"success": False, "error": "Shell session not found"}), 404
            channel = session["channel"]
            try:
                chunks = []
                remaining = 65536
                while remaining and channel.recv_ready():
                    chunk = channel.recv(min(32768, remaining))
                    if not chunk:
                        break
                    chunks.append(chunk)
                    remaining -= len(chunk)
                output = b"".join(chunks).decode("utf-8", errors="replace")
                active = not channel.closed and not channel.exit_status_ready()
                if active:
                    session["manager"].touch_activity(session["token"])
                if not active:
                    _close_shell_session()
                return jsonify({"success": True, "output": output, "active": active})
            except (EOFError, OSError, paramiko.SSHException) as exc:
                try:
                    _close_shell_session()
                except DeployError as close_error:
                    exc = RuntimeError(f"{exc}; {close_error}")
                return jsonify({"success": False, "error": str(exc)}), 400

    @app.post("/api/shell/<session_id>/input")
    def shell_input(session_id: str):
        body = request.get_json(silent=True) or {}
        data = body.get("data")
        if not isinstance(data, str) or len(data) > 4096:
            return (
                jsonify(
                    {
                        "success": False,
                        "error": "data must be text no longer than 4096 characters",
                    }
                ),
                400,
            )
        with _shell_lock:
            session = _shell_session
            if session is None or session["id"] != session_id:
                return jsonify({"success": False, "error": "Shell session not found"}), 404
            try:
                session["channel"].sendall(data.encode("utf-8"))
                session["manager"].touch_activity(session["token"])
                return jsonify({"success": True})
            except (EOFError, OSError, paramiko.SSHException) as exc:
                try:
                    _close_shell_session()
                except DeployError as close_error:
                    exc = RuntimeError(f"{exc}; {close_error}")
                return jsonify({"success": False, "error": str(exc)}), 400

    @app.post("/api/shell/<session_id>/close")
    def shell_close(session_id: str):
        with _shell_lock:
            if _shell_session is None or _shell_session["id"] != session_id:
                return jsonify({"success": False, "error": "Shell session not found"}), 404
            try:
                _close_shell_session()
            except (DeployError, OSError, paramiko.SSHException) as exc:
                return jsonify({"success": False, "error": str(exc)}), 400
            return jsonify({"success": True})

    @app.get("/api/stats")
    def stats():
        def _read_stats() -> dict[str, Any]:
            config = load_project(PROJECT_DIR)
            manager = QemuManager(PROJECT_DIR, config=config)
            manager.check_running_configuration()
            manager.require_built_configuration()
            architecture = resolve_architecture(config)
            sdp_path = (
                None if platform.system() == "Darwin"
                else discover_sdp(PROJECT_DIR, config)
            )
            agent_path = ensure_target_agent(
                PROJECT_DIR,
                architecture,
                sdp_path,
            )

            vm = manager.ensure_vm()
            deployer = Deployer(ssh_port=int(vm["ssh_port"]))
            try:
                deployer.connect()
                remote_agent = deployer.deploy_agent(agent_path)
                execution = deployer.execute(
                    remote_agent,
                    args=("--stats",),
                    timeout_sec=15,
                    on_activity=lambda: manager.touch_activity(
                        str(vm.get("token", ""))
                    ),
                )
                if int(execution["exit_code"]) != 0:
                    detail = str(execution.get("stderr", "")).strip()
                    raise RunError(
                        "qnx-agent --stats failed"
                        + (f": {detail}" if detail else "")
                    )
                try:
                    snapshot = json.loads(str(execution["stdout"]))
                except (KeyError, json.JSONDecodeError) as exc:
                    raise RunError(
                        f"Could not parse qnx-agent stats output: {exc}"
                    ) from exc
                if (
                    not isinstance(snapshot, dict)
                    or not isinstance(snapshot.get("processes"), list)
                    or not isinstance(snapshot.get("process_count"), int)
                ):
                    raise RunError("qnx-agent returned an invalid stats document")
                return {"success": True, **snapshot}
            finally:
                deployer.close()

        return _run_job("stats", _read_stats)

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
