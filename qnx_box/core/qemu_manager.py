"""QEMU image and warm-VM lifecycle management."""

import ctypes
import json
import os
import platform
import re
import shlex
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import time
import uuid
from pathlib import Path
from typing import Any

from qnx_box.core.config import (
    ConfigError,
    configuration_fingerprint,
    discover_sdp,
    get_arch_tools,
    load_project,
    resolve_architecture,
)
from qnx_box.core.compilers.mac_docker import MacDockerCompiler
from qnx_box.core.mac_container import ContainerLease, release_vm_container


class QemuError(RuntimeError):
    """Raised when an image or VM cannot be prepared or stopped."""


def _auto_acceleration_args(
    architecture: str, extra_args: list[Any]
) -> list[str] | None:
    """Return KVM acceleration arguments for a Linux host, when safe.

    QEMU uses pure software emulation (TCG) unless an accelerator is
    requested. The x86_64 QNX guest's sshd crashes at startup on the
    emulated CPU, which lacks PCID support, so tests die waiting for SSH
    on Linux even though the guest itself is healthy. When the host is a
    Linux x86_64 machine with an accessible /dev/kvm, engage KVM with the
    host CPU model. Returns None, leaving the command untouched, on other
    host platforms, for other guest architectures, when /dev/kvm is not
    usable, or when the user already chose an accelerator, a CPU model or
    a machine in extra_qemu_args.
    """
    if platform.system() != "Linux":
        return None
    if architecture != "x86_64":
        return None
    if platform.machine().lower() not in {"x86_64", "amd64"}:
        return None
    kvm = Path("/dev/kvm")
    if not kvm.exists() or not os.access(kvm, os.R_OK | os.W_OK):
        return None
    tokens = [str(argument) for argument in extra_args]
    if any(token in {"-accel", "-cpu", "-machine"} for token in tokens):
        return None
    if any(token.startswith("accel=") for token in tokens):
        return None
    return ["-accel", "kvm", "-cpu", "host"]


class QemuManager:
    """Resolve QNX images and manage a single warm QEMU process."""

    def __init__(
        self,
        project_dir: str | Path | None = ".",
        state_path: str | Path | None = None,
        config: dict[str, Any] | None = None,
    ) -> None:
        self.project_dir = Path(project_dir).resolve() if project_dir else None
        self._mac_compiler: MacDockerCompiler | None = None
        self.config = (
            (config if config is not None else load_project(self.project_dir))
            if self.project_dir is not None
            else {}
        )
        self.architecture = (
            resolve_architecture(self.config) if self.config else ""
        )
        if self.architecture:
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

    def _read_state_for_operation(self) -> dict[str, Any]:
        try:
            data = json.loads(self.state_path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return {}
        except (OSError, json.JSONDecodeError) as exc:
            raise QemuError(f"Cannot safely read VM state {self.state_path}: {exc}") from exc
        if not isinstance(data, dict):
            raise QemuError(f"Invalid VM state in {self.state_path}; it was preserved.")
        if data and (
            isinstance(data.get("pid"), bool)
            or not isinstance(data.get("pid"), int)
            or data["pid"] <= 0
        ):
            raise QemuError(f"Invalid VM PID in {self.state_path}; state was preserved.")
        return data

    def _write_state(self, state: dict[str, Any]) -> None:
        temporary = self.state_path.with_suffix(".json.tmp")
        temporary.write_text(
            json.dumps(state, indent=2, sort_keys=True),
            encoding="utf-8",
        )
        temporary.replace(self.state_path)

    def _require_project(self) -> None:
        if self.project_dir is None or not self.config:
            raise QemuError("This VM operation requires a project with qnx.yaml")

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
            waited, _ = os.waitpid(pid, os.WNOHANG)
            if waited == pid:
                return False
        except ChildProcessError:
            pass
        try:
            os.kill(pid, 0)
            return True
        except (OSError, ProcessLookupError):
            return False

    @staticmethod
    def process_executable(pid: int) -> str | None:
        """Return a process executable path where the host exposes one."""
        if os.name == "nt":
            from ctypes import wintypes

            kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
            open_process = kernel32.OpenProcess
            open_process.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
            open_process.restype = wintypes.HANDLE
            query_image = kernel32.QueryFullProcessImageNameW
            query_image.argtypes = [
                wintypes.HANDLE,
                wintypes.DWORD,
                wintypes.LPWSTR,
                ctypes.POINTER(wintypes.DWORD),
            ]
            query_image.restype = wintypes.BOOL
            close_handle = kernel32.CloseHandle
            close_handle.argtypes = [wintypes.HANDLE]
            close_handle.restype = wintypes.BOOL
            handle = open_process(0x1000, False, pid)
            if not handle:
                return None
            try:
                size = wintypes.DWORD(32768)
                executable = ctypes.create_unicode_buffer(size.value)
                if not query_image(
                    handle,
                    0,
                    executable,
                    ctypes.byref(size),
                ):
                    return None
                return executable.value
            finally:
                close_handle(handle)

        executable_path = Path(f"/proc/{pid}/exe")
        try:
            return str(executable_path.resolve(strict=True))
        except OSError:
            try:
                result = subprocess.run(
                    ["ps", "-p", str(pid), "-o", "comm="],
                    capture_output=True,
                    text=True,
                    check=False,
                )
            except OSError:
                return None
            executable = result.stdout.strip()
            return executable or None

    @classmethod
    def is_qemu_process(
        cls,
        pid: int,
        expected_executable: str | None = None,
    ) -> bool:
        """Verify that a live PID belongs to a QEMU system emulator."""
        executable = cls.process_executable(pid)
        if not executable:
            return False
        if not Path(executable).name.lower().startswith("qemu-system-"):
            return False
        if expected_executable is not None:
            try:
                expected = str(Path(expected_executable).resolve())
                actual_path = Path(executable)
                actual = str(actual_path.resolve()) if actual_path.is_absolute() else executable
            except OSError:
                return False
            if (
                os.path.normcase(actual) != os.path.normcase(expected)
                and Path(actual).name.lower() != Path(expected).name.lower()
            ):
                return False
        return True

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
        self._require_project()
        state = self._read_state_for_operation()
        pid = state.get("pid")
        port = state.get("ssh_port")
        if isinstance(pid, int) and not isinstance(pid, bool) and self.is_pid_alive(pid):
            expected = configuration_fingerprint(self.project_dir, self.config)
            if (
                state.get("config_fingerprint") != expected
                or state.get("project_dir") != str(self.project_dir)
            ):
                raise QemuError(
                    "The running VM belongs to a different or changed configuration, "
                    "or predates configuration tracking. Stop it with `qnx-box stop` "
                    "and build again; it was not stopped automatically."
                )
            if not self.is_qemu_process(pid, state.get("qemu")):
                raise QemuError(
                    f"Cannot verify tracked VM process {pid}; its state was preserved."
                )
            if not isinstance(port, int) or not self.is_ssh_ready(port):
                raise QemuError(
                    "The tracked QEMU VM is running but SSH is not ready; "
                    "stop it explicitly before starting another VM."
                )
        if (
            isinstance(pid, int)
            and isinstance(port, int)
            and state.get("arch") == self.architecture
            and self.is_pid_alive(pid)
            and self.is_ssh_ready(port)
        ):
            now = time.time()
            state.setdefault("started_at", now)
            state.setdefault("last_activity", now)
            state["idle_timeout_min"] = self.config.get("target", {}).get(
                "idle_timeout_min",
                20,
            )
            state.setdefault("token", uuid.uuid4().hex)
            self._write_state(state)
            return state

        if state:
            container = state.get("container")
            token = state.get("token")
            if isinstance(container, dict) and isinstance(token, str):
                if (
                    isinstance(pid, int)
                    and self.is_pid_alive(pid)
                    and self.is_qemu_process(pid, state.get("qemu"))
                ):
                    raise QemuError(
                        "The tracked QEMU VM is still running but is not ready; "
                        "stop it before starting another VM"
                    )
                try:
                    release_vm_container(container, token)
                except (ConfigError, OSError) as exc:
                    raise QemuError(f"Could not release QNX container: {exc}") from exc
            self.state_path.unlink(missing_ok=True)
        return None

    def check_running_configuration(self) -> None:
        """Reject a build that would change the configuration of a live VM."""
        self._require_project()
        state = self._read_state_for_operation()
        pid = state.get("pid")
        if isinstance(pid, int) and not isinstance(pid, bool) and self.is_pid_alive(pid):
            if (
                not self.is_qemu_process(pid, state.get("qemu"))
                or state.get("project_dir") != str(self.project_dir)
                or state.get("config_fingerprint") != configuration_fingerprint(self.project_dir, self.config)
            ):
                raise QemuError(
                    "The running VM has a different or unverified configuration. "
                    "Stop it with `qnx-box stop` before building; it was not stopped automatically."
                )

    def require_built_configuration(self) -> None:
        self._require_project()
        if load_project(self.project_dir) != self.config:
            raise QemuError("qnx.yaml changed during the operation; build again.")
        record = self.project_dir / ".qnx-box" / "built-config.json"
        try:
            data = json.loads(record.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise QemuError("Build this project with `qnx-box build` before starting a VM.") from exc
        if not isinstance(data, dict) or data.get("fingerprint") != configuration_fingerprint(self.project_dir, self.config):
            raise QemuError("Configuration changed since the last successful build; run `qnx-box build` first.")

    def resolve_image(self) -> tuple[Path, Path]:
        """Resolve a configured image or create/cache the standard QEMU image."""
        self._require_project()
        configured = str(self.config.get("target", {}).get("image_path", "")).strip()
        if configured:
            image_path = Path(os.path.expandvars(configured)).expanduser()
            if not image_path.is_absolute():
                image_path = self.project_dir / image_path
            return self._resolve_image_files(image_path)

        cache_dir = Path.home() / ".qnx-box" / "images" / self.architecture
        return self._resolve_cached_image(cache_dir)

    def _resolve_image_files(self, image_path: Path) -> tuple[Path, Path]:
        if image_path.is_dir():
            disk = self._disk_path(image_path)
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

    def _disk_path(self, directory: Path) -> Path:
        vmdk = directory / "disk-qemu.vmdk"
        if platform.system() != "Darwin":
            return vmdk
        raw = directory / "disk-qemu"
        return raw if raw.is_file() else vmdk

    def _managed_disk_path(self, directory: Path) -> Path:
        raw = directory / "disk-qemu"
        descriptor = directory / "disk-qemu.vmdk"
        if platform.system() == "Darwin" and raw.is_file() and not descriptor.exists():
            return raw

        message = (
            f"Cannot safely use the cached QNX image in {directory}: "
            "expected a QNX-generated flat VMDK descriptor and its matching "
            "disk-qemu file. Preserve the image and inspect or back it up "
            "before rebuilding it."
        )
        if not raw.is_file() or not descriptor.is_file():
            raise QemuError(message)
        try:
            with descriptor.open("rb") as stream:
                data = stream.read(65537)
            if len(data) > 65536:
                raise QemuError(message)
            text = data.split(b"\0", 1)[0].decode("ascii")
            lines = [line.strip() for line in text.splitlines()]
            extents = [
                line for line in lines
                if re.match(r"^(?:RW|RDONLY|NOACCESS)\s", line)
            ]
            extent = (
                re.fullmatch(r'RW\s+(\d{1,19})\s+FLAT\s+"disk-qemu"\s+0', extents[0])
                if len(extents) == 1 else None
            )
            parent_ids = [line for line in lines if line.startswith("parentCID=")]
            valid = (
                lines
                and lines[0] == "# Disk DescriptorFile"
                and [line for line in lines if line.startswith("createType=")]
                == ['createType="monolithicFlat"']
                and [line for line in lines if line.startswith("isNativeSnapshot=")]
                == ['isNativeSnapshot="no"']
                and parent_ids
                and parent_ids[-1] == "parentCID=ffffffff"
                and not any(line.startswith("parentFileNameHint=") for line in lines)
                and extent is not None
                and int(extent.group(1)) > 0
                and raw.stat().st_size == int(extent.group(1)) * 512
            )
        except (OSError, UnicodeDecodeError) as exc:
            raise QemuError(f"{message} ({exc})") from exc
        if not valid:
            raise QemuError(message)
        return raw

    def _resolve_cached_image(self, cache_dir: Path) -> tuple[Path, Path]:
        kernel = cache_dir / "output" / "ifs.bin"
        if cache_dir.exists() and any(cache_dir.iterdir()):
            if not kernel.is_file():
                raise QemuError(
                    f"Incomplete cached QNX image in {cache_dir}; preserve and "
                    "inspect or back it up before rebuilding it."
                )
            disk = self._managed_disk_path(cache_dir / "output")
            return disk.resolve(), kernel.resolve()

        sdp_path = (
            None if platform.system() == "Darwin"
            else discover_sdp(self.project_dir, self.config)
        )
        self._build_image(cache_dir, sdp_path)
        disk = self._managed_disk_path(cache_dir / "output")
        if not disk.is_file() or not kernel.is_file():
            raise QemuError(
                f"mkqnximage did not create the cached image in {cache_dir}"
            )
        return disk.resolve(), kernel.resolve()

    def _build_image(self, cache_dir: Path, sdp_path: Path | None) -> None:
        """Build in an empty staging directory, then promote a complete image."""
        image_root = cache_dir.parent
        image_root.mkdir(parents=True, exist_ok=True)
        staging_root = (
            self.project_dir / ".qnx-box"
            if platform.system() == "Darwin" and self.project_dir is not None
            else image_root
        )
        staging_root.mkdir(parents=True, exist_ok=True)
        staging_dir = staging_root / f".{self.architecture}.staging-{uuid.uuid4().hex}"
        staging_dir.mkdir()
        build_command = (
            f'mkqnximage --type=qemu --arch={self.architecture} '
            '--ssh-ident=none --sshd-pregen=yes --noprompt --build'
        )

        try:
            if platform.system() == "Windows":
                if sdp_path is None:
                    raise QemuError("QNX SDP is unavailable")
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
            elif platform.system() == "Darwin":
                if self.project_dir is None:
                    raise QemuError("Image generation requires a project")
                compiler = getattr(self, "_mac_compiler", None)
                if compiler is None:
                    compiler = MacDockerCompiler(self.config)
                relative = staging_dir.relative_to(self.project_dir)

                process = compiler.run(
                    self.project_dir,
                    f"cd {shlex.quote(str(relative))} && {build_command}",
                )
            else:
                if sdp_path is None:
                    raise QemuError("QNX SDP is unavailable")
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

            staged_disk = self._managed_disk_path(staging_dir / "output")
            staged_kernel = staging_dir / "output" / "ifs.bin"
            if not staged_disk.is_file() or not staged_kernel.is_file():
                raise QemuError(
                    "mkqnximage succeeded but did not create "
                    "a QNX disk image and output/ifs.bin"
                )

            if cache_dir.exists():
                try:
                    cache_dir.rmdir()
                except OSError as exc:
                    raise QemuError(
                        f"Cannot publish QNX image: {cache_dir} is not empty "
                        "or cannot be removed; existing data was preserved."
                    ) from exc
            if platform.system() == "Darwin":
                publish_dir = image_root / f".{self.architecture}.publish-{uuid.uuid4().hex}"
                try:
                    publish_output = publish_dir / "output"
                    publish_output.mkdir(parents=True)
                    shutil.copy2(staged_disk, publish_output / staged_disk.name)
                    shutil.copy2(staged_kernel, publish_output / staged_kernel.name)
                    publish_dir.replace(cache_dir)
                finally:
                    if publish_dir.exists():
                        shutil.rmtree(publish_dir)
            else:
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
        self.check_running_configuration()
        self.require_built_configuration()
        docker = self.config.get("docker", {})
        configured = (
            isinstance(docker, dict) and docker.get("container")
        ) or os.environ.get("QNX_BOX_DOCKER_CONTAINER")
        if platform.system() == "Darwin" and configured:
            try:
                compiler = MacDockerCompiler(self.config)
                with ContainerLease(compiler) as lease:
                    self._mac_compiler = compiler
                    prior = self._read_state()
                    prior_container = prior.get("container")
                    if (
                        isinstance(prior_container, dict)
                        and prior_container.get("id") != lease.container_id
                        and isinstance(prior.get("pid"), int)
                        and self.is_pid_alive(prior["pid"])
                    ):
                        raise QemuError("The running VM belongs to a different QNX container")
                    state = self._start_vm(ssh_timeout_sec, poll_interval_sec)
                    retained = None
                    try:
                        retained = lease.retain_for_vm(str(state["token"]))
                        state["container"] = retained
                        self._write_state(state)
                    except (ConfigError, OSError):
                        if retained:
                            release_vm_container(retained, str(state["token"]))
                        if prior.get("token") != state.get("token"):
                            self.stop_vm()
                        raise
                    return state
            except (ConfigError, OSError) as exc:
                raise QemuError(str(exc)) from exc
        return self._start_vm(ssh_timeout_sec, poll_interval_sec)

    def _start_vm(
        self,
        ssh_timeout_sec: float,
        poll_interval_sec: float,
    ) -> dict[str, Any]:
        self._require_project()
        reused = self.reuse_or_clear_state()
        if reused is not None:
            try:
                self._ensure_watchdog(reused)
            except QemuError:
                self.stop_vm()
                raise
            return reused

        disk, kernel = self.resolve_image()
        port = self.allocate_port()
        monitor_port = self.allocate_port()
        while monitor_port == port:
            monitor_port = self.allocate_port()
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
        acceleration = _auto_acceleration_args(self.architecture, extra_args)

        log_dir = Path.home() / ".qnx-box" / "logs"
        log_dir.mkdir(parents=True, exist_ok=True)
        log_path = log_dir / f"qemu-{self.architecture}.log"
        serial_log_path = log_dir / f"qemu_serial-{uuid.uuid4().hex}.log"

        disk_format = ""
        disk_path = str(disk)
        configured_image = str(target_config.get("image_path", "")).strip()
        if disk.name == "disk-qemu" and not configured_image:
            disk_format = ",format=raw"
            disk_path = disk_path.replace(",", ",,")
        if platform.system() == "Darwin":
            if not disk_format:
                disk_path = disk_path.replace(",", ",,")
            if disk.name == "disk-qemu" and not disk_format:
                disk_format = ",format=raw"
            elif disk.suffix.lower() == ".vmdk":
                disk_format = ",format=vmdk"

        if self.architecture == "aarch64le":
            machine_args = [
                "-machine",
                "virt-5.2",
                "-cpu",
                "cortex-a57",
                "-smp",
                str(cpus),
            ]
            disk_args = [
                "-drive",
                f"file={disk_path}{disk_format},if=none,id=drv0",
                "-device",
                "virtio-blk-device,drive=drv0",
            ]
            network_device = "virtio-net-device"
            random_args = [
                "-object",
                "rng-builtin,id=rng0",
                "-device",
                "virtio-rng-device,rng=rng0",
            ]
        else:
            if acceleration is not None:
                machine_args = [*acceleration, "-smp", str(cpus)]
            else:
                machine_args = ["-smp", str(cpus), "-cpu", "max"]
            disk_args = [
                "-drive",
                f"file={disk_path}{disk_format},if=ide,id=drv0",
            ]
            network_device = "virtio-net-pci"
            random_args = []

        # QNX boots from ifs.bin while the disk holds the writable image.
        command = [
            qemu,
            *machine_args,
            "-m",
            memory,
            *disk_args,
            "-kernel",
            str(kernel),
            "-nographic",
            "-monitor",
            f"tcp:127.0.0.1:{monitor_port},server=on,wait=off",
            "-serial",
            f"file:{serial_log_path}",
            "-netdev",
            f"user,id=net0,hostfwd=tcp:127.0.0.1:{port}-:22",
            "-device",
            f"{network_device},netdev=net0",
            *random_args,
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

        now = time.time()
        idle_timeout = self.config.get("target", {}).get("idle_timeout_min", 20)
        state = {
            "pid": process.pid,
            "qemu": str(Path(qemu).resolve()),
            "ssh_port": port,
            "monitor_port": monitor_port,
            "arch": self.architecture,
            "project_dir": str(self.project_dir),
            "config_fingerprint": configuration_fingerprint(self.project_dir, self.config),
            "image": str(disk),
            "log": str(log_path),
            "serial_log": str(serial_log_path),
            "started_at": now,
            "last_activity": now,
            "idle_timeout_min": idle_timeout,
            "token": uuid.uuid4().hex,
        }
        self._write_state(state)

        deadline = time.monotonic() + ssh_timeout_sec
        while time.monotonic() < deadline:
            return_code = process.poll()
            if return_code is not None:
                self.state_path.unlink(missing_ok=True)
                raise QemuError(
                    "QEMU exited with code "
                    f"{return_code} before SSH became ready; "
                    f"see {log_path} and {serial_log_path}"
                )
            if self.is_ssh_ready(port, process=process):
                try:
                    self._ensure_watchdog(state)
                except QemuError:
                    self.stop_vm()
                    raise
                return state
            time.sleep(poll_interval_sec)

        self.stop_vm()
        raise QemuError(
            f"Timed out waiting for QEMU SSH on port {port}; "
            f"see {log_path} and {serial_log_path}"
        )

    @staticmethod
    def _request_monitor_quit(port: int, timeout: float = 1.0) -> bool:
        try:
            with socket.create_connection(
                ("127.0.0.1", port),
                timeout=timeout,
            ) as monitor:
                monitor.settimeout(timeout)
                try:
                    monitor.recv(1024)
                except socket.timeout:
                    pass
                monitor.sendall(b"quit\n")
            return True
        except OSError:
            return False

    @classmethod
    def stop_state_vm(
        cls,
        state_path: str | Path,
        expected_token: str | None = None,
        timeout_sec: float = 5.0,
    ) -> bool:
        """Stop the tracked VM, refusing to act on a replaced VM state."""
        path = Path(state_path).resolve()
        try:
            state = json.loads(path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return False
        except (OSError, json.JSONDecodeError) as exc:
            raise QemuError(f"Could not read VM state at {path}: {exc}") from exc

        if not isinstance(state, dict):
            raise QemuError(f"Invalid VM state in {path}")
        if expected_token is not None and state.get("token") != expected_token:
            return False

        pid = state.get("pid")
        stopped = False
        if not isinstance(pid, int) or isinstance(pid, bool):
            raise QemuError(f"VM state in {path} has an invalid PID")

        manager = object.__new__(cls)
        if manager.is_pid_alive(pid):
            if not cls.is_qemu_process(pid, state.get("qemu")):
                raise QemuError(
                    f"Refusing to stop PID {pid}: it is not the tracked QEMU executable"
                )
            monitor_port = state.get("monitor_port")
            if isinstance(monitor_port, int):
                cls._request_monitor_quit(monitor_port)
            deadline = time.monotonic() + timeout_sec
            while time.monotonic() < deadline and manager.is_pid_alive(pid):
                time.sleep(0.1)

            if manager.is_pid_alive(pid):
                if not cls.is_qemu_process(pid, state.get("qemu")):
                    raise QemuError(
                        f"Refusing to terminate PID {pid}: it is no longer QEMU"
                    )
                try:
                    os.kill(pid, signal.SIGTERM)
                except OSError as exc:
                    raise QemuError(
                        f"Could not stop QEMU process {pid}: {exc}"
                    ) from exc
                deadline = time.monotonic() + 2.0
                while time.monotonic() < deadline and manager.is_pid_alive(pid):
                    time.sleep(0.1)

            if manager.is_pid_alive(pid):
                raise QemuError(f"QEMU process {pid} did not stop")
            stopped = True

        container = state.get("container")
        if isinstance(container, dict) and isinstance(state.get("token"), str):
            try:
                release_vm_container(container, state["token"])
            except (ConfigError, OSError) as exc:
                raise QemuError(f"Could not release QNX container: {exc}") from exc
        path.unlink(missing_ok=True)
        return stopped

    def stop_vm(self) -> bool:
        """Stop the tracked QEMU process and clear warm state."""
        return self.stop_state_vm(self.state_path)

    def status(self) -> dict[str, Any]:
        """Inspect the global VM state without requiring a project config."""
        state = self._read_state()
        pid = state.get("pid")
        if not isinstance(pid, int) or isinstance(pid, bool) or pid <= 0:
            if self.state_path.exists():
                self.state_path.unlink(missing_ok=True)
            return {"status": "stopped"}

        if not self.is_pid_alive(pid) or not self.is_qemu_process(
            pid,
            state.get("qemu"),
        ):
            container = state.get("container")
            token = state.get("token")
            if isinstance(container, dict) and isinstance(token, str):
                try:
                    release_vm_container(container, token)
                except (ConfigError, OSError) as exc:
                    raise QemuError(f"Could not release QNX container: {exc}") from exc
            self.state_path.unlink(missing_ok=True)
            return {"status": "stopped"}

        now = time.time()
        started_at = state.get("started_at")
        last_activity = state.get("last_activity")
        return {
            "status": "running",
            "ssh_ready": (
                isinstance(state.get("ssh_port"), int)
                and self.is_ssh_ready(state["ssh_port"])
            ),
            "pid": pid,
            "ssh_port": state.get("ssh_port"),
            "arch": state.get("arch", "unknown"),
            "uptime_sec": max(0, int(now - started_at))
            if isinstance(started_at, (int, float))
            else None,
            "idle_sec": max(0, int(now - last_activity))
            if isinstance(last_activity, (int, float))
            else None,
            "idle_timeout_min": state.get("idle_timeout_min", 20),
        }

    def touch_activity(self, token: str | None = None) -> bool:
        """Refresh the VM activity timestamp if the state still matches."""
        state = self._read_state()
        if not state or (token is not None and state.get("token") != token):
            return False
        state["last_activity"] = time.time()
        self._write_state(state)
        return True

    def _ensure_watchdog(self, state: dict[str, Any]) -> None:
        timeout_min = state.get("idle_timeout_min", 20)
        if not isinstance(timeout_min, (int, float)) or timeout_min <= 0:
            return
        watchdog_pid = state.get("watchdog_pid")
        if isinstance(watchdog_pid, int) and self.is_pid_alive(watchdog_pid):
            return

        log_dir = Path.home() / ".qnx-box" / "logs"
        log_dir.mkdir(parents=True, exist_ok=True)
        watchdog_log = log_dir / "vm-watchdog.log"
        command = [
            sys.executable,
            "-m",
            "qnx_box.core.vm_watchdog",
            str(self.state_path),
            str(state["token"]),
        ]
        options: dict[str, Any] = {
            "stdin": subprocess.DEVNULL,
            "stdout": watchdog_log.open("a", encoding="utf-8"),
            "stderr": subprocess.STDOUT,
        }
        if os.name == "nt":
            options["creationflags"] = (
                subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP
            )
        else:
            options["start_new_session"] = True
        try:
            watchdog = subprocess.Popen(command, **options)
        except OSError as exc:
            options["stdout"].close()
            raise QemuError(f"Could not start VM idle watchdog: {exc}") from exc
        options["stdout"].close()
        state["watchdog_pid"] = watchdog.pid
        state["watchdog_log"] = str(watchdog_log)
        self._write_state(state)

    def ensure_vm(self) -> dict[str, Any]:
        """Ensure VM availability and return its warm-state information."""
        return self.start_vm()
