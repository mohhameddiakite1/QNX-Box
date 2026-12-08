"""QEMU image and warm-VM lifecycle management."""

import ctypes
import json
import os
import platform
import shutil
import signal
import socket
import subprocess
import tempfile
import time
import uuid
from pathlib import Path
from typing import Any

from qnx_box.core.config import (
    discover_sdp,
    get_arch_tools,
    load_project,
    resolve_architecture,
)


class QemuError(RuntimeError):
    """Raised when an image or VM cannot be prepared or stopped."""


class QemuManager:
    """Resolve QNX images and manage a single warm QEMU process."""

    def __init__(
        self,
        project_dir: str | Path = ".",
        state_path: str | Path | None = None,
    ) -> None:
        self.project_dir = Path(project_dir).resolve()
        self.config = load_project(self.project_dir)
        self.architecture = resolve_architecture(self.config)
        get_arch_tools(self.architecture)

        if state_path is None:
            state_path = Path.home() / ".qnx-box" / "state.json"
        self.state_path = Path(state_path).resolve()
        self.state_path.parent.mkdir(parents=True, exist_ok=True)

    def _read_state(self) -> dict[str, Any]:
        if not self.state_path.is_file():
            return {}
        try:
            state = json.loads(self.state_path.read_text(encoding="utf-8"))
            return state if isinstance(state, dict) else {}
        except (OSError, json.JSONDecodeError):
            return {}

    def _write_state(self, state: dict[str, Any]) -> None:
        temporary = self.state_path.with_suffix(".json.tmp")
        temporary.write_text(
            json.dumps(state, indent=2, sort_keys=True),
            encoding="utf-8",
        )
        temporary.replace(self.state_path)

    def allocate_port(self) -> int:
        """Allocate an ephemeral local port for guest SSH forwarding."""
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
            listener.bind(("127.0.0.1", 0))
            return int(listener.getsockname()[1])

    def is_pid_alive(self, pid: int) -> bool:
        """Check whether a process PID is currently running."""
        if pid <= 0:
            return False
        if os.name == "nt":
            kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
            open_process = kernel32.OpenProcess
            open_process.argtypes = [ctypes.c_ulong, ctypes.c_int, ctypes.c_ulong]
            open_process.restype = ctypes.c_void_p
            wait_for_single_object = kernel32.WaitForSingleObject
            wait_for_single_object.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
            wait_for_single_object.restype = ctypes.c_ulong
            close_handle = kernel32.CloseHandle
            close_handle.argtypes = [ctypes.c_void_p]
            close_handle.restype = ctypes.c_int

            handle = open_process(0x00100000, False, pid)
            if not handle:
                return False
            try:
                return wait_for_single_object(handle, 0) == 0x00000102
            finally:
                close_handle(handle)

        try:
            os.kill(pid, 0)
            return True
        except (OSError, ProcessLookupError):
            return False

    def is_ssh_ready(
        self,
        port: int,
        timeout: float = 1.0,
        process: subprocess.Popen[bytes] | None = None,
    ) -> bool:
        """Check that the forwarded guest port presents an SSH banner."""
        if process is not None and process.poll() is not None:
            return False
        try:
            with socket.create_connection(
                ("127.0.0.1", port), timeout=timeout
            ) as connection:
                connection.settimeout(timeout)
                with connection.makefile("rb") as stream:
                    banner = stream.readline(256)
            return (
                banner.startswith(b"SSH-2.0-")
                and (process is None or process.poll() is None)
            )
        except OSError:
            return False

    def reuse_or_clear_state(self) -> dict[str, Any] | None:
        """Reuse a live VM for this architecture, otherwise clear stale state."""
        state = self._read_state()
        pid = state.get("pid")
        port = state.get("ssh_port")
        if (
            isinstance(pid, int)
            and isinstance(port, int)
            and state.get("arch") == self.architecture
            and self.is_pid_alive(pid)
            and self.is_ssh_ready(port)
        ):
            return state

        if state:
            self.state_path.unlink(missing_ok=True)
        return None

    def resolve_image(self) -> tuple[Path, Path]:
        """Resolve a configured image or create/cache the standard QEMU image."""
        configured = str(self.config.get("target", {}).get("image_path", "")).strip()
        if configured:
            image_path = Path(os.path.expandvars(configured)).expanduser()
            if not image_path.is_absolute():
                image_path = self.project_dir / image_path
            return self._resolve_image_files(image_path)

        cache_dir = Path.home() / ".qnx-box" / "images" / self.architecture
        cache_dir.mkdir(parents=True, exist_ok=True)
        return self._resolve_cached_image(cache_dir)

    def _resolve_image_files(self, image_path: Path) -> tuple[Path, Path]:
        if image_path.is_dir():
            disk = image_path / "disk-qemu.vmdk"
            kernel = image_path / "ifs.bin"
        elif image_path.is_file():
            disk = image_path.resolve()
            kernel = disk.parent / "ifs.bin"
        else:
            disk = image_path / "disk-qemu.vmdk"
            kernel = image_path / "ifs.bin"

        if not disk.is_file():
            raise QemuError(f"QNX disk image not found: {disk}")
        if not kernel.is_file():
            raise QemuError(f"QNX kernel image not found: {kernel}")
        return disk.resolve(), kernel.resolve()

    def _resolve_cached_image(self, cache_dir: Path) -> tuple[Path, Path]:
        disk = cache_dir / "output" / "disk-qemu.vmdk"
        kernel = cache_dir / "output" / "ifs.bin"
        if disk.is_file() and kernel.is_file():
            return disk.resolve(), kernel.resolve()

        if cache_dir.exists():
            shutil.rmtree(cache_dir)

        sdp_path = discover_sdp(self.project_dir, self.config)
        self._build_image(cache_dir, sdp_path)
        if not disk.is_file() or not kernel.is_file():
            raise QemuError(
                f"mkqnximage did not create the cached image in {cache_dir}"
            )
        return disk.resolve(), kernel.resolve()

    def _build_image(self, cache_dir: Path, sdp_path: Path) -> None:
        """Build in an empty staging directory, then promote a complete image."""
        image_root = cache_dir.parent
        image_root.mkdir(parents=True, exist_ok=True)
        staging_dir = image_root / f".{self.architecture}.staging-{uuid.uuid4().hex}"
        staging_dir.mkdir()
        build_command = (
            f'mkqnximage --type=qemu --arch={self.architecture} '
            '--ssh-ident=none --sshd-pregen=yes --noprompt --build'
        )

        try:
            if platform.system() == "Windows":
                env_bat = sdp_path / "qnxsdp-env.bat"
                if not env_bat.is_file():
                    raise QemuError(f"Missing QNX SDP environment script: {env_bat}")
                # Keep the helper script outside staging so mkqnximage sees an empty cwd.
                with tempfile.NamedTemporaryFile(
                    mode="w",
                    suffix=".bat",
                    encoding="utf-8",
                    delete=False,
                ) as batch:
                    batch.write(
                        f'@echo off\r\ncall "{env_bat}" >nul\r\n'
                        f'@echo off\r\n{build_command}\r\n'
                    )
                    batch_path = Path(batch.name)
                try:
                    process = subprocess.run(
                        ["cmd.exe", "/d", "/c", str(batch_path)],
                        cwd=str(staging_dir),
                        capture_output=True,
                        text=True,
                        check=False,
                    )
                finally:
                    batch_path.unlink(missing_ok=True)
            else:
                env_script = sdp_path / "qnxsdp-env.sh"
                if not env_script.is_file():
                    raise QemuError(f"Missing QNX SDP environment script: {env_script}")
                process = subprocess.run(
                    ["bash", "-lc", f'source "{env_script}" && {build_command}'],
                    cwd=str(staging_dir),
                    capture_output=True,
                    text=True,
                    check=False,
                )

            if process.stdout:
                print(process.stdout, end="")
            if process.stderr:
                print(process.stderr, end="")
            if process.returncode != 0:
                raise QemuError(
                    f"mkqnximage failed with exit code {process.returncode}"
                )

            staged_disk = staging_dir / "output" / "disk-qemu.vmdk"
            staged_kernel = staging_dir / "output" / "ifs.bin"
            if not staged_disk.is_file() or not staged_kernel.is_file():
                raise QemuError(
                    "mkqnximage succeeded but did not create "
                    "output/disk-qemu.vmdk and output/ifs.bin"
                )

            if cache_dir.exists():
                shutil.rmtree(cache_dir)
            staging_dir.replace(cache_dir)
        finally:
            if staging_dir.exists():
                shutil.rmtree(staging_dir)

    def start_vm(
        self,
        ssh_timeout_sec: float = 120.0,
        poll_interval_sec: float = 0.5,
    ) -> dict[str, Any]:
        """Start or reuse a VM and return its PID and forwarded SSH port."""
        reused = self.reuse_or_clear_state()
        if reused is not None:
            return reused

        disk, kernel = self.resolve_image()
        port = self.allocate_port()
        target = get_arch_tools(self.architecture)
        qemu = shutil.which(target["qemu"])
        if qemu is None:
            raise QemuError(
                f"Could not find QEMU executable '{target['qemu']}' on PATH"
            )

        target_config = self.config["target"]
        cpus = int(target_config.get("cpus", 2))
        memory = str(target_config.get("memory", "1G"))
        extra_args = target_config.get("extra_qemu_args", [])
        if not isinstance(extra_args, list):
            extra_args = []

        log_dir = Path.home() / ".qnx-box" / "logs"
        log_dir.mkdir(parents=True, exist_ok=True)
        log_path = log_dir / f"qemu-{self.architecture}.log"
        serial_log_path = log_dir / "qemu_serial.log"

        # QNX boots from ifs.bin while disk-qemu.vmdk holds the writable image.
        command = [
            qemu,
            "-smp",
            str(cpus),
            "-cpu",
            "max",
            "-m",
            memory,
            "-drive",
            f"file={disk},if=ide,id=drv0",
            "-kernel",
            str(kernel),
            "-nographic",
            "-monitor",
            "none",
            "-serial",
            f"file:{serial_log_path}",
            "-netdev",
            f"user,id=net0,hostfwd=tcp:127.0.0.1:{port}-:22",
            "-device",
            "virtio-net-pci,netdev=net0",
            *[str(argument) for argument in extra_args],
        ]

        with log_path.open("ab") as log_file:
            process = subprocess.Popen(
                command,
                stdin=subprocess.DEVNULL,
                stdout=log_file,
                stderr=subprocess.STDOUT,
                cwd=str(disk.parent),
            )

        state = {
            "pid": process.pid,
            "ssh_port": port,
            "arch": self.architecture,
            "image": str(disk),
            "log": str(log_path),
        }
        self._write_state(state)

        deadline = time.monotonic() + ssh_timeout_sec
        while time.monotonic() < deadline:
            return_code = process.poll()
            if return_code is not None:
                self.state_path.unlink(missing_ok=True)
                raise QemuError(
                    "QEMU exited with code "
                    f"{return_code} before SSH became ready; see {log_path}"
                )
            if self.is_ssh_ready(port, process=process):
                return state
            time.sleep(poll_interval_sec)

        self.stop_vm()
        raise QemuError(
            f"Timed out waiting for QEMU SSH on port {port}; see {log_path}"
        )

    def stop_vm(self) -> bool:
        """Stop the tracked QEMU process and clear warm state."""
        state = self._read_state()
        pid = state.get("pid")
        stopped = False
        if isinstance(pid, int) and self.is_pid_alive(pid):
            try:
                os.kill(pid, signal.SIGTERM)
                stopped = True
                for _ in range(20):
                    if not self.is_pid_alive(pid):
                        break
                    time.sleep(0.1)
                if self.is_pid_alive(pid):
                    os.kill(pid, getattr(signal, "SIGKILL", signal.SIGTERM))
            except (OSError, ProcessLookupError):
                stopped = False

        self.state_path.unlink(missing_ok=True)
        return stopped

    def ensure_vm(self) -> dict[str, Any]:
        """Ensure VM availability and return its warm-state information."""
        return self.start_vm()
