"""Headless build, VM, deployment, and target execution orchestration."""

import json
import shlex
from pathlib import Path
from typing import Any

from qnx_box.core.build import BuildError, build_project
from qnx_box.core.config import ConfigError, load_project
from qnx_box.core.deployer import DeployError, Deployer
from qnx_box.core.qemu_manager import QemuError, QemuManager


class RunError(RuntimeError):
    """Raised when the target workflow cannot be prepared or executed."""


def _parse_command(command: str) -> tuple[str, list[str]]:
    """Split a configured remote command into a binary and arguments."""
    try:
        parts = shlex.split(command)
    except ValueError as exc:
        raise RunError(f"Invalid run command: {exc}") from exc
    if not parts:
        raise RunError("Run command is empty")
    return parts[0], parts[1:]


def _read_telemetry(path: Path) -> dict[str, Any] | None:
    if not path.is_file():
        return None
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
        return value if isinstance(value, dict) else None
    except (OSError, json.JSONDecodeError) as exc:
        raise RunError(f"Could not parse target telemetry: {exc}") from exc


def _execute_project(
    project_dir: str | Path,
    ci: bool,
    command_key: str,
) -> dict[str, Any]:
    project_path = Path(project_dir).resolve()
    try:
        config = load_project(project_path)
    except ConfigError as exc:
        raise RunError(str(exc)) from exc

    build_result = build_project(project_path)
    manager = QemuManager(project_path)
    vm_state: dict[str, Any] | None = None
    deployer: Deployer | None = None

    try:
        vm_state = manager.ensure_vm()
        deployer = Deployer(
            ssh_port=int(vm_state["ssh_port"]),
        )
        deployer.connect()

        agent_candidates = (
            project_path / "target-agent" / "bin" / "qnx-agent",
            project_path.parent / "target-agent" / "bin" / "qnx-agent",
            project_path.parent.parent / "target-agent" / "bin" / "qnx-agent",
        )
        agent_path = next(
            (candidate for candidate in agent_candidates if candidate.is_file()),
            None,
        )
        deployed = deployer.deploy(
            artifact_path=build_result["artifact"],
            bundle_dir=build_result["bundle_dir"],
            agent_path=agent_path,
        )

        configured_command = str(config["run"].get(command_key, "")).strip()
        if not configured_command:
            raise RunError(f"qnx.yaml run.{command_key} is missing")

        _, arguments = _parse_command(configured_command)
        timeout = float(config["run"].get("timeout_sec", 30))
        execution = deployer.execute(
            remote_binary=deployed["remote_binary"],
            args=arguments,
            timeout_sec=timeout,
            remote_lib_dir=deployed["remote_lib_dir"],
        )

        telemetry_path = project_path / ".qnx-box" / "telemetry.json"
        remote_telemetry = f"{deployed['remote_dir']}/telemetry.json"
        if deployer.retrieve(remote_telemetry, telemetry_path):
            telemetry = _read_telemetry(telemetry_path)
        else:
            telemetry = None

        return {
            "success": int(execution["exit_code"]) == 0,
            "exit_code": int(execution["exit_code"]),
            "stdout": str(execution["stdout"]),
            "stderr": str(execution["stderr"]),
            "telemetry": telemetry,
            "vm": vm_state,
            "artifact": build_result["artifact"],
            "bundled_libraries": build_result["bundled_libraries"],
            "remote": deployed,
        }
    except (BuildError, ConfigError, QemuError, DeployError, RunError) as exc:
        raise RunError(str(exc)) from exc
    finally:
        try:
            if deployer is not None:
                deployer.close()
        finally:
            if (ci or command_key == "test_cmd") and vm_state is not None:
                manager.stop_vm()


def run_project(project_dir: str | Path = ".", ci: bool = False) -> dict[str, Any]:
    """Build, deploy, and execute qnx.yaml run.cmd."""
    return _execute_project(project_dir, ci, "cmd")


def test_project(project_dir: str | Path = ".", ci: bool = False) -> dict[str, Any]:
    """Run qnx.yaml run.test_cmd and always stop QEMU.

    The ci argument is retained as a compatibility alias; test runs always
    clean up QEMU regardless of its value.
    """
    return _execute_project(project_dir, True, "test_cmd")
