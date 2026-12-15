"""qnx.yaml loading, SDP discovery, and project initialization."""

import copy
import hashlib
import json
import math
import os
import platform
import stat
import tempfile
from pathlib import Path
from typing import Any, Iterable

import yaml


class ConfigError(ValueError):
    """Raised when a QNX project configuration is invalid."""


ARCHITECTURES = {
    "x86_64": {
        "qcc_flag": "-Vgcc_ntox86_64",
        "readelf": "ntox86_64-readelf",
        "qemu": "qemu-system-x86_64",
    },
    "aarch64le": {
        "qcc_flag": "-Vgcc_ntoaarch64le",
        "readelf": "ntoaarch64-readelf",
        "qemu": "qemu-system-aarch64",
    },
}


def load_project(project_dir: str | Path = ".") -> dict[str, Any]:
    """Load and validate a project's qnx.yaml file."""
    project_path = Path(project_dir)
    config_path = project_path / "qnx.yaml"
    if not config_path.exists():
        raise ConfigError(f"Missing qnx.yaml: {config_path}")

    try:
        with config_path.open("r", encoding="utf-8") as stream:
            config = yaml.safe_load(stream) or {}
    except yaml.YAMLError as exc:
        raise ConfigError(f"Invalid YAML in {config_path}: {exc}") from exc

    if not isinstance(config, dict):
        raise ConfigError("qnx.yaml must contain a YAML mapping")

    validate_project(config)
    return config


def validate_project(config: dict[str, Any]) -> dict[str, Any]:
    """Validate required sections and supported values."""
    for section in ("project", "target", "build", "run"):
        if not isinstance(config.get(section), dict):
            raise ConfigError(f"Missing or invalid '{section}' section in qnx.yaml")

    project_name = config["project"].get("name")
    if not isinstance(project_name, str) or not project_name.strip():
        raise ConfigError("project.name must be a non-empty string")

    target = config["target"]
    arch = target.get("arch", "auto")
    if arch not in ("auto", *ARCHITECTURES):
        raise ConfigError(
            f"Unsupported target arch '{arch}'; expected auto, x86_64, or aarch64le"
        )
    cpus = target.get("cpus", 2)
    if isinstance(cpus, bool) or not isinstance(cpus, int) or cpus < 1:
        raise ConfigError("target.cpus must be a positive integer")
    memory = target.get("memory", "1G")
    import re
    if not isinstance(memory, (str, int)) or isinstance(memory, bool) or not re.fullmatch(
        r"[1-9][0-9]*[kKmMgGtT]?", str(memory)
    ):
        raise ConfigError("target.memory must be a positive QEMU memory size, e.g. 1G")
    extra_args = target.get("extra_qemu_args", [])
    if not isinstance(extra_args, list) or not all(isinstance(arg, str) for arg in extra_args):
        raise ConfigError("target.extra_qemu_args must be a list of strings")
    if not isinstance(target.get("image_path", ""), str):
        raise ConfigError("target.image_path must be a string")

    build = config["build"]
    if build.get("system") not in (None, "cmake", "makefile", "ninja", "single-file"):
        raise ConfigError("build.system must be cmake, makefile, ninja, or single-file")
    if not isinstance(build.get("cmd"), str) or not build["cmd"].strip():
        raise ConfigError("build.cmd must be a non-empty string")
    if not isinstance(build.get("artifact"), str) or not build["artifact"].strip():
        raise ConfigError("build.artifact must be a non-empty string")

    run = config["run"]
    if not isinstance(run.get("cmd"), str) or not run["cmd"].strip():
        raise ConfigError("run.cmd must be a non-empty string")
    if "test_cmd" in run and (
        not isinstance(run["test_cmd"], str) or not run["test_cmd"].strip()
    ):
        raise ConfigError("run.test_cmd must be a non-empty string")

    timeout = run.get("timeout_sec", 30)
    if isinstance(timeout, bool) or not isinstance(timeout, (int, float)) or not math.isfinite(timeout) or timeout <= 0:
        raise ConfigError("run.timeout_sec must be a positive number")
    latency = run.get("max_latency_us", 0)
    if isinstance(latency, bool) or not isinstance(latency, (int, float)) or not math.isfinite(latency) or latency != 0:
        raise ConfigError(
            "run.max_latency_us is unsupported; remove it or set it to 0"
        )

    test_timeout = run.get("test_timeout_sec")
    if test_timeout is not None and (
        isinstance(test_timeout, bool)
        or not isinstance(test_timeout, (int, float))
        or not math.isfinite(test_timeout)
        or test_timeout <= 0
    ):
        raise ConfigError(
            "run.test_timeout_sec must be a positive number or null"
        )

    idle_timeout = target.get("idle_timeout_min", 20)
    if (
        isinstance(idle_timeout, bool)
        or not isinstance(idle_timeout, (int, float))
        or not math.isfinite(idle_timeout)
        or idle_timeout < 0
    ):
        raise ConfigError("target.idle_timeout_min must be a non-negative number")

    for section in ("sdp", "docker"):
        value = config.get(section, {})
        if value is None:
            continue
        if not isinstance(value, dict):
            raise ConfigError(f"{section} must be a mapping")
        for key in (("path",) if section == "sdp" else ("container", "sdp_env")):
            if value.get(key) is not None and not isinstance(value[key], str):
                raise ConfigError(f"{section}.{key} must be a string")
    return config


def configuration_fingerprint(project_dir: str | Path, config: dict[str, Any]) -> str:
    """Fingerprint configuration and effective host overrides without storing secrets."""
    data = {
        "project_dir": os.path.normcase(str(Path(project_dir).resolve())),
        "config": config,
        "architecture": resolve_architecture(config),
        "environment": {
            key: os.environ.get(key, "")
            for key in ("QNX_BOX_DOCKER_CONTAINER", "QNX_SDP_PATH", "QNX_BASE", "QNX_TARGET")
        },
    }
    try:
        encoded = json.dumps(data, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")
    except (TypeError, ValueError) as exc:
        raise ConfigError(f"qnx.yaml contains unsupported configuration values: {exc}") from exc
    return hashlib.sha256(encoded).hexdigest()


def resolve_architecture(config: dict[str, Any] | None = None) -> str:
    """Resolve a target architecture from qnx.yaml or the host platform."""
    configured = "auto"
    if config:
        configured = config.get("target", {}).get("arch", "auto")

    if configured != "auto":
        if configured not in ARCHITECTURES:
            raise ConfigError(f"Unsupported target arch '{configured}'")
        return configured

    host_machine = platform.machine().lower()
    if host_machine in ("arm64", "aarch64"):
        if platform.system() == "Darwin":
            return "aarch64le"
    return "x86_64"


def _candidate_paths(project_dir: Path, configured: str = "") -> Iterable[Path]:
    if configured:
        yield Path(os.path.expandvars(configured)).expanduser()

    # Environment variables and standard installations follow qnx.yaml, in
    # this order, when looking for a usable SDP 8.0 installation.
    for variable in ("QNX_SDP_PATH", "QNX_BASE", "QNX_TARGET"):
        value = os.environ.get(variable)
        if value:
            env_path = Path(os.path.expandvars(value)).expanduser()
            yield env_path
            if variable == "QNX_TARGET":
                yield from env_path.parents

    home = Path.home()
    yield Path(r"C:\qnx800")
    yield Path(r"C:\Users") / os.environ.get("USERNAME", home.name) / "qnx806"
    yield home / "qnx806"
    yield home / "qnx800"
    yield Path("/opt/qnx800")


def discover_sdp(project_dir: str | Path = ".", config: dict[str, Any] | None = None) -> Path:
    """Find a usable QNX 8.0 SDP using project, environment, and standard paths."""
    project_path = Path(project_dir)
    configured = ""
    if config:
        configured = (config.get("sdp") or {}).get("path") or ""
    if configured:
        candidate = Path(os.path.expandvars(configured)).expanduser()
        if not candidate.is_absolute():
            candidate = project_path / candidate
        if not candidate.is_dir() or not (
            (candidate / "qnxsdp-env.bat").is_file() or
            (candidate / "qnxsdp-env.sh").is_file()
        ):
            raise ConfigError(f"Configured sdp.path is not a QNX SDP installation: {candidate}")
        return candidate.resolve()

    seen: set[Path] = set()
    for candidate in _candidate_paths(project_path, configured):
        normalized = candidate.resolve(strict=False)
        if normalized in seen:
            continue
        seen.add(normalized)

        if not normalized.is_dir():
            continue

        has_windows_env = (normalized / "qnxsdp-env.bat").is_file()
        has_linux_env = (normalized / "qnxsdp-env.sh").is_file()
        if has_windows_env or has_linux_env:
            return normalized

    raise ConfigError(
        "Could not find QNX SDP 8.0. Set sdp.path, QNX_SDP_PATH, QNX_BASE, "
        "or QNX_TARGET to a valid SDP installation."
    )


def resolve_sdp(project_dir: str | Path = ".") -> Path:
    """Load project config and discover its configured or installed SDP."""
    project_path = Path(project_dir)
    config_path = project_path / "qnx.yaml"
    config = load_project(project_path) if config_path.exists() else None
    return discover_sdp(project_path, config)


def get_arch_tools(architecture: str) -> dict[str, str]:
    """Return compiler, readelf, and QEMU tool names for an architecture."""
    if architecture not in ARCHITECTURES:
        raise ConfigError(f"Unsupported target arch '{architecture}'")
    return dict(ARCHITECTURES[architecture])


def detect_project_system(project_dir: str | Path) -> str:
    """Detect a CMake, Makefile, or raw C/C++ project."""
    project_path = Path(project_dir)
    if (project_path / "CMakeLists.txt").is_file():
        return "cmake"
    if (project_path / "Makefile").is_file() or (project_path / "makefile").is_file():
        return "makefile"
    if list(project_path.glob("*.c")) or list(project_path.glob("*.cpp")):
        return "single-file"
    raise ConfigError("Could not detect a CMake, Makefile, or C/C++ project")


def _cmake_artifact(project_dir: Path) -> str:
    cmake_file = project_dir / "CMakeLists.txt"
    try:
        cmake_text = cmake_file.read_text(encoding="utf-8")
    except OSError:
        return project_dir.name or "app"

    import re

    match = re.search(r"(?im)^\s*add_executable\s*\(\s*([^\s\)]+)", cmake_text)
    if match:
        return match.group(1)

    match = re.search(r"(?im)^\s*project\s*\(\s*([^\s\)]+)", cmake_text)
    return match.group(1) if match else project_dir.name or "app"


def generate_cmake_toolchain(
    project_dir: str | Path,
    architecture: str | None = None,
) -> Path:
    """Generate a QNX CMake toolchain file for x86_64 or aarch64le."""
    project_path = Path(project_dir)
    qnx_dir = project_path / ".qnx-box"
    qnx_dir.mkdir(parents=True, exist_ok=True)
    toolchain_path = qnx_dir / "qnx800.toolchain.cmake"

    if architecture is None:
        architecture = resolve_architecture({"target": {"arch": "auto"}})
    compiler_target = "gcc_ntoaarch64le" if architecture == "aarch64le" else "gcc_ntox86_64"
    toolchain = f"""set(CMAKE_SYSTEM_NAME QNX)
set(CMAKE_SYSTEM_PROCESSOR {architecture})
set(CMAKE_C_COMPILER qcc)
set(CMAKE_CXX_COMPILER q++)
set(CMAKE_C_COMPILER_TARGET {compiler_target})
set(CMAKE_CXX_COMPILER_TARGET {compiler_target})
"""
    toolchain_path.write_text(toolchain, encoding="utf-8")
    return toolchain_path


def configure_docker_container(project_dir: str | Path, container: str) -> None:
    """Add an unconfigured Docker container without rewriting existing YAML."""
    container = container.strip()
    if not container or "\x00" in container or "\n" in container or "\r" in container:
        raise ConfigError("Docker container name or ID must be non-empty text on one line")

    path = (Path(project_dir) / "qnx.yaml").resolve()
    try:
        with path.open("r", encoding="utf-8", newline="") as stream:
            original = stream.read()
        config = yaml.safe_load(original)
        document = yaml.compose(original, Loader=yaml.SafeLoader)
    except yaml.YAMLError as exc:
        raise ConfigError(f"Invalid YAML in {path}: {exc}") from exc

    if not isinstance(config, dict) or not isinstance(document, yaml.MappingNode):
        raise ConfigError("qnx.yaml must contain a YAML mapping")
    validate_project(config)
    docker = config.get("docker")
    if docker is not None and not isinstance(docker, dict):
        raise ConfigError("docker must be a mapping")
    if isinstance(docker, dict):
        current = docker.get("container")
        if current is not None and not isinstance(current, str):
            raise ConfigError("docker.container must be a string")
        if isinstance(current, str) and current.strip():
            raise ConfigError("docker.container is already configured; qnx.yaml was not changed")

    expected = copy.deepcopy(config)
    expected["docker"] = copy.deepcopy(docker) if docker is not None else {}
    expected["docker"]["container"] = container
    quoted = json.dumps(container, ensure_ascii=False)
    newline = "\r\n" if "\r\n" in original else "\n"
    docker_nodes = [
        value for key, value in document.value
        if isinstance(key, yaml.ScalarNode) and key.value == "docker"
    ]
    docker_node = docker_nodes[-1] if docker_nodes else None

    if docker_node is None:
        if document.flow_style:
            position = document.end_mark.index - 1
            insertion = (", " if document.value else "") + f"docker: {{container: {quoted}}}"
        else:
            position = document.end_mark.index
            prefix = "" if position == 0 or original[position - 1] in "\r\n" else newline
            insertion = f"{prefix}docker:{newline}  container: {quoted}{newline}"
        updated = original[:position] + insertion + original[position:]
    elif isinstance(docker_node, yaml.MappingNode):
        container_nodes = [
            value for key, value in docker_node.value
            if isinstance(key, yaml.ScalarNode) and key.value == "container"
        ]
        if container_nodes:
            value_node = container_nodes[-1]
            position = value_node.start_mark.index
            prefix = "" if position == 0 or original[position - 1].isspace() else " "
            updated = (
                original[:position] + prefix + quoted
                + original[value_node.end_mark.index:]
            )
        elif docker_node.flow_style:
            position = docker_node.end_mark.index - 1
            insertion = (", " if docker_node.value else "") + f"container: {quoted}"
            updated = original[:position] + insertion + original[position:]
        else:
            position = docker_node.end_mark.index
            indent = docker_node.value[0][0].start_mark.column
            prefix = "" if position == 0 or original[position - 1] in "\r\n" else newline
            insertion = f"{prefix}{' ' * indent}container: {quoted}{newline}"
            updated = original[:position] + insertion + original[position:]
    elif docker is None:
        position = docker_node.start_mark.index
        prefix = "" if position == 0 or original[position - 1].isspace() else " "
        updated = (
            original[:position] + prefix + f"{{container: {quoted}}}"
            + original[docker_node.end_mark.index:]
        )
    else:
        raise ConfigError("Cannot safely update docker settings; edit qnx.yaml manually")

    try:
        if yaml.safe_load(updated) != expected:
            raise ConfigError("Cannot safely update docker settings; edit qnx.yaml manually")
    except yaml.YAMLError as exc:
        raise ConfigError("Cannot safely update docker settings; edit qnx.yaml manually") from exc

    temporary_path = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", newline="", dir=path.parent, delete=False,
        ) as stream:
            temporary_path = Path(stream.name)
            stream.write(updated)
        temporary_path.chmod(stat.S_IMODE(path.stat().st_mode))
        with path.open("r", encoding="utf-8", newline="") as stream:
            if stream.read() != original:
                raise ConfigError("qnx.yaml changed while configuring Docker; retry init")
        temporary_path.replace(path)
    finally:
        if temporary_path is not None:
            temporary_path.unlink(missing_ok=True)


def init_project(project_dir: str | Path = ".") -> dict[str, Any]:
    """Detect a project and generate qnx.yaml plus CMake support files."""
    project_path = Path(project_dir).resolve()
    if not project_path.is_dir():
        raise ConfigError(f"Project directory does not exist: {project_path}")

    config_path = project_path / "qnx.yaml"
    if config_path.exists():
        config = load_project(project_path)
        return {"config": config, "created": False, "project_dir": str(project_path)}

    system = detect_project_system(project_path)
    project_name = project_path.name or "qnx-app"

    if system == "cmake":
        artifact_name = _cmake_artifact(project_path)
        build_cmd = (
            "cmake -G \"Ninja\" -S . -B .qnx-box/build "
            "-DCMAKE_TOOLCHAIN_FILE=.qnx-box/qnx800.toolchain.cmake "
            "&& cmake --build .qnx-box/build"
        )
        artifact = f".qnx-box/build/{artifact_name}"
    elif system == "makefile":
        artifact_name = project_name
        build_cmd = "make"
        artifact = f".qnx-box/build/{artifact_name}"
    else:
        artifact_name = "app"
        # qcc on Windows receives source names literally, so init generates
        # an explicit source list rather than relying on shell glob expansion.
        source_files = sorted(
            path.name
            for path in (*project_path.glob("*.c"), *project_path.glob("*.cpp"))
        )
        source_args = " ".join(source_files) if source_files else "main.c"
        build_cmd = (
            f"qcc -Vgcc_ntox86_64 {source_args} "
            "-o .qnx-box/build/app"
        )
        artifact = ".qnx-box/build/app"

    config: dict[str, Any] = {
        "project": {"name": project_name},
        "target": {
            "arch": "auto",
            "cpus": 2,
            "memory": "1G",
            "idle_timeout_min": 20,
            "extra_qemu_args": [],
            "image_path": "",
        },
        "sdp": {"path": ""},
        "build": {"system": system, "cmd": build_cmd, "artifact": artifact},
        "run": {
            "cmd": f"./{artifact_name}",
            "test_cmd": f"./{artifact_name} --test",
            "timeout_sec": 30,
            "test_timeout_sec": None,
        },
    }

    (project_path / ".qnx-box").mkdir(parents=True, exist_ok=True)
    if system == "cmake":
        generate_cmake_toolchain(project_path)

    config_path.write_text(
        yaml.safe_dump(config, sort_keys=False),
        encoding="utf-8",
    )
    validate_project(config)
    return {"config": config, "created": True, "project_dir": str(project_path)}
