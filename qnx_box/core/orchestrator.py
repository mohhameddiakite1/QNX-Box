"""Headless build, VM, deployment, and target execution orchestration."""

import json
import shlex
import sys
from pathlib import Path
from typing import Any

from qnx_box.core.build import BuildError, build_project
from qnx_box.core.config import (
    ConfigError,
    load_project,
    resolve_architecture,
)
from qnx_box.core.deployer import DeployError, Deployer
from qnx_box.core.qemu_manager import QemuError, QemuManager
from qnx_box.core.target_agent import TargetAgentError, ensure_target_agent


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


def _validate_run_command(config: dict[str, Any], command_key: str) -> list[str]:
    command = config["run"].get(command_key)
    if not isinstance(command, str) or not command.strip():
        raise RunError(f"qnx.yaml run.{command_key} is missing")
    executable, arguments = _parse_command(command)
    artifact = Path(config["build"]["artifact"]).name
    if executable not in (artifact, f"./{artifact}"):
        raise RunError(
            f"run.{command_key} must name the deployed artifact './{artifact}', "
            f"not '{executable}'. Update qnx.yaml."
        )
    return arguments


def _read_telemetry(path: Path) -> dict[str, Any] | None:
    if not path.is_file():
        return None
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(value, dict):
            raise RunError("Target telemetry must contain a JSON object")
        return value
    except (OSError, json.JSONDecodeError) as exc:
        raise RunError(f"Could not parse target telemetry: {exc}") from exc


def _execute_project(
    project_dir: str | Path,
    command_key: str,
    interactive: bool = False,
) -> dict[str, Any]:
    project_path = Path(project_dir).resolve()
    try:
        config = load_project(project_path)
    except ConfigError as exc:
        raise RunError(str(exc)) from exc
    _validate_run_command(config, command_key)

    try:
        build_result = build_project(project_path)
    except (BuildError, ConfigError, OSError, RuntimeError) as exc:
        raise RunError(str(exc)) from exc
    config = build_result.get("config", config)
    manager = QemuManager(project_path, config=config)
    vm_state: dict[str, Any] | None = None
    deployer: Deployer | None = None

    try:
        vm_state = manager.ensure_vm()
        deployer = Deployer(
            ssh_port=int(vm_state["ssh_port"]),
        )
        deployer.connect()

        agent_path: Path | None = None
        telemetry_warning: str | None = None
        try:
            agent_path = ensure_target_agent(
                project_path,
                resolve_architecture(config),
                build_result.get("sdp"),
            )
        except TargetAgentError as exc:
            telemetry_warning = (
                f"Telemetry unavailable: {exc}; running the application directly."
            )

        deployed = deployer.deploy(
            artifact_path=build_result["artifact"],
            bundle_dir=build_result["bundle_dir"],
            agent_path=agent_path,
        )

        arguments = _validate_run_command(config, command_key)
        if command_key == "test_cmd":
            configured_timeout = config["run"].get("test_timeout_sec")
        elif interactive:
            configured_timeout = None
        else:
            configured_timeout = config["run"].get("timeout_sec", 30)
        timeout = (
            float(configured_timeout)
            if configured_timeout is not None
            else None
        )
        token = str(vm_state.get("token", ""))

        def refresh_activity() -> None:
            manager.touch_activity(token)

        execution = deployer.execute(
            remote_binary=deployed["remote_binary"],
            args=arguments,
            timeout_sec=timeout,
            remote_lib_dir=deployed["remote_lib_dir"],
            interactive=interactive,
            on_activity=refresh_activity,
            remote_agent=deployed.get("remote_agent") or None,
        )

        telemetry = None
        if deployed.get("remote_agent"):
            telemetry_path = project_path / ".qnx-box" / "telemetry.json"
            remote_telemetry = f"{deployed['remote_dir']}/telemetry.json"
            if deployer.retrieve(remote_telemetry, telemetry_path):
                telemetry = _read_telemetry(telemetry_path)
            else:
                telemetry_warning = (
                    "Telemetry unavailable: qnx-agent ran but did not produce "
                    "telemetry.json."
                )

        return {
            "success": int(execution["exit_code"]) == 0,
            "exit_code": int(execution["exit_code"]),
            "stdout": str(execution["stdout"]),
            "stderr": str(execution["stderr"]),
            "telemetry": telemetry,
            "telemetry_warning": telemetry_warning,
            "vm": vm_state,
            "interactive": bool(execution.get("interactive", False)),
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
            if command_key == "test_cmd" and vm_state is not None:
                manager.stop_vm()


def run_project(
    project_dir: str | Path = ".",
    interactive: bool | None = None,
) -> dict[str, Any]:
    """Build, deploy, and execute qnx.yaml run.cmd."""
    if interactive is None:
        interactive = sys.stdin.isatty()
    return _execute_project(project_dir, "cmd", interactive=interactive)


def test_project(project_dir: str | Path = ".") -> dict[str, Any]:
    """Run qnx.yaml run.test_cmd and always stop QEMU.
    """
    return _execute_project(project_dir, "test_cmd")
