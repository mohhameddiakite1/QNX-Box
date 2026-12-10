"""Native Linux QNX SDP compiler driver."""

import subprocess
import tempfile
from pathlib import Path

from qnx_box.core.compilers.base import CompilerDriver
from qnx_box.core.config import ConfigError, discover_sdp


class LinuxCompiler(CompilerDriver):
    def build(
        self,
        project_dir: str,
        build_cmd: str,
        sdp_dir: str | Path | None = None,
    ) -> int:
        project_path = Path(project_dir).resolve()
        if sdp_dir is None:
            sdp_dir = discover_sdp(project_path)

        env_script = Path(sdp_dir) / "qnxsdp-env.sh"
        if not env_script.is_file():
            raise ConfigError(f"Missing QNX SDP environment script: {env_script}")

        # Environment changes cannot propagate back from a child process, so
        # run an isolated shell script in the project that sources the SDP
        # environment before invoking the build command.
        with tempfile.NamedTemporaryFile(
            mode="w",
            suffix=".sh",
            dir=str(project_path),
            encoding="utf-8",
            delete=False,
        ) as script:
            script.write(
                f'#!/bin/sh\n. "{env_script}" >/dev/null\n'
                f"{build_cmd}\n"
            )
            script_path = Path(script.name)

        try:
            process = subprocess.run(
                ["bash", str(script_path)],
                cwd=str(project_path),
                capture_output=True,
                text=True,
                check=False,
            )
        finally:
            script_path.unlink(missing_ok=True)
        if process.stdout:
            print(process.stdout, end="")
        if process.stderr:
            print(process.stderr, end="")
        return process.returncode
