"""Core build orchestration for QNX-Box projects."""

import platform
import json
import shlex
import stat
import tempfile
from pathlib import Path
from typing import Any

from qnx_box.core.bundler import bundle_dependencies
from qnx_box.core.compilers.linux import LinuxCompiler
from qnx_box.core.compilers.mac_docker import MacDockerCompiler
from qnx_box.core.compilers.windows import WindowsCompiler
from qnx_box.core.config import (
    discover_sdp,
    configuration_fingerprint,
    get_arch_tools,
    generate_cmake_toolchain,
    load_project,
    resolve_architecture,
)
from qnx_box.core.mac_container import ContainerLease
import yaml


class BuildError(RuntimeError):
    """Raised when a project cannot be built or validated."""


def _validate_artifact(path: Path, architecture: str) -> None:
    try:
        with path.open("rb") as stream:
            header = stream.read(20)
    except OSError as exc:
        raise BuildError(f"Could not read build artifact {path}: {exc}") from exc
    if len(header) < 20 or header[:4] != b"\x7fELF":
        raise BuildError(f"Build artifact is not a valid ELF binary: {path}")
    if header[4] != 2 or header[5] != 1:
        raise BuildError(f"Build artifact is not a little-endian 64-bit ELF: {path}")
    machine = int.from_bytes(header[18:20], byteorder="little")
    expected = {"x86_64": 62, "aarch64le": 183}[architecture]
    if machine != expected:
        actual = {62: "x86_64", 183: "aarch64le"}.get(machine, f"ELF machine {machine}")
        raise BuildError(
            f"Build artifact architecture is {actual}, but target.arch resolves to "
            f"{architecture}: {path}. Update the build command or target architecture."
        )


def _prepare_generated_single_file_command(
    project_path: Path,
    build_cmd: str,
    architecture: str,
    posix_shell: bool,
) -> str:
    source_files = sorted(
        path.name for path in (*project_path.glob("*.c"), *project_path.glob("*.cpp"))
    )
    if not source_files:
        return build_cmd
    for flag in ("-Vgcc_ntox86_64", "-Vgcc_ntoaarch64le"):
        generated = f"qcc {flag} {' '.join(source_files)} -o .qnx-box/build/app"
        if build_cmd == generated:
            sources = " ".join(
                shlex.quote(name) if posix_shell else name for name in source_files
            )
            return (
                f"qcc {get_arch_tools(architecture)['qcc_flag']} {sources} "
                "-o .qnx-box/build/app"
            )
    return build_cmd


def _update_generated_command(project_path: Path, config: dict[str, Any], architecture: str) -> None:
    if config["build"].get("system") != "single-file":
        return
    old = config["build"]["cmd"]
    new = _prepare_generated_single_file_command(project_path, old, architecture, posix_shell=False)
    if old == new:
        return
    path = project_path / "qnx.yaml"
    with path.open("r", encoding="utf-8", newline="") as stream:
        original = stream.read()
    if yaml.safe_load(original) != config:
        raise BuildError("qnx.yaml changed during build preparation; retry.")
    document = yaml.compose(original, Loader=yaml.SafeLoader)
    if not isinstance(document, yaml.MappingNode):
        raise BuildError("Cannot safely update qnx.yaml; edit build.cmd manually.")
    builds = [v for k, v in document.value if isinstance(k, yaml.ScalarNode) and k.value == "build"]
    if len(builds) != 1 or not isinstance(builds[0], yaml.MappingNode):
        raise BuildError("Cannot safely update build.cmd; edit qnx.yaml manually.")
    commands = [v for k, v in builds[0].value if isinstance(k, yaml.ScalarNode) and k.value == "cmd"]
    if len(commands) != 1 or not isinstance(commands[0], yaml.ScalarNode):
        raise BuildError("Cannot safely update build.cmd; edit qnx.yaml manually.")
    node = commands[0]
    updated = original[:node.start_mark.index] + json.dumps(new) + original[node.end_mark.index:]
    expected = dict(config)
    expected["build"] = {**config["build"], "cmd": new}
    if yaml.safe_load(updated) != expected:
        raise BuildError("Cannot safely update build.cmd; edit qnx.yaml manually.")
    temporary_path = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", newline="", dir=path.parent, delete=False) as stream:
            temporary_path = Path(stream.name)
            stream.write(updated)
        temporary_path.chmod(stat.S_IMODE(path.stat().st_mode))
        with path.open("r", encoding="utf-8", newline="") as stream:
            if stream.read() != original:
                raise BuildError("qnx.yaml changed during build preparation; retry.")
        temporary_path.replace(path)
    finally:
        if temporary_path is not None:
            temporary_path.unlink(missing_ok=True)
    config["build"]["cmd"] = new
    print(f"Updated qnx.yaml build.cmd for {architecture}: {old} -> {new}")


def build_project(
    project_dir: str | Path = ".",
    arch: str | None = None,
) -> dict[str, Any]:
    """Load a project, compile it, verify its ELF artifact, and bundle libraries."""
    project_path = Path(project_dir).resolve()
    persisted = load_project(project_path)
    config = {**persisted, "target": dict(persisted["target"]), "build": dict(persisted["build"])}
    if arch is not None:
        config["target"]["arch"] = arch
    from qnx_box.core.qemu_manager import QemuError, QemuManager
    manager = QemuManager(project_path, config=config)
    try:
        manager.check_running_configuration()
    except QemuError as exc:
        raise BuildError(str(exc)) from exc
    if config["build"].get("system") == "single-file":
        old_command = config["build"]["cmd"]
        new_command = _prepare_generated_single_file_command(
            project_path, old_command, resolve_architecture(config), posix_shell=False
        )
        if new_command != old_command:
            prospective = {**config, "build": {**config["build"], "cmd": new_command}}
            manager.config = prospective
            try:
                manager.check_running_configuration()
            except QemuError as exc:
                raise BuildError(str(exc)) from exc
    _update_generated_command(project_path, persisted, resolve_architecture(config))
    config["build"]["cmd"] = persisted["build"]["cmd"]
    if platform.system() == "Darwin":
        compiler = MacDockerCompiler(config)
        with ContainerLease(compiler):
            result = _build_project(project_path, config, None, compiler)
    else:
        result = _build_project(project_path, config, None)
    if load_project(project_path) != persisted:
        raise BuildError("qnx.yaml changed during the build; build again.")
    fingerprint = configuration_fingerprint(project_path, config)
    record = project_path / ".qnx-box" / "built-config.json"
    temporary_path = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=record.parent, delete=False
        ) as stream:
            temporary_path = Path(stream.name)
            json.dump({"fingerprint": fingerprint}, stream)
        temporary_path.replace(record)
    finally:
        if temporary_path is not None:
            temporary_path.unlink(missing_ok=True)
    result["config"] = config
    return result


def _build_project(
    project_path: Path,
    config: dict[str, Any],
    arch: str | None,
    mac_compiler: MacDockerCompiler | None = None,
) -> dict[str, Any]:
    sdp_path = None if mac_compiler else discover_sdp(project_path, config)

    if arch is not None:
        config["target"]["arch"] = arch
    architecture = resolve_architecture(config)
    get_arch_tools(architecture)
    (project_path / ".qnx-box" / "build").mkdir(parents=True, exist_ok=True)
    cmake_suffix = (
        "-DCMAKE_TOOLCHAIN_FILE=.qnx-box/qnx800.toolchain.cmake "
        "&& cmake --build .qnx-box/build"
    )
    generated_cmake = config["build"].get("system") == "cmake" and config["build"]["cmd"] in (
        f'cmake -G "Ninja" -S . -B .qnx-box/build {cmake_suffix}',
        f"cmake -B .qnx-box/build {cmake_suffix}",
    )
    if generated_cmake:
        generate_cmake_toolchain(project_path, architecture)

    system = platform.system()
    build_cmd = config["build"]["cmd"]
    if system == "Windows":
        compiler = WindowsCompiler()
        exit_code = compiler.build(project_path, build_cmd, sdp_path)
    elif system == "Darwin":
        if mac_compiler is None:
            raise BuildError("macOS Docker compiler is unavailable")
        exit_code = mac_compiler.build(str(project_path), build_cmd)
    else:
        compiler = LinuxCompiler()
        exit_code = compiler.build(project_path, build_cmd, sdp_path)

    if exit_code != 0:
        if generated_cmake and (project_path / ".qnx-box" / "build" / "CMakeCache.txt").exists():
            raise BuildError(
                f"Build failed with exit code {exit_code}. If CMake reports an "
                "incompatible generator or toolchain, back up the build directory "
                "and reconfigure it; QNX-Box did not remove the cache."
            )
        raise BuildError(f"Build failed with exit code {exit_code}")

    artifact = (project_path / config["build"]["artifact"]).resolve()
    if not artifact.is_file():
        raise BuildError(f"Build artifact was not created: {artifact}")
    _validate_artifact(artifact, architecture)

    bundle_dir = project_path / ".qnx-box" / "bundle" / "lib"
    if mac_compiler:
        bundle_result = mac_compiler.bundle(project_path, artifact, architecture, bundle_dir)
    else:
        if sdp_path is None:
            raise BuildError("QNX SDP is unavailable")
        bundle_result = bundle_dependencies(artifact, sdp_path, architecture, bundle_dir)

    return {
        "success": True,
        "architecture": architecture,
        "artifact": str(artifact),
        "sdp": str(sdp_path) if sdp_path else None,
        "exit_code": exit_code,
        "bundled_libraries": bundle_result["bundled"],
        "unresolved_dependencies": bundle_result["unresolved"],
        "bundle_dir": bundle_result["bundle_dir"],
    }
