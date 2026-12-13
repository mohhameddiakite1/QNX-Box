"""SFTP deployment and remote SSH target execution."""

import errno
import os
import shlex
import socket
import sys
import time
from pathlib import Path
from typing import Callable, Iterable

import paramiko

from qnx_box.core.interactive import pump_interactive_channel


class DeployError(RuntimeError):
    """Raised when SSH, SFTP, deployment, or remote execution fails."""


class Deployer:
    """Deploy artifacts to QNX and execute remote commands over SSH."""

    def __init__(
        self,
        ssh_port: int,
        username: str = "qnxuser",
        password: str = "qnxuser",
        host: str = "127.0.0.1",
    ) -> None:
        self.host = host
        self.port = ssh_port
        self.username = username
        self.password = password
        self.client: paramiko.SSHClient | None = None
        self.sftp: paramiko.SFTPClient | None = None
        self.remote_dir: str | None = None

    def connect(self, timeout: float = 10.0) -> None:
        """Connect with Paramiko and discover the QNX home directory."""
        client = paramiko.SSHClient()
        client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
        try:
            client.connect(
                hostname=self.host,
                port=self.port,
                username=self.username,
                password=self.password,
                timeout=timeout,
                auth_timeout=timeout,
                banner_timeout=timeout,
            )
            _, stdout, stderr = client.exec_command("pwd", timeout=timeout)
            home = stdout.read().decode("utf-8", errors="replace").strip()
            error = stderr.read().decode("utf-8", errors="replace").strip()
            exit_status = stdout.channel.recv_exit_status()
            if exit_status != 0 or not home:
                raise DeployError(error or "Could not determine the remote home directory")

            self.remote_dir = f"{home.rstrip('/')}/qnx-box"
            self.client = client
            self.sftp = client.open_sftp()
            self._ensure_remote_directory()
        except (paramiko.SSHException, socket.timeout, OSError) as exc:
            client.close()
            raise DeployError(
                f"Could not connect to QNX SSH on {self.host}:{self.port}: {exc}"
            ) from exc

    def close(self) -> None:
        """Close SFTP and SSH resources."""
        if self.sftp is not None:
            self.sftp.close()
        if self.client is not None:
            self.client.close()
        self.sftp = None
        self.client = None

    def _ensure_remote_directory(self) -> None:
        if self.client is None or self.sftp is None or self.remote_dir is None:
            raise DeployError("Not connected to the QNX target")

        try:
            self.sftp.stat(self.remote_dir)
        except IOError:
            try:
                self.sftp.mkdir(self.remote_dir)
            except IOError as exc:
                raise DeployError(
                    f"Could not create remote staging directory {self.remote_dir}: {exc}"
                ) from exc

        _, _, stderr = self.client.exec_command(
            f"chmod 755 {shlex.quote(self.remote_dir)}",
            timeout=10,
        )
        error = stderr.read().decode("utf-8", errors="replace").strip()
        if error:
            raise DeployError(f"Could not set remote staging permissions: {error}")

    def _sftp_mkdirs(self, remote_path: str) -> None:
        if self.sftp is None:
            raise DeployError("Not connected to the QNX target")

        parts = remote_path.strip("/").split("/")
        current = ""
        for part in parts:
            current += f"/{part}"
            try:
                self.sftp.stat(current)
            except IOError:
                self.sftp.mkdir(current)

    def deploy(
        self,
        artifact_path: str | Path,
        bundle_dir: str | Path | None = None,
        agent_path: str | Path | None = None,
    ) -> dict[str, str]:
        """Upload an executable, shared libraries, and optional telemetry agent."""
        if self.sftp is None or self.remote_dir is None:
            raise DeployError("Not connected to the QNX target")

        artifact = Path(artifact_path).resolve()
        if not artifact.is_file():
            raise DeployError(f"Artifact not found: {artifact}")

        binary_name = artifact.name
        remote_binary = f"{self.remote_dir}/{binary_name}"
        remote_lib_dir = f"{self.remote_dir}/lib"
        try:
            self._sftp_mkdirs(remote_lib_dir)
            self.sftp.put(str(artifact), remote_binary)
            self.sftp.chmod(remote_binary, 0o755)

            if bundle_dir is not None:
                for library in sorted(Path(bundle_dir).glob("*")):
                    if library.is_file():
                        remote_library = f"{remote_lib_dir}/{library.name}"
                        self.sftp.put(str(library), remote_library)
                        self.sftp.chmod(remote_library, 0o755)

            remote_agent: str | None = None
            if agent_path is not None:
                remote_agent = self.deploy_agent(agent_path)
        except (OSError, IOError, paramiko.SSHException) as exc:
            raise DeployError(f"Could not upload artifacts to QNX: {exc}") from exc

        return {
            "remote_dir": self.remote_dir,
            "remote_binary": remote_binary,
            "remote_agent": remote_agent or "",
            "remote_lib_dir": remote_lib_dir,
        }

    def deploy_agent(self, agent_path: str | Path) -> str:
        """Upload the target agent and return its executable path."""
        if self.sftp is None or self.remote_dir is None:
            raise DeployError("Not connected to the QNX target")

        agent = Path(agent_path).resolve()
        if not agent.is_file():
            raise DeployError(f"Target agent not found: {agent}")
        remote_agent = f"{self.remote_dir}/{agent.name}"
        try:
            self.sftp.put(str(agent), remote_agent)
            self.sftp.chmod(remote_agent, 0o755)
        except (OSError, IOError, paramiko.SSHException) as exc:
            raise DeployError(f"Could not upload target agent to QNX: {exc}") from exc
        return remote_agent

    def execute(
        self,
        remote_binary: str,
        args: Iterable[str] = (),
        timeout_sec: float | None = 30.0,
        remote_lib_dir: str | None = None,
        interactive: bool = False,
        on_activity: Callable[[], None] | None = None,
        remote_agent: str | None = None,
    ) -> dict[str, object]:
        """Execute a remote binary, optionally wrapped by qnx-agent."""
        if self.client is None:
            raise DeployError("Not connected to the QNX target")

        arg_text = " ".join(shlex.quote(str(arg)) for arg in args)
        binary = shlex.quote(remote_binary)
        target_command = f"{binary} {arg_text}".rstrip()
        if remote_agent is not None:
            if self.sftp is None:
                raise DeployError("Not connected to the QNX target")
            telemetry_path = f"{remote_agent.rpartition('/')[0]}/telemetry.json"
            try:
                self.sftp.remove(telemetry_path)
            except OSError as exc:
                if exc.errno != errno.ENOENT:
                    raise DeployError(
                        f"Could not remove previous target telemetry: {exc}"
                    ) from exc
            except paramiko.SSHException as exc:
                raise DeployError(
                    f"Could not remove previous target telemetry: {exc}"
                ) from exc
            target_command = (
                f"{shlex.quote(remote_agent)} --exec {target_command}"
            )
        command = target_command
        if remote_lib_dir:
            command = (
                f"LD_LIBRARY_PATH={shlex.quote(remote_lib_dir)}"
                f"${{LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}} {command}"
            )

        try:
            stdin, stdout, stderr = self.client.exec_command(
                command,
                timeout=timeout_sec,
                get_pty=interactive,
            )
            if not interactive:
                stdin.close()
            channel = stdout.channel
            if interactive:
                try:
                    exit_status = pump_interactive_channel(
                        channel,
                        on_activity=on_activity,
                        timeout_sec=timeout_sec,
                    )
                except TimeoutError as exc:
                    raise DeployError(str(exc)) from exc
                return {
                    "exit_code": exit_status,
                    "stdout": "",
                    "stderr": "",
                    "interactive": True,
                }
            channel.settimeout(0.25)

            stdout_text: list[str] = []
            stderr_text: list[str] = []
            deadline = (
                time.monotonic() + timeout_sec
                if timeout_sec is not None
                else None
            )
            last_heartbeat = time.monotonic()
            timed_out = False

            while True:
                while channel.recv_ready():
                    stdout_text.append(
                        channel.recv(4096).decode("utf-8", errors="replace")
                    )
                while channel.recv_stderr_ready():
                    stderr_text.append(
                        channel.recv_stderr(4096).decode("utf-8", errors="replace")
                    )
                if channel.exit_status_ready():
                    break
                if deadline is not None and time.monotonic() >= deadline:
                    timed_out = True
                    channel.close()
                    break
                now = time.monotonic()
                if on_activity is not None and now - last_heartbeat >= 10:
                    on_activity()
                    last_heartbeat = now
                time.sleep(0.05)

            if timed_out:
                raise DeployError(
                    f"Remote command timed out after {timeout_sec:g} seconds"
                )
            exit_status = channel.recv_exit_status()
        except (paramiko.SSHException, socket.timeout) as exc:
            raise DeployError(f"Remote execution failed: {exc}") from exc

        output = "".join(stdout_text)
        error_output = "".join(stderr_text)

        return {
            "exit_code": exit_status,
            "stdout": output,
            "stderr": error_output,
            "interactive": False,
        }

    def shell(self, on_activity: Callable[[], None] | None = None) -> int:
        """Open an interactive SSH shell on the QNX target."""
        if self.client is None:
            raise DeployError("Not connected to the QNX target")
        if not hasattr(sys.stdin, "isatty") or not sys.stdin.isatty():
            raise DeployError("qnx-box shell requires an interactive terminal")

        try:
            channel = self.client.invoke_shell(
                term=os.environ.get("TERM", "vt100"),
            )
            return pump_interactive_channel(
                channel,
                on_activity=on_activity,
            )
        except (paramiko.SSHException, socket.timeout, OSError, TimeoutError) as exc:
            raise DeployError(f"Interactive SSH shell failed: {exc}") from exc

    def retrieve(
        self,
        remote_path: str,
        local_path: str | Path,
    ) -> bool:
        """Retrieve a remote telemetry or output file if it exists."""
        if self.sftp is None:
            raise DeployError("Not connected to the QNX target")

        local = Path(local_path)
        try:
            self.sftp.stat(remote_path)
            local.parent.mkdir(parents=True, exist_ok=True)
            self.sftp.get(remote_path, str(local))
            return True
        except IOError:
            return False

    def __enter__(self) -> "Deployer":
        self.connect()
        return self

    def __exit__(self, exc_type: object, exc: object, traceback: object) -> None:
        self.close()
