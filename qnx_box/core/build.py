"""Core build orchestration for QNX-Box projects."""

import platform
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
    sdp_path = discover_sdp(project_path, config)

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
    build_cmd = _prepare_build_command(
        project_path,
        config["build"]["cmd"],
        architecture,
    )
    if config["build"].get("system") == "cmake" and '-G "' not in build_cmd:
        build_cmd = build_cmd.replace(
            "cmake -B ",
            'cmake -G "Ninja" -S . -B ',
            1,
        )
    if system == "Windows":
        compiler = WindowsCompiler()
        exit_code = compiler.build(project_path, build_cmd, sdp_path)
    elif system == "Darwin":
        compiler = MacDockerCompiler()
        exit_code = compiler.build(str(project_path), config["build"]["cmd"])
    else:
        compiler = LinuxCompiler()
        exit_code = compiler.build(str(project_path), config["build"]["cmd"])

    if exit_code != 0:
        raise BuildError(f"Build failed with exit code {exit_code}")

    artifact = (project_path / config["build"]["artifact"]).resolve()
    if not artifact.is_file():
        raise BuildError(f"Build artifact was not created: {artifact}")
    if not _is_elf(artifact):
        raise BuildError(f"Build artifact is not a QNX ELF binary: {artifact}")

    bundle_dir = project_path / ".qnx-box" / "bundle" / "lib"
    bundle_result = bundle_dependencies(
        artifact,
        sdp_path,
        architecture,
        bundle_dir,
    )

    return {
        "success": True,
        "architecture": architecture,
        "artifact": str(artifact),
        "sdp": str(sdp_path),
        "exit_code": exit_code,
        "bundled_libraries": bundle_result["bundled"],
        "unresolved_dependencies": bundle_result["unresolved"],
        "bundle_dir": bundle_result["bundle_dir"],
    }
