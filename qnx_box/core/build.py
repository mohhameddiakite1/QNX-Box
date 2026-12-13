"""Core build orchestration for QNX-Box projects."""

import platform
import shlex
import shutil
from pathlib import Path
from typing import Any

from qnx_box.core.bundler import bundle_dependencies
from qnx_box.core.compilers.linux import LinuxCompiler
from qnx_box.core.compilers.mac_docker import MacDockerCompiler
from qnx_box.core.compilers.windows import WindowsCompiler
from qnx_box.core.config import (
    discover_sdp,
    get_arch_tools,
    generate_cmake_toolchain,
    load_project,
    resolve_architecture,
)
from qnx_box.core.mac_container import ContainerLease


class BuildError(RuntimeError):
    """Raised when a project cannot be built or validated."""


def _is_elf(path: Path) -> bool:
    try:
        with path.open("rb") as stream:
            return stream.read(4) == b"\x7fELF"
    except OSError:
        return False


def _prepare_build_command(
    project_path: Path,
    build_cmd: str,
    architecture: str,
) -> str:
    if "*" not in build_cmd:
        return build_cmd

    # Windows cmd.exe does not expand source globs before passing them to qcc.
    source_files: list[str] = []
    for pattern in ("*.c", "*.cpp"):
        source_files.extend(
            sorted(path.name for path in project_path.glob(pattern))
        )
    if not source_files:
        return build_cmd

    source_args = " ".join(source_files)
    prepared = build_cmd
    for pattern in ("*.c", "*.cpp"):
        prepared = prepared.replace(pattern, source_args)
    qcc_flag = "-Vgcc_ntoaarch64le" if architecture == "aarch64le" else "-Vgcc_ntox86_64"
    prepared = prepared.replace("-Vgcc_ntox86_64", qcc_flag)
    return prepared


def build_project(
    project_dir: str | Path = ".",
    arch: str | None = None,
) -> dict[str, Any]:
    """Load a project, compile it, verify its ELF artifact, and bundle libraries."""
    project_path = Path(project_dir).resolve()
    config = load_project(project_path)
    if platform.system() == "Darwin":
        compiler = MacDockerCompiler(config)
        with ContainerLease(compiler):
            return _build_project(project_path, config, arch, compiler)
    return _build_project(project_path, config, arch)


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
    if config["build"].get("system") == "cmake":
        generate_cmake_toolchain(project_path, architecture)
        cmake_build_dir = project_path / ".qnx-box" / "build"
        cmake_cache = cmake_build_dir / "CMakeCache.txt"
        cmake_files = cmake_build_dir / "CMakeFiles"
        # A previous host-generator cache can select MSVC instead of qcc.
        if cmake_cache.is_file():
            cmake_cache.unlink()
        if cmake_files.is_dir():
            shutil.rmtree(cmake_files)

    system = platform.system()
    build_cmd = (
        config["build"]["cmd"] if mac_compiler else
        _prepare_build_command(project_path, config["build"]["cmd"], architecture)
    )
    if config["build"].get("system") == "cmake" and '-G "' not in build_cmd:
        build_cmd = build_cmd.replace(
            "cmake -B ",
            'cmake -G "Ninja" -S . -B ',
            1,
        )
    if mac_compiler and config["build"].get("system") == "single-file":
        source_files = sorted(
            path.name for path in (*project_path.glob("*.c"), *project_path.glob("*.cpp"))
        )
        for flag in ("-Vgcc_ntox86_64", "-Vgcc_ntoaarch64le"):
            generated = f"qcc {flag} {' '.join(source_files)} -o .qnx-box/build/app"
            if config["build"]["cmd"] == generated:
                sources = " ".join(shlex.quote(name) for name in source_files)
                build_cmd = (
                    f"qcc {get_arch_tools(architecture)['qcc_flag']} {sources} "
                    "-o .qnx-box/build/app"
                )
                break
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
        raise BuildError(f"Build failed with exit code {exit_code}")

    artifact = (project_path / config["build"]["artifact"]).resolve()
    if not artifact.is_file():
        raise BuildError(f"Build artifact was not created: {artifact}")
    if not _is_elf(artifact):
        raise BuildError(f"Build artifact is not a QNX ELF binary: {artifact}")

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
