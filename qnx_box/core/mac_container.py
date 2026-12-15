"""Cooperative ownership of an existing Docker container on macOS."""

import json
import os
import re
import uuid
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

from qnx_box.core.compilers.mac_docker import MacDockerCompiler
from qnx_box.core.config import ConfigError


def _process_alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


@contextmanager
def _locked_state(container_id: str) -> Iterator[tuple[Path, dict[str, Any]]]:
    import fcntl

    if not re.fullmatch(r"[a-f0-9]{64}", container_id):
        raise ConfigError("Docker returned an invalid container ID")
    directory = Path.home() / ".qnx-box" / "containers"
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"{container_id}.json"
    with (directory / f"{container_id}.lock").open("a+") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        try:
            if path.exists():
                try:
                    state = json.loads(path.read_text(encoding="utf-8"))
                except (OSError, json.JSONDecodeError) as exc:
                    raise ConfigError(f"Could not read container ownership state: {exc}") from exc
                if not isinstance(state, dict) or not isinstance(state.get("leases"), dict):
                    raise ConfigError(f"Invalid container ownership state: {path}")
            else:
                state = {"leases": {}}
            yield path, state
        finally:
            fcntl.flock(lock, fcntl.LOCK_UN)


def _save(path: Path, state: dict[str, Any]) -> None:
    temporary = path.with_suffix(f".{uuid.uuid4().hex}.tmp")
    try:
        temporary.write_text(json.dumps(state), encoding="utf-8")
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def _prune(state: dict[str, Any]) -> None:
    state["leases"] = {
        key: pid for key, pid in state["leases"].items()
        if isinstance(pid, int) and not isinstance(pid, bool) and _process_alive(pid)
    }


class ContainerLease:
    """Keep the container available until this operation or its VM finishes."""

    def __init__(self, compiler: MacDockerCompiler) -> None:
        self.compiler = compiler
        self.container_id = ""
        self.token = uuid.uuid4().hex
        self.started_by_qnx_box = False

    def __enter__(self) -> "ContainerLease":
        initial = self.compiler.inspect()
        container_id = initial["id"]
        if not isinstance(container_id, str):
            raise ConfigError("Docker returned an invalid container ID")
        self.container_id = container_id
        self.compiler.container = container_id
        with _locked_state(container_id) as (path, state):
            info = self.compiler.inspect()
            if info["id"] != container_id:
                raise ConfigError("Docker container changed while starting")
            _prune(state)
            started = False
            if not info["running"]:
                if state["leases"]:
                    raise ConfigError("QNX container stopped while another operation was using it")
                if info.get("auto_remove"):
                    raise ConfigError("Refusing to start an auto-remove QNX container")
                self.compiler._docker("start", container_id)
                info = self.compiler.inspect()
                if not info["running"] or info["id"] != container_id:
                    raise ConfigError("QNX container failed to remain running")
                started = True
                state = {"leases": {}, "owned": True, "started_at": info["started_at"]}
            elif state.get("started_at") != info["started_at"]:
                state = {"leases": {}, "owned": False, "started_at": info["started_at"]}
            state["leases"][self.token] = os.getpid()
            self.started_by_qnx_box = bool(state.get("owned"))
            try:
                _save(path, state)
            except OSError as exc:
                if started:
                    try:
                        self.compiler._docker("stop", container_id)
                    except ConfigError as cleanup_error:
                        raise ConfigError(
                            f"Could not save container ownership: {exc}; "
                            f"could not stop the container: {cleanup_error}"
                        ) from exc
                raise ConfigError(f"Could not save container ownership: {exc}") from exc
        return self

    def retain_for_vm(self, token: str) -> dict[str, Any]:
        with _locked_state(self.container_id) as (path, state):
            info = self.compiler.inspect()
            if not info["running"] or state.get("started_at") != info["started_at"]:
                raise ConfigError("QNX container changed while the VM was starting")
            state["vm_token"] = token
            _save(path, state)
        return {
            "id": self.container_id,
            "started_at": info["started_at"],
            "owned": self.started_by_qnx_box,
        }

    def __exit__(self, exc_type: Any, exc: Any, traceback: Any) -> None:
        try:
            with _locked_state(self.container_id) as (path, state):
                _prune(state)
                state["leases"].pop(self.token, None)
                _finish(self.compiler, path, state)
        except (ConfigError, OSError) as cleanup_error:
            if exc is not None:
                raise ConfigError(
                    f"{exc}; container cleanup also failed: {cleanup_error}"
                ) from cleanup_error
            raise ConfigError(f"Container cleanup failed: {cleanup_error}") from cleanup_error


def _finish(compiler: MacDockerCompiler, path: Path, state: dict[str, Any]) -> None:
    if state["leases"] or state.get("vm_token"):
        _save(path, state)
        return
    info = compiler.inspect()
    if state.get("owned") and info["running"] and info["started_at"] == state.get("started_at"):
        if info.get("auto_remove"):
            raise ConfigError("Refusing to stop an auto-remove QNX container")
        compiler._docker("stop", info["id"])
        if compiler.inspect()["running"]:
            raise ConfigError("QNX container is still running after Docker stop")
        print(f"Stopped QNX-Box-managed container {info['id'][:12]}.")
    elif info["running"]:
        print(f"Container {info['id'][:12]} remains running; QNX-Box did not start it.")
    path.unlink(missing_ok=True)


def release_vm_container(container: dict[str, Any], token: str) -> None:
    container_id = container.get("id")
    if not isinstance(container_id, str):
        raise ConfigError("VM state has an invalid container ID")
    compiler = MacDockerCompiler({"docker": {"container": container_id}})
    compiler.container = container_id
    with _locked_state(container_id) as (path, state):
        if state.get("vm_token") != token:
            return
        state.pop("vm_token", None)
        _prune(state)
        _finish(compiler, path, state)
