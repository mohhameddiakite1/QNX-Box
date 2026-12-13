"""Run QNX tools in a user's existing macOS Docker container."""

import json
import os
import shlex
import subprocess
from pathlib import Path, PurePosixPath
from typing import Any

from qnx_box.core.compilers.base import CompilerDriver
from qnx_box.core.config import ConfigError


class MacDockerCompiler(CompilerDriver):
    def __init__(self, config: dict[str, Any] | None = None) -> None:
        docker = (config or {}).get("docker", {})
        if not isinstance(docker, dict):
            raise ConfigError("docker must be a mapping")
        name = os.environ.get("QNX_BOX_DOCKER_CONTAINER") or docker.get("container")
        if not isinstance(name, str) or not name.strip():
            raise ConfigError(
                "Set docker.container in qnx.yaml or QNX_BOX_DOCKER_CONTAINER "
                "to the name or ID of an existing QNX container"
            )
        self.container = name.strip()
        self.script = docker.get("sdp_env", "")
        if not isinstance(self.script, str):
            raise ConfigError("docker.sdp_env must be a container path")
        if self.script and not PurePosixPath(self.script).is_absolute():
            raise ConfigError("docker.sdp_env must be an absolute container path")

    def _docker(self, *args: str) -> subprocess.CompletedProcess[str]:
        try:
            result = subprocess.run(
                ["docker", *args], capture_output=True, text=True, check=False
            )
        except OSError as exc:
            raise ConfigError(f"Could not run Docker: {exc}") from exc
        if result.returncode:
            raise ConfigError(
                f"Docker {' '.join(args[:1])} failed: "
                f"{result.stderr.strip() or 'unknown error'}"
            )
        return result

    def inspect(self) -> dict[str, Any]:
        result = self._docker(
            "inspect", "--format",
            '{{json .Id}} {{json .State.Running}} {{json .State.StartedAt}} '
            '{{json .Mounts}} {{json .HostConfig.AutoRemove}}',
            "--", self.container,
        )
        try:
            decoder = json.JSONDecoder()
            remaining = result.stdout.strip()
            fields = []
            for _ in range(5):
                value, end = decoder.raw_decode(remaining)
                fields.append(value)
                remaining = remaining[end:].lstrip()
            if remaining or not isinstance(fields[3], list):
                raise ValueError("unexpected inspect output")
            return dict(zip(("id", "running", "started_at", "mounts", "auto_remove"), fields))
        except (ValueError, json.JSONDecodeError) as exc:
            raise ConfigError("Docker returned invalid container metadata") from exc

    @staticmethod
    def mapped_path(project_dir: str | Path, mounts: list[dict[str, Any]]) -> str:
        project = Path(project_dir).resolve()
        candidates: list[tuple[int, PurePosixPath, bool]] = []
        for mount in mounts:
            if mount.get("Type") != "bind":
                continue
            source, destination = mount.get("Source"), mount.get("Destination")
            if (
                not isinstance(source, str)
                or not isinstance(destination, str)
                or not PurePosixPath(destination).is_absolute()
            ):
                continue
            try:
                relative = project.relative_to(Path(source).resolve())
            except ValueError:
                continue
            candidates.append(
                (len(Path(source).resolve().parts),
                 PurePosixPath(destination, *relative.parts), bool(mount.get("RW")))
            )
        if not candidates:
            raise ConfigError(
                f"Project {project} is not in a writable bind mount of the QNX container"
            )
        depth = max(candidate[0] for candidate in candidates)
        matches = {
            (path, writable)
            for candidate_depth, path, writable in candidates
            if candidate_depth == depth
        }
        if len(matches) != 1:
            raise ConfigError(f"Multiple container mounts match project {project}")
        path, writable = matches.pop()
        if not writable:
            raise ConfigError(f"Project {project} is mounted read-only in the QNX container")
        return str(path)

    def workdir(self, project_dir: str | Path) -> str:
        info = self.inspect()
        if not info["running"]:
            raise ConfigError(f"Docker container '{self.container}' is not running")
        return self.mapped_path(project_dir, info["mounts"])

    def _exec(self, workdir: str, *args: str) -> subprocess.CompletedProcess[str]:
        return self._docker("exec", "--workdir", workdir, "--", self.container, *args)

    def environment_script(self, workdir: str) -> str:
        if self.script:
            try:
                self._exec(workdir, "test", "-f", self.script)
            except ConfigError as exc:
                raise ConfigError(
                    f"Cannot access docker.sdp_env '{self.script}' in the container: {exc}"
                ) from exc
            return self.script
        discovery = r'''
for path in "${QNX_BASE:-}/qnxsdp-env.sh" "${QNX_SDP_PATH:-}/qnxsdp-env.sh" \
    "${QNX_TARGET:-}/../../qnxsdp-env.sh" "$HOME/qnx800/qnxsdp-env.sh" \
    "$HOME/qnx806/qnxsdp-env.sh" /root/qnx800/qnxsdp-env.sh /opt/qnx800/qnxsdp-env.sh; do
    [ -f "$path" ] && realpath "$path"
done | sort -u
'''
        result = self._exec(workdir, "bash", "-c", discovery)
        paths = result.stdout.splitlines()
        if len(paths) != 1:
            raise ConfigError(
                "Could not uniquely discover qnxsdp-env.sh inside the container; "
                "set docker.sdp_env to its absolute container path"
            )
        return paths[0]

    def run(self, project_dir: str | Path, command: str) -> subprocess.CompletedProcess[str]:
        workdir = self.workdir(project_dir)
        script = self.environment_script(workdir)
        try:
            return subprocess.run(
                [
                    "docker", "exec", "--workdir", workdir, "--", self.container,
                    "bash", "-c",
                    '. "$1" >/dev/null && exec bash -c "$2"',
                    "qnx-box", script, command,
                ],
                capture_output=True, text=True, check=False,
            )
        except OSError as exc:
            raise ConfigError(f"Could not run Docker: {exc}") from exc

    def build(self, project_dir: str, build_cmd: str) -> int:
        result = self.run(project_dir, build_cmd)
        if result.stdout:
            print(result.stdout, end="")
        if result.stderr:
            print(result.stderr, end="")
        return result.returncode

    def bundle(
        self, project_dir: Path, artifact: Path, architecture: str, bundle_dir: Path,
    ) -> dict[str, Any]:
        from qnx_box.core.bundler import parse_needed_entries
        from qnx_box.core.config import get_arch_tools

        try:
            artifact_relative = artifact.resolve().relative_to(project_dir.resolve())
            bundle_relative = bundle_dir.resolve().relative_to(project_dir.resolve())
        except ValueError as exc:
            raise ConfigError("Artifact and bundle must be within the mounted project") from exc
        bundle_dir.mkdir(parents=True, exist_ok=True)
        readelf = get_arch_tools(architecture)["readelf"]
        result = self.run(project_dir, f"{readelf} -d {shlex.quote(str(artifact_relative))}")
        if result.returncode:
            raise ConfigError(f"{readelf} failed: {result.stderr.strip()}")
        bundled, unresolved = [], []
        for name in parse_needed_entries(result.stdout):
            if Path(name).name != name or name in (".", ".."):
                raise ConfigError(f"Invalid ELF dependency name: {name}")
            command = (
                'for dir in "$QNX_TARGET/$1/lib" "$QNX_TARGET/$1/usr/lib"; do '
                'if [ -f "$dir/$2" ]; then cp -L -- "$dir/$2" "$3/$2"; exit $?; fi; '
                'done; path=$(find "$QNX_TARGET" \\( -type f -o -type l \\) '
                '-name "$2" -print -quit) || exit $?; '
                'if [ -n "$path" ]; then cp -L -- "$path" "$3/$2"; exit $?; fi; '
                'exit 44'
            )
            workdir = self.workdir(project_dir)
            script = self.environment_script(workdir)
            try:
                copy = subprocess.run(
                    ["docker", "exec", "--workdir", workdir, "--", self.container,
                     "bash", "-c", '. "$1" >/dev/null && shift && exec bash -c "$@"',
                     "qnx-box", script, command, "qnx-box",
                     architecture, name, str(bundle_relative)],
                    capture_output=True, text=True, check=False,
                )
            except OSError as exc:
                raise ConfigError(f"Could not run Docker: {exc}") from exc
            if copy.returncode == 44:
                unresolved.append(name)
            elif copy.returncode:
                raise ConfigError(f"Could not bundle {name}: {copy.stderr.strip()}")
            else:
                bundled.append(name)
        return {"bundle_dir": str(bundle_dir), "bundled": bundled, "unresolved": unresolved}
