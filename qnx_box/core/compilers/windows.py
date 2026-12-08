"""Native Windows QNX SDP compiler driver."""

import subprocess
import tempfile
from pathlib import Path

from qnx_box.core.compilers.base import CompilerDriver
from qnx_box.core.config import ConfigError, discover_sdp


class WindowsCompiler(CompilerDriver):
    def build(
        self,
        project_dir: str,
        build_cmd: str,
        sdp_dir: str | Path | None = None,
    ) -> int:
        project_path = Path(project_dir).resolve()
        if sdp_dir is None:
            sdp_dir = discover_sdp(project_path)

        env_bat = Path(sdp_dir) / "qnxsdp-env.bat"
        if not env_bat.is_file():
            raise ConfigError(f"Missing QNX SDP environment script: {env_bat}")

        # cmd.exe cannot reliably preserve the SDP environment with /c and
        # quoted arguments, so run an isolated batch file in the project.
        with tempfile.NamedTemporaryFile(
            mode="w",
            suffix=".bat",
            dir=str(project_path),
            encoding="utf-8",
            delete=False,
        ) as batch:
            batch.write(
                f'@echo off\r\ncall "{env_bat}" >nul\r\n'
                f'@echo off\r\n{build_cmd}\r\n'
            )
            batch_path = Path(batch.name)

        try:
            process = subprocess.run(
                ["cmd.exe", "/d", "/c", str(batch_path)],
                cwd=str(project_path),
                capture_output=True,
                text=True,
                check=False,
            )
        finally:
            batch_path.unlink(missing_ok=True)
        if process.stdout:
            print(process.stdout, end="")
        if process.stderr:
            print(process.stderr, end="")
        return process.returncode
