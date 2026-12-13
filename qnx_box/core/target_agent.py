"""Discovery helpers for the native QNX target agent."""

import platform
import shlex
import shutil
import tempfile
from pathlib import Path

from qnx_box.core.compilers.mac_docker import MacDockerCompiler
from qnx_box.core.compilers.windows import WindowsCompiler
from qnx_box.core.config import (
    ARCHITECTURES,
    ConfigError,
    discover_sdp,
    load_project,
)
from qnx_box.core.mac_container import ContainerLease


class TargetAgentError(RuntimeError):
    """Raised when a matching QNX target agent cannot be prepared."""


def find_target_agent(
    project_dir: str | Path,
    architecture: str,
) -> Path | None:
    """Find the prebuilt agent matching the target architecture."""
    filenames = {
        "x86_64": "qnx-agent",
        "aarch64le": "qnx-agent-aarch64le",
    }
    try:
        filename = filenames[architecture]
    except KeyError as exc:
        raise ValueError(f"Unsupported target architecture: {architecture}") from exc

    project_path = Path(project_dir).resolve()
    candidates = (
        project_path / "target-agent" / "bin" / filename,
        project_path.parent / "target-agent" / "bin" / filename,
        project_path.parent.parent / "target-agent" / "bin" / filename,
    )
    return next((candidate for candidate in candidates if candidate.is_file()), None)


def find_target_agent_source(project_dir: str | Path) -> Path | None:
    """Find the agent C source in the checkout containing the project."""
    project_path = Path(project_dir).resolve()
    for ancestor in (project_path, *project_path.parents):
        source = ancestor / "target-agent" / "src" / "main.c"
        if source.is_file():
            return source
    return None


def _cached_agent_path(project_dir: Path, architecture: str) -> Path:
    filename = {
        "x86_64": "qnx-agent",
        "aarch64le": "qnx-agent-aarch64le",
    }[architecture]
    return project_dir / ".qnx-box" / "target-agent" / architecture / filename


def ensure_target_agent(
    project_dir: str | Path,
    architecture: str,
    sdp_path: str | Path | None = None,
) -> Path:
    """Find or build an architecture-matched agent from the repository source."""
    if architecture not in ARCHITECTURES:
        raise TargetAgentError(
            f"Unsupported agent architecture: {architecture}"
        )

    project_path = Path(project_dir).resolve()
    source = find_target_agent_source(project_path)
    cached_agent = _cached_agent_path(project_path, architecture)
    if cached_agent.is_file() and (
        source is None or cached_agent.stat().st_mtime >= source.stat().st_mtime
    ):
        return cached_agent

    existing_agent = find_target_agent(project_path, architecture)
    if existing_agent is not None and (
        source is None or existing_agent.stat().st_mtime >= source.stat().st_mtime
    ):
        return existing_agent
    if source is None:
        raise TargetAgentError(
            "The matching agent binary is missing and target-agent/src/main.c "
            "could not be found in this repository checkout"
        )

    host = platform.system()
    if host not in ("Windows", "Darwin"):
        raise TargetAgentError(
            f"Automatic agent builds are currently supported only on Windows and macOS, "
            f"not {host}; "
            "build the matching target-agent binary and retry"
        )

    try:
        sdp = (
            None if host == "Darwin" else
            Path(sdp_path) if sdp_path is not None else discover_sdp(project_path)
        )
    except ConfigError as exc:
        raise TargetAgentError(f"Could not locate QNX SDP for the agent: {exc}") from exc

    temporary_agent = cached_agent.with_name(cached_agent.name + ".building")
    try:
        cached_agent.parent.mkdir(parents=True, exist_ok=True)
        temporary_agent.unlink(missing_ok=True)
    except OSError as exc:
        raise TargetAgentError(
            f"Could not prepare the {architecture} agent cache: {exc}"
        ) from exc
    qcc_flag = ARCHITECTURES[architecture]["qcc_flag"]
    source_arg = f'"{source}"'
    output_arg = f'"{temporary_agent}"'
    command = (
        f"qcc {qcc_flag} -O2 -Wall -Wextra "
        f"{source_arg} -o {output_arg}"
    )

    try:
        if host == "Darwin":
            compiler = MacDockerCompiler(load_project(project_path))
            with ContainerLease(compiler):
                with tempfile.TemporaryDirectory(
                    prefix="agent-source-", dir=str(project_path / ".qnx-box")
                ) as source_dir:
                    staged_source = Path(source_dir) / "main.c"
                    shutil.copy2(source, staged_source)
                    relative_source = staged_source.relative_to(project_path)
                    relative_output = temporary_agent.relative_to(project_path)
                    mac_command = (
                        f"qcc {qcc_flag} -O2 -Wall -Wextra "
                        f"{shlex.quote(str(relative_source))} "
                        f"-o {shlex.quote(str(relative_output))}"
                    )
                    exit_code = compiler.build(str(project_path), mac_command)
        else:
            exit_code = WindowsCompiler().build(str(project_path), command, sdp)
    except (ConfigError, OSError, RuntimeError) as exc:
        try:
            temporary_agent.unlink(missing_ok=True)
        except OSError as cleanup_error:
            raise TargetAgentError(
                f"Could not build the {architecture} agent: {exc}; "
                f"could not clean its temporary output: {cleanup_error}"
            ) from exc
        raise TargetAgentError(
            f"Could not build the {architecture} agent: {exc}"
        ) from exc

    if exit_code != 0:
        try:
            temporary_agent.unlink(missing_ok=True)
        except OSError as exc:
            raise TargetAgentError(
                f"qcc exited with code {exit_code} while building the "
                f"{architecture} agent; could not clean its temporary output: {exc}"
            ) from exc
        raise TargetAgentError(
            f"qcc exited with code {exit_code} while building the "
            f"{architecture} agent"
        )
    if not temporary_agent.is_file():
        raise TargetAgentError(
            f"qcc reported success but did not create the {architecture} agent"
        )

    try:
        temporary_agent.replace(cached_agent)
    except OSError as exc:
        raise TargetAgentError(
            f"Could not cache the {architecture} agent: {exc}"
        ) from exc
    return cached_agent
