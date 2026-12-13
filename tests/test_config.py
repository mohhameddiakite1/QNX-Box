import os
import contextlib
import io
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import yaml

from qnx_box.core.config import (
    ConfigError,
    configure_docker_container,
    discover_sdp,
    get_arch_tools,
    init_project,
    load_project,
    resolve_architecture,
)
from qnx_box.cli import main
from qnx_box.core.compilers.windows import WindowsCompiler
from qnx_box.core.bundler import parse_needed_entries
from qnx_box.core.build import _prepare_build_command
from qnx_box.core.qemu_manager import QemuError, QemuManager
from qnx_box.core.deployer import Deployer, DeployError
from qnx_box.core.orchestrator import run_project, test_project
from qnx_box.core.target_agent import TargetAgentError, find_target_agent


class ConfigTests(unittest.TestCase):
    def _make_run_project(self, temp_dir: str) -> Path:
        project = Path(temp_dir)
        (project / "qnx.yaml").write_text(
            """
project:
  name: run-test
target:
  arch: x86_64
  cpus: 2
  memory: 1G
  extra_qemu_args: []
  image_path: ""
sdp:
  path: ""
build:
  system: single-file
  cmd: qcc main.c -o app
  artifact: app
run:
  cmd: ./app --run
  test_cmd: ./app --test
  timeout_sec: 30
""".strip(),
            encoding="utf-8",
        )
        return project

    def test_run_project_preserves_target_exit_code(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            project = self._make_run_project(temp_dir)
            agent = project / "target-agent" / "bin" / "qnx-agent"
            agent.parent.mkdir(parents=True)
            agent.write_bytes(b"agent")
            build_result = {
                "artifact": str(project / "app"),
                "bundle_dir": str(project / ".qnx-box" / "bundle" / "lib"),
                "bundled_libraries": [],
            }
            fake_manager = unittest.mock.MagicMock()
            fake_manager.ensure_vm.return_value = {
                "pid": 123,
                "ssh_port": 2222,
                "arch": "x86_64",
            }
            fake_deployer = unittest.mock.MagicMock()
            fake_deployer.deploy.return_value = {
                "remote_dir": "/home/qnxuser/qnx-box",
                "remote_binary": "/home/qnxuser/qnx-box/app",
                "remote_agent": "/home/qnxuser/qnx-box/qnx-agent",
                "remote_lib_dir": "/home/qnxuser/qnx-box/lib",
            }
            fake_deployer.execute.return_value = {
                "exit_code": 17,
                "stdout": "run output",
                "stderr": "",
            }
            fake_deployer.retrieve.return_value = False

            with (
                patch(
                    "qnx_box.core.orchestrator.build_project",
                    return_value=build_result,
                ),
                patch(
                    "qnx_box.core.orchestrator.QemuManager",
                    return_value=fake_manager,
                ),
                patch(
                    "qnx_box.core.orchestrator.Deployer",
                    return_value=fake_deployer,
                ),
            ):
                result = run_project(project)

            self.assertEqual(result["exit_code"], 17)
            self.assertFalse(result["success"])
            self.assertEqual(result["stdout"], "run output")
            fake_deployer.execute.assert_called_once()
            self.assertEqual(
                fake_deployer.execute.call_args.kwargs["remote_agent"],
                "/home/qnxuser/qnx-box/qnx-agent",
            )
            fake_deployer.close.assert_called_once()
            fake_manager.stop_vm.assert_not_called()

    def test_target_agent_discovery_uses_architecture_specific_filename(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            project = Path(temp_dir)
            arm_agent = project / "target-agent" / "bin" / "qnx-agent-aarch64le"
            arm_agent.parent.mkdir(parents=True)
            arm_agent.write_bytes(b"agent")

            self.assertEqual(
                find_target_agent(project, "aarch64le"),
                arm_agent.resolve(),
            )
            self.assertIsNone(find_target_agent(project, "x86_64"))

    def test_run_continues_without_agent_and_does_not_read_old_telemetry(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            project = self._make_run_project(temp_dir)
            build_result = {
                "artifact": str(project / "app"),
                "bundle_dir": str(project / ".qnx-box" / "bundle" / "lib"),
                "bundled_libraries": [],
                "sdp": str(project / "sdp"),
            }
            fake_manager = unittest.mock.MagicMock()
            fake_manager.ensure_vm.return_value = {"ssh_port": 2222}
            fake_deployer = unittest.mock.MagicMock()
            fake_deployer.deploy.return_value = {
                "remote_dir": "/home/qnxuser/qnx-box",
                "remote_binary": "/home/qnxuser/qnx-box/app",
                "remote_agent": "",
                "remote_lib_dir": "/home/qnxuser/qnx-box/lib",
            }
            fake_deployer.execute.return_value = {
                "exit_code": 0,
                "stdout": "app succeeded",
                "stderr": "",
            }

            with (
                patch(
                    "qnx_box.core.orchestrator.build_project",
                    return_value=build_result,
                ),
                patch(
                    "qnx_box.core.orchestrator.QemuManager",
                    return_value=fake_manager,
                ),
                patch(
                    "qnx_box.core.orchestrator.Deployer",
                    return_value=fake_deployer,
                ),
                patch(
                    "qnx_box.core.orchestrator.ensure_target_agent",
                    side_effect=TargetAgentError("qcc variant unavailable"),
                ),
            ):
                result = run_project(project)

            self.assertTrue(result["success"])
            self.assertEqual(result["stdout"], "app succeeded")
            self.assertIsNone(result["telemetry"])
            self.assertIn("qcc variant unavailable", result["telemetry_warning"])
            self.assertIn("running the application directly", result["telemetry_warning"])
            fake_deployer.deploy.assert_called_once_with(
                artifact_path=build_result["artifact"],
                bundle_dir=build_result["bundle_dir"],
                agent_path=None,
            )
            fake_deployer.retrieve.assert_not_called()
            self.assertIsNone(
                fake_deployer.execute.call_args.kwargs["remote_agent"]
            )

    def test_run_cli_prints_target_output_once(self):
        result = {
            "exit_code": 0,
            "stdout": "Hello from QNX 8.0\n",
            "stderr": "",
            "telemetry": None,
        }
        with (
            patch("qnx_box.core.orchestrator.run_project", return_value=result),
            patch("builtins.print") as print_mock,
        ):
            self.assertEqual(main(["run"]), 0)

        print_mock.assert_called_once_with(result["stdout"], end="")

    def test_run_cli_reports_missing_telemetry_reason(self):
        result = {
            "exit_code": 0,
            "stdout": "app succeeded\n",
            "stderr": "",
            "telemetry": None,
            "telemetry_warning": (
                "Telemetry unavailable: qcc variant unavailable; "
                "running the application directly."
            ),
        }
        with (
            patch("qnx_box.core.orchestrator.run_project", return_value=result),
            patch("builtins.print") as print_mock,
        ):
            self.assertEqual(main(["run"]), 0)

        print_mock.assert_any_call(result["telemetry_warning"])

    def test_test_project_stops_vm_without_ci_flag(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            project = self._make_run_project(temp_dir)
            build_result = {
                "artifact": str(project / "app"),
                "bundle_dir": str(project / ".qnx-box" / "bundle" / "lib"),
                "bundled_libraries": [],
            }
            fake_manager = unittest.mock.MagicMock()
            fake_manager.ensure_vm.return_value = {
                "pid": 123,
                "ssh_port": 2222,
                "arch": "x86_64",
            }
            fake_deployer = unittest.mock.MagicMock()
            fake_deployer.deploy.return_value = {
                "remote_dir": "/home/qnxuser/qnx-box",
                "remote_binary": "/home/qnxuser/qnx-box/app",
                "remote_lib_dir": "/home/qnxuser/qnx-box/lib",
            }
            fake_deployer.execute.return_value = {
                "exit_code": 0,
                "stdout": "",
                "stderr": "",
            }
            fake_deployer.retrieve.return_value = False

            with (
                patch(
                    "qnx_box.core.orchestrator.build_project",
                    return_value=build_result,
                ),
                patch(
                    "qnx_box.core.orchestrator.QemuManager",
                    return_value=fake_manager,
                ),
                patch(
                    "qnx_box.core.orchestrator.Deployer",
                    return_value=fake_deployer,
                ),
            ):
                result = test_project(project)

            self.assertTrue(result["success"])
            fake_manager.stop_vm.assert_called_once()
            fake_deployer.close.assert_called_once()
            self.assertIsNone(
                fake_deployer.execute.call_args.kwargs["timeout_sec"]
            )

    def test_test_project_uses_configured_hard_timeout(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            project = self._make_run_project(temp_dir)
            config_path = project / "qnx.yaml"
            config_path.write_text(
                config_path.read_text(encoding="utf-8")
                + "\n  test_timeout_sec: 90\n",
                encoding="utf-8",
            )
            build_result = {
                "artifact": str(project / "app"),
                "bundle_dir": str(project / ".qnx-box" / "bundle" / "lib"),
                "bundled_libraries": [],
            }
            fake_manager = unittest.mock.MagicMock()
            fake_manager.ensure_vm.return_value = {"ssh_port": 2222}
            fake_deployer = unittest.mock.MagicMock()
            fake_deployer.deploy.return_value = {
                "remote_dir": "/home/qnxuser/qnx-box",
                "remote_binary": "/home/qnxuser/qnx-box/app",
                "remote_lib_dir": "/home/qnxuser/qnx-box/lib",
            }
            fake_deployer.execute.return_value = {
                "exit_code": 0,
                "stdout": "",
                "stderr": "",
            }
            fake_deployer.retrieve.return_value = False

            with (
                patch(
                    "qnx_box.core.orchestrator.build_project",
                    return_value=build_result,
                ),
                patch(
                    "qnx_box.core.orchestrator.QemuManager",
                    return_value=fake_manager,
                ),
                patch(
                    "qnx_box.core.orchestrator.Deployer",
                    return_value=fake_deployer,
                ),
            ):
                test_project(project)

            self.assertEqual(
                fake_deployer.execute.call_args.kwargs["timeout_sec"],
                90.0,
            )

    def test_run_project_disables_timeout_for_interactive_execution(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            project = self._make_run_project(temp_dir)
            build_result = {
                "artifact": str(project / "app"),
                "bundle_dir": str(project / ".qnx-box" / "bundle" / "lib"),
                "bundled_libraries": [],
            }
            fake_manager = unittest.mock.MagicMock()
            fake_manager.ensure_vm.return_value = {"ssh_port": 2222}
            fake_deployer = unittest.mock.MagicMock()
            fake_deployer.deploy.return_value = {
                "remote_dir": "/home/qnxuser/qnx-box",
                "remote_binary": "/home/qnxuser/qnx-box/app",
                "remote_lib_dir": "/home/qnxuser/qnx-box/lib",
            }
            fake_deployer.execute.return_value = {
                "exit_code": 0,
                "stdout": "",
                "stderr": "",
                "interactive": True,
            }
            fake_deployer.retrieve.return_value = False

            with (
                patch(
                    "qnx_box.core.orchestrator.build_project",
                    return_value=build_result,
                ),
                patch(
                    "qnx_box.core.orchestrator.QemuManager",
                    return_value=fake_manager,
                ),
                patch(
                    "qnx_box.core.orchestrator.Deployer",
                    return_value=fake_deployer,
                ),
            ):
                run_project(project, interactive=True)

            self.assertIsNone(
                fake_deployer.execute.call_args.kwargs["timeout_sec"]
            )

    def test_test_project_stops_vm_if_deployer_close_fails(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            project = self._make_run_project(temp_dir)
            build_result = {
                "artifact": str(project / "app"),
                "bundle_dir": str(project / ".qnx-box" / "bundle" / "lib"),
                "bundled_libraries": [],
            }
            fake_manager = unittest.mock.MagicMock()
            fake_manager.ensure_vm.return_value = {"ssh_port": 2222}
            fake_deployer = unittest.mock.MagicMock()
            fake_deployer.close.side_effect = RuntimeError("close failed")
            fake_deployer.deploy.return_value = {
                "remote_dir": "/home/qnxuser/qnx-box",
                "remote_binary": "/home/qnxuser/qnx-box/app",
                "remote_lib_dir": "/home/qnxuser/qnx-box/lib",
            }
            fake_deployer.execute.return_value = {
                "exit_code": 0,
                "stdout": "",
                "stderr": "",
            }
            fake_deployer.retrieve.return_value = False

            with (
                patch(
                    "qnx_box.core.orchestrator.build_project",
                    return_value=build_result,
                ),
                patch(
                    "qnx_box.core.orchestrator.QemuManager",
                    return_value=fake_manager,
                ),
                patch(
                    "qnx_box.core.orchestrator.Deployer",
                    return_value=fake_deployer,
                ),
                self.assertRaisesRegex(RuntimeError, "close failed"),
            ):
                test_project(project)

            fake_manager.stop_vm.assert_called_once()

    def test_deployer_rejects_missing_artifact(self):
        deployer = Deployer(2222)
        deployer.sftp = unittest.mock.MagicMock()
        deployer.remote_dir = "/home/qnxuser/qnx-box"
        with self.assertRaises(DeployError):
            deployer.deploy("/does/not/exist")

    def test_deployer_uploads_artifact_and_libraries(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            project = Path(temp_dir)
            artifact = project / "app"
            artifact.write_bytes(b"\x7fELF")
            bundle = project / "lib"
            bundle.mkdir()
            (bundle / "libc.so.6").write_bytes(b"library")

            fake_sftp = unittest.mock.MagicMock()
            fake_sftp.stat.side_effect = IOError

            deployer = Deployer(2222)
            deployer.sftp = fake_sftp
            deployer.remote_dir = "/home/qnxuser/qnx-box"
            result = deployer.deploy(artifact, bundle)

            self.assertEqual(
                result["remote_binary"],
                "/home/qnxuser/qnx-box/app",
            )
            fake_sftp.put.assert_any_call(
                str(artifact.resolve()),
                "/home/qnxuser/qnx-box/app",
            )
            fake_sftp.chmod.assert_any_call(
                "/home/qnxuser/qnx-box/app",
                0o755,
            )
            fake_sftp.put.assert_any_call(
                str(bundle / "libc.so.6"),
                "/home/qnxuser/qnx-box/lib/libc.so.6",
            )

    def test_deployer_preserves_remote_exit_status(self):
        fake_channel = unittest.mock.MagicMock()
        fake_channel.recv_ready.side_effect = [True, False]
        fake_channel.recv.return_value = b"hello\n"
        fake_channel.recv_stderr_ready.return_value = False
        fake_channel.exit_status_ready.return_value = True
        fake_channel.recv_exit_status.return_value = 17

        fake_stdout = unittest.mock.MagicMock()
        fake_stdout.channel = fake_channel
        fake_stderr = unittest.mock.MagicMock()
        fake_client = unittest.mock.MagicMock()
        fake_stdin = unittest.mock.MagicMock()
        fake_client.exec_command.return_value = (
            fake_stdin,
            fake_stdout,
            fake_stderr,
        )

        deployer = Deployer(2222)
        deployer.client = fake_client
        with patch("builtins.print") as print_mock:
            result = deployer.execute(
                "/home/qnxuser/qnx-box/app",
                remote_lib_dir="/home/qnxuser/qnx-box/lib",
                timeout_sec=None,
            )

        print_mock.assert_not_called()
        fake_client.exec_command.assert_called_once_with(
            unittest.mock.ANY,
            timeout=None,
            get_pty=False,
        )
        self.assertEqual(result["exit_code"], 17)
        self.assertEqual(result["stdout"], "hello\n")
        fake_stdin.close.assert_called_once_with()
        command = fake_client.exec_command.call_args.args[0]
        self.assertIn("LD_LIBRARY_PATH=", command)
        self.assertIn("/home/qnxuser/qnx-box/app", command)

    def test_deployer_wraps_binary_and_removes_stale_telemetry(self):
        fake_channel = unittest.mock.MagicMock()
        fake_channel.recv_ready.return_value = False
        fake_channel.recv_stderr_ready.return_value = False
        fake_channel.exit_status_ready.return_value = True
        fake_channel.recv_exit_status.return_value = 0
        fake_stdout = unittest.mock.MagicMock()
        fake_stdout.channel = fake_channel
        fake_stdin = unittest.mock.MagicMock()
        fake_client = unittest.mock.MagicMock()
        fake_client.exec_command.return_value = (
            fake_stdin,
            fake_stdout,
            unittest.mock.MagicMock(),
        )
        fake_sftp = unittest.mock.MagicMock()

        deployer = Deployer(2222)
        deployer.client = fake_client
        deployer.sftp = fake_sftp
        result = deployer.execute(
            "/home/qnxuser/qnx-box/app",
            args=("--message", "hello world"),
            remote_lib_dir="/home/qnxuser/qnx-box/lib",
            remote_agent="/home/qnxuser/qnx-box/qnx-agent",
        )

        self.assertEqual(result["exit_code"], 0)
        fake_sftp.remove.assert_called_once_with(
            "/home/qnxuser/qnx-box/telemetry.json",
        )
        command = fake_client.exec_command.call_args.args[0]
        self.assertIn("/home/qnxuser/qnx-box/qnx-agent --exec", command)
        self.assertIn("/home/qnxuser/qnx-box/app --message 'hello world'", command)
        self.assertIn("LD_LIBRARY_PATH=", command)

    def _make_qemu_project(self, temp_dir: str) -> Path:
        project = Path(temp_dir)
        (project / "qnx.yaml").write_text(
            """
project:
  name: qemu-test
target:
  arch: x86_64
  cpus: 2
  memory: 1G
  extra_qemu_args: []
  image_path: ""
build:
  system: single-file
  cmd: qcc main.c -o app
  artifact: app
run:
  cmd: ./app
  timeout_sec: 30
""".strip(),
            encoding="utf-8",
        )
        (project / "main.c").write_text(
            "int main(void) { return 0; }\n",
            encoding="utf-8",
        )
        return project

    def test_qemu_allocates_free_tcp_port(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            project = self._make_qemu_project(temp_dir)
            state = Path(temp_dir) / "state.json"
            manager = QemuManager(project, state)
            port = manager.allocate_port()
            self.assertGreaterEqual(port, 1024)
            self.assertLessEqual(port, 65535)

    def test_qemu_pid_liveness_checks_running_and_missing_pids(self):
        manager = object.__new__(QemuManager)
        self.assertTrue(manager.is_pid_alive(os.getpid()))
        self.assertFalse(manager.is_pid_alive(999999999))

    def test_qemu_ssh_readiness_requires_ssh_banner(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            manager = QemuManager(
                self._make_qemu_project(temp_dir),
                Path(temp_dir) / "state.json",
            )
            process = unittest.mock.MagicMock()
            process.poll.return_value = None
            connection = unittest.mock.MagicMock()
            connection.__enter__.return_value = connection
            stream = connection.makefile.return_value.__enter__.return_value
            stream.readline.return_value = b"SSH-2.0-OpenSSH\r\n"
            with patch(
                "qnx_box.core.qemu_manager.socket.create_connection",
                return_value=connection,
            ):
                self.assertTrue(manager.is_ssh_ready(2222, process=process))

            stream.readline.return_value = b""
            with patch(
                "qnx_box.core.qemu_manager.socket.create_connection",
                return_value=connection,
            ):
                self.assertFalse(manager.is_ssh_ready(2222, process=process))

    def test_qemu_ssh_readiness_rejects_exited_process(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            manager = QemuManager(
                self._make_qemu_project(temp_dir),
                Path(temp_dir) / "state.json",
            )
            process = unittest.mock.MagicMock()
            process.poll.return_value = 1
            with patch(
                "qnx_box.core.qemu_manager.socket.create_connection"
            ) as create_connection:
                self.assertFalse(manager.is_ssh_ready(2222, process=process))
            create_connection.assert_not_called()

    def test_qemu_start_reports_early_process_exit(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            project = self._make_qemu_project(temp_dir)
            state_path = Path(temp_dir) / "state.json"
            manager = QemuManager(project, state_path)
            process = unittest.mock.MagicMock()
            process.pid = 456
            process.poll.return_value = 2
            with (
                patch.object(manager, "reuse_or_clear_state", return_value=None),
                patch.object(
                    manager,
                    "resolve_image",
                    return_value=(
                        Path(temp_dir) / "disk.vmdk",
                        Path(temp_dir) / "ifs.bin",
                    ),
                ),
                patch.object(
                    manager,
                    "allocate_port",
                    side_effect=[23456, 23457],
                ),
                patch.object(manager, "is_ssh_ready") as is_ssh_ready,
                patch("qnx_box.core.qemu_manager.shutil.which", return_value="qemu.exe"),
                patch("qnx_box.core.qemu_manager.subprocess.Popen", return_value=process),
                patch("qnx_box.core.qemu_manager.Path.home", return_value=Path(temp_dir)),
                self.assertRaisesRegex(QemuError, "exited with code 2"),
            ):
                manager.start_vm()
            is_ssh_ready.assert_not_called()
            self.assertFalse(state_path.exists())

    def test_qemu_reuses_live_matching_state(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            project = self._make_qemu_project(temp_dir)
            state_path = Path(temp_dir) / "state.json"
            state_path.write_text(
                '{"pid": 1234, "ssh_port": 2222, '
                '"arch": "x86_64", "image": "disk.vmdk"}',
                encoding="utf-8",
            )
            manager = QemuManager(project, state_path)
            with (
                patch.object(manager, "is_pid_alive", return_value=True),
                patch.object(manager, "is_ssh_ready", return_value=True),
            ):
                reused = manager.reuse_or_clear_state()
            self.assertIsNotNone(reused)
            self.assertEqual(reused["ssh_port"], 2222)

    def test_qemu_resolves_configured_image_files(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            project = self._make_qemu_project(temp_dir)
            image_dir = project / "image"
            output = image_dir / "output"
            output.mkdir(parents=True)
            (output / "disk-qemu.vmdk").write_bytes(b"disk")
            (output / "ifs.bin").write_bytes(b"ifs")
            config = project / "qnx.yaml"
            config.write_text(
                config.read_text(encoding="utf-8").replace(
                    'image_path: ""',
                    'image_path: "image/output"',
                ),
                encoding="utf-8",
            )

            manager = QemuManager(project, project / "state.json")
            disk, kernel = manager.resolve_image()
            self.assertEqual(disk.name, "disk-qemu.vmdk")
            self.assertEqual(kernel.name, "ifs.bin")

    def test_qemu_image_build_uses_empty_staging_and_promotes_complete_output(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            project = self._make_qemu_project(temp_dir)
            image_root = Path(temp_dir) / "images"
            cache_dir = image_root / "x86_64"
            image_root.mkdir()
            sdp = Path(temp_dir) / "sdp"
            sdp.mkdir()
            (sdp / "qnxsdp-env.bat").write_text("", encoding="utf-8")
            observed: dict[str, object] = {}

            def fake_run(command, **kwargs):
                staging = Path(kwargs["cwd"])
                observed["cwd"] = staging
                observed["contents_before_run"] = list(staging.iterdir())
                observed["command"] = command
                observed["batch_contents"] = Path(command[-1]).read_text(
                    encoding="utf-8"
                )
                output = staging / "output"
                output.mkdir()
                (output / "disk-qemu.vmdk").write_bytes(b"disk")
                (output / "ifs.bin").write_bytes(b"ifs")
                return unittest.mock.Mock(returncode=0, stdout="", stderr="")

            manager = QemuManager(project, Path(temp_dir) / "state.json")
            with (
                patch("qnx_box.core.qemu_manager.platform.system", return_value="Windows"),
                patch("qnx_box.core.qemu_manager.subprocess.run", side_effect=fake_run),
            ):
                manager._build_image(cache_dir, sdp)

            self.assertNotEqual(observed["cwd"], cache_dir)
            self.assertEqual(observed["contents_before_run"], [])
            self.assertNotIn("--force", observed["batch_contents"])
            self.assertIn(
                f'call "{sdp / "qnxsdp-env.bat"}" >nul',
                observed["batch_contents"],
            )
            self.assertTrue((cache_dir / "output" / "disk-qemu.vmdk").is_file())
            self.assertTrue((cache_dir / "output" / "ifs.bin").is_file())
            self.assertEqual(
                [item for item in image_root.iterdir() if item.name.startswith(".x86_64.staging-")],
                [],
            )

    def test_qemu_image_failure_removes_staging_without_promoting(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            project = self._make_qemu_project(temp_dir)
            image_root = Path(temp_dir) / "images"
            cache_dir = image_root / "x86_64"
            image_root.mkdir()
            sdp = Path(temp_dir) / "sdp"
            sdp.mkdir()
            (sdp / "qnxsdp-env.bat").write_text("", encoding="utf-8")
            manager = QemuManager(project, Path(temp_dir) / "state.json")

            with (
                patch("qnx_box.core.qemu_manager.platform.system", return_value="Windows"),
                patch(
                    "qnx_box.core.qemu_manager.subprocess.run",
                    return_value=unittest.mock.Mock(
                        returncode=1,
                        stdout="",
                        stderr="mkqnximage failed",
                    ),
                ),
                self.assertRaisesRegex(
                    QemuError,
                    "mkqnximage failed with exit code 1",
                ),
            ):
                manager._build_image(cache_dir, sdp)

            self.assertFalse(cache_dir.exists())
            self.assertEqual(list(image_root.iterdir()), [])

    def test_qemu_start_reuses_state_without_launching(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            project = self._make_qemu_project(temp_dir)
            state_path = project / "state.json"
            state_path.write_text(
                '{"pid": 1234, "ssh_port": 2222, '
                '"arch": "x86_64", "image": "disk.vmdk"}',
                encoding="utf-8",
            )
            manager = QemuManager(project, state_path)
            with (
                patch.object(manager, "is_pid_alive", return_value=True),
                patch.object(manager, "is_ssh_ready", return_value=True),
                patch.object(manager, "_ensure_watchdog"),
                patch("qnx_box.core.qemu_manager.subprocess.Popen") as popen,
            ):
                state = manager.start_vm()
            popen.assert_not_called()
            self.assertEqual(state["ssh_port"], 2222)

    def test_qemu_launch_uses_valid_ssh_port_forward(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            project = self._make_qemu_project(temp_dir)
            manager = QemuManager(project, Path(temp_dir) / "state.json")
            fake_process = unittest.mock.MagicMock()
            fake_process.pid = 456
            fake_process.poll.return_value = None
            with (
                patch.object(manager, "reuse_or_clear_state", return_value=None),
                patch.object(
                    manager,
                    "resolve_image",
                    return_value=(Path(temp_dir) / "disk.vmdk", Path(temp_dir) / "ifs.bin"),
                ),
                patch.object(
                    manager,
                    "allocate_port",
                    side_effect=[23456, 23457],
                ),
                patch.object(manager, "is_pid_alive", return_value=True),
                patch.object(manager, "is_ssh_ready", return_value=True),
                patch.object(manager, "_ensure_watchdog"),
                patch("qnx_box.core.qemu_manager.shutil.which", return_value="qemu.exe"),
                patch("qnx_box.core.qemu_manager.subprocess.Popen", return_value=fake_process) as popen,
                patch("qnx_box.core.qemu_manager.Path.home", return_value=Path(temp_dir)),
            ):
                manager.start_vm()

            command = popen.call_args.args[0]
            self.assertIn(
                "user,id=net0,hostfwd=tcp:127.0.0.1:23456-:22",
                command,
            )
            self.assertTrue(
                any(
                    argument.startswith("file:")
                    and Path(argument[5:]).name.startswith("qemu_serial-")
                    and argument.endswith(".log")
                    for argument in command
                )
            )
            self.assertIn(
                "tcp:127.0.0.1:23457,server=on,wait=off",
                command[command.index("-monitor") + 1],
            )
            self.assertNotEqual(
                popen.call_args.kwargs["stdout"],
                subprocess.PIPE,
            )
            self.assertEqual(
                popen.call_args.kwargs["stdin"],
                subprocess.DEVNULL,
            )
            self.assertEqual(
                popen.call_args.kwargs["stderr"],
                subprocess.STDOUT,
            )

    def test_aarch64_qemu_launch_uses_virt_machine_and_devices(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            project = self._make_qemu_project(temp_dir)
            config_path = project / "qnx.yaml"
            config_path.write_text(
                config_path.read_text(encoding="utf-8").replace(
                    "arch: x86_64",
                    "arch: aarch64le",
                ),
                encoding="utf-8",
            )
            manager = QemuManager(project, Path(temp_dir) / "state.json")
            fake_process = unittest.mock.MagicMock()
            fake_process.pid = 456
            fake_process.poll.return_value = None
            with (
                patch("qnx_box.core.qemu_manager.platform.system", return_value="Linux"),
                patch.object(manager, "reuse_or_clear_state", return_value=None),
                patch.object(
                    manager,
                    "resolve_image",
                    return_value=(
                        Path(temp_dir) / "disk.vmdk",
                        Path(temp_dir) / "ifs.bin",
                    ),
                ),
                patch.object(
                    manager,
                    "allocate_port",
                    side_effect=[23456, 23457],
                ),
                patch.object(manager, "is_ssh_ready", return_value=True),
                patch.object(manager, "_ensure_watchdog"),
                patch(
                    "qnx_box.core.qemu_manager.shutil.which",
                    return_value="qemu.exe",
                ),
                patch(
                    "qnx_box.core.qemu_manager.subprocess.Popen",
                    return_value=fake_process,
                ) as popen,
                patch(
                    "qnx_box.core.qemu_manager.Path.home",
                    return_value=Path(temp_dir),
                ),
            ):
                manager.start_vm()

            command = popen.call_args.args[0]
            self.assertEqual(
                command[command.index("-machine") + 1],
                "virt-5.2",
            )
            self.assertEqual(
                command[command.index("-cpu") + 1],
                "cortex-a57",
            )
            self.assertIn(
                "file={},if=none,id=drv0".format(Path(temp_dir) / "disk.vmdk"),
                command,
            )
            self.assertIn("virtio-blk-device,drive=drv0", command)
            self.assertIn("virtio-net-device,netdev=net0", command)
            self.assertIn("rng-builtin,id=rng0", command)
            self.assertIn("virtio-rng-device,rng=rng0", command)
            self.assertNotIn("virtio-net-pci,netdev=net0", command)
            self.assertIn(
                "user,id=net0,hostfwd=tcp:127.0.0.1:23456-:22",
                command,
            )

    def test_prepare_raw_build_command_expands_windows_sources(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            project = Path(temp_dir)
            (project / "main.c").write_text("int main(void) { return 0; }\n")
            (project / "extra.cpp").write_text("int extra;")
            command = _prepare_build_command(
                project,
                "qcc -Vgcc_ntox86_64 *.c -o .qnx-box/build/app",
                "x86_64",
            )
            self.assertIn("main.c", command)
            self.assertNotIn("*.", command)

    def test_parse_needed_entries(self):
        output = (
            " 0x1 (NEEDED) Shared library: [libc.so.3]\n"
            " 0x1 (NEEDED) Shared library: [libsocket.so.3]\n"
        )
        self.assertEqual(parse_needed_entries(output), ["libc.so.3", "libsocket.so.3"])

    def test_windows_compiler_loads_sdp_environment(self):
        with tempfile.TemporaryDirectory() as project_dir:
            sdp = Path(project_dir) / "sdp"
            sdp.mkdir()
            (sdp / "qnxsdp-env.bat").write_text("", encoding="utf-8")
            observed: dict[str, str] = {}

            def fake_run(command, **kwargs):
                observed["batch_contents"] = Path(command[-1]).read_text(
                    encoding="utf-8"
                )
                return unittest.mock.Mock(
                    returncode=0,
                    stdout="",
                    stderr="",
                )

            with patch("qnx_box.core.compilers.windows.subprocess.run") as run:
                run.side_effect = fake_run
                exit_code = WindowsCompiler().build(
                    project_dir,
                    "cmake --build .qnx-box/build",
                    sdp,
                )

                self.assertEqual(exit_code, 0)
                command = run.call_args.args[0]
                self.assertEqual(command[:3], ["cmd.exe", "/d", "/c"])
                self.assertIn(
                    f'call "{sdp / "qnxsdp-env.bat"}" >nul',
                    observed["batch_contents"],
                )
    def test_load_example_project(self):
        project = load_project("examples/01-hello-qnx")

        self.assertEqual(project["project"]["name"], "01-hello-qnx")
        self.assertEqual(project["target"]["arch"], "aarch64le")
        self.assertEqual(project["build"]["system"], "cmake")

    def test_invalid_architecture_is_rejected(self):
        config = load_project("examples/01-hello-qnx")
        config["target"]["arch"] = "armv7"

        with self.assertRaises(ConfigError):
            resolve_architecture(config)

    def test_explicit_architecture_resolution(self):
        self.assertEqual(
            resolve_architecture({"target": {"arch": "aarch64le"}}),
            "aarch64le",
        )

    def test_architecture_tool_mapping(self):
        tools = get_arch_tools("x86_64")

        self.assertEqual(tools["qcc_flag"], "-Vgcc_ntox86_64")
        self.assertEqual(tools["readelf"], "ntox86_64-readelf")
        self.assertEqual(tools["qemu"], "qemu-system-x86_64")

    def test_configured_sdp_is_discovered(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            sdp = Path(temp_dir)
            (sdp / "qnxsdp-env.bat").write_text("", encoding="utf-8")

            config = {"sdp": {"path": str(sdp)}}
            discovered = discover_sdp(".", config)

            self.assertEqual(discovered, sdp.resolve())

    def test_missing_qnx_yaml_is_rejected(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            with self.assertRaises(ConfigError):
                load_project(temp_dir)

    def test_environment_sdp_is_discovered(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            sdp = Path(temp_dir)
            (sdp / "qnxsdp-env.sh").write_text("", encoding="utf-8")

            with patch.dict(os.environ, {"QNX_SDP_PATH": str(sdp)}, clear=False):
                discovered = discover_sdp(".", {"sdp": {"path": ""}})

            self.assertEqual(discovered, sdp.resolve())

    def test_qnx_base_environment_is_discovered(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            sdp = Path(temp_dir)
            (sdp / "qnxsdp-env.sh").write_text("", encoding="utf-8")

            with patch.dict(
                os.environ,
                {
                    "QNX_SDP_PATH": "",
                    "QNX_BASE": str(sdp),
                    "QNX_TARGET": "",
                },
                clear=False,
            ):
                discovered = discover_sdp(".", {"sdp": {"path": ""}})

            self.assertEqual(discovered, sdp.resolve())

    def test_qnx_target_environment_resolves_sdp_parent(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            sdp = Path(temp_dir)
            target = sdp / "target" / "qnx8"
            target.mkdir(parents=True)
            (sdp / "qnxsdp-env.sh").write_text("", encoding="utf-8")

            with patch.dict(
                os.environ,
                {
                    "QNX_SDP_PATH": "",
                    "QNX_BASE": "",
                    "QNX_TARGET": str(target),
                },
                clear=False,
            ):
                discovered = discover_sdp(".", {"sdp": {"path": ""}})

            self.assertEqual(discovered, sdp.resolve())

    def test_init_cmake_project(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            project = Path(temp_dir)
            (project / "CMakeLists.txt").write_text(
                "project(demo C)\nadd_executable(demo-app main.c)\n",
                encoding="utf-8",
            )

            result = init_project(project)

            self.assertTrue(result["created"])
            self.assertEqual(result["config"]["build"]["system"], "cmake")
            self.assertEqual(result["config"]["build"]["artifact"], ".qnx-box/build/demo-app")
            self.assertTrue((project / ".qnx-box" / "qnx800.toolchain.cmake").is_file())

    def test_init_makefile_project(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            project = Path(temp_dir)
            (project / "Makefile").write_text("all:\n", encoding="utf-8")

            result = init_project(project)

            self.assertTrue(result["created"])
            self.assertEqual(result["config"]["build"]["system"], "makefile")

    def test_init_raw_c_project(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            project = Path(temp_dir)
            (project / "main.c").write_text("int main(void) { return 0; }\n", encoding="utf-8")

            result = init_project(project)

            self.assertTrue(result["created"])
            self.assertEqual(result["config"]["build"]["system"], "single-file")
            self.assertIn("main.c", result["config"]["build"]["cmd"])
            self.assertNotIn("*.", result["config"]["build"]["cmd"])

    def test_init_does_not_overwrite_existing_config(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            project = Path(temp_dir)
            (project / "main.c").write_text("int main(void) { return 0; }\n", encoding="utf-8")
            original = "project: {}\n"
            (project / "qnx.yaml").write_text(original, encoding="utf-8")

            with self.assertRaises(ConfigError):
                init_project(project)

    def test_cli_init_in_temporary_project(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            project = Path(temp_dir)
            (project / "main.c").write_text("int main(void) { return 0; }\n", encoding="utf-8")
            previous = Path.cwd()
            try:
                os.chdir(project)
                self.assertEqual(main(["init"]), 0)
                self.assertTrue((project / "qnx.yaml").is_file())
            finally:
                os.chdir(previous)

    def test_macos_init_prompts_and_saves_container(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            project = Path(temp_dir)
            (project / "main.c").write_text("int main(void) { return 0; }\n")
            with (
                contextlib.chdir(project),
                patch("platform.system", return_value="Darwin"),
                patch("sys.stdin.isatty", return_value=True),
                patch("builtins.input", return_value=" my-container ") as prompt,
                patch.dict(os.environ, {"QNX_BOX_DOCKER_CONTAINER": ""}),
            ):
                self.assertEqual(main(["init"]), 0)
            prompt.assert_called_once()
            self.assertEqual(load_project(project)["docker"]["container"], "my-container")

    def test_macos_init_adds_container_without_losing_existing_settings(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            project = Path(temp_dir)
            (project / "main.c").write_text("int main(void) { return 0; }\n")
            init_project(project)
            config_path = project / "qnx.yaml"
            original = config_path.read_text() + (
                "\n# Keep this comment\ndocker:\n  sdp_env: /custom/qnxsdp-env.sh\n"
            )
            config_path.write_text(original)
            with (
                contextlib.chdir(project),
                patch("platform.system", return_value="Darwin"),
                patch("sys.stdin.isatty", return_value=True),
                patch("builtins.input", return_value="my-container"),
                patch.dict(os.environ, {"QNX_BOX_DOCKER_CONTAINER": ""}),
            ):
                self.assertEqual(main(["init"]), 0)
            updated = config_path.read_text()
            config = load_project(project)
            self.assertIn("# Keep this comment", updated)
            self.assertEqual(config["docker"]["sdp_env"], "/custom/qnxsdp-env.sh")
            self.assertEqual(config["docker"]["container"], "my-container")

    def test_macos_init_preserves_configured_container_without_prompt(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            project = Path(temp_dir)
            (project / "main.c").write_text("int main(void) { return 0; }\n")
            init_project(project)
            config_path = project / "qnx.yaml"
            config_path.write_text(config_path.read_text() + "\ndocker: {container: existing}\n")
            original = config_path.read_bytes()
            with (
                contextlib.chdir(project),
                patch("platform.system", return_value="Darwin"),
                patch("sys.stdin.isatty", return_value=True),
                patch("builtins.input") as prompt,
            ):
                self.assertEqual(main(["init"]), 0)
            prompt.assert_not_called()
            self.assertEqual(config_path.read_bytes(), original)

    def test_noninteractive_macos_init_does_not_prompt(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            project = Path(temp_dir)
            (project / "main.c").write_text("int main(void) { return 0; }\n")
            output = io.StringIO()
            with (
                contextlib.chdir(project),
                patch("platform.system", return_value="Darwin"),
                patch("sys.stdin.isatty", return_value=False),
                patch("builtins.input") as prompt,
                patch.dict(os.environ, {"QNX_BOX_DOCKER_CONTAINER": ""}),
                contextlib.redirect_stdout(output),
            ):
                self.assertEqual(main(["init"]), 0)
            prompt.assert_not_called()
            self.assertNotIn("docker", load_project(project))
            self.assertIn("docker.container", output.getvalue())

    def test_existing_macos_config_is_unchanged_when_prompt_skipped(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            project = Path(temp_dir)
            (project / "main.c").write_text("int main(void) { return 0; }\n")
            init_project(project)
            config_path = project / "qnx.yaml"
            original = config_path.read_bytes()
            with (
                contextlib.chdir(project),
                patch("platform.system", return_value="Darwin"),
                patch("sys.stdin.isatty", return_value=True),
                patch("builtins.input", return_value=""),
            ):
                self.assertEqual(main(["init"]), 0)
            self.assertEqual(config_path.read_bytes(), original)

    def test_container_update_preserves_yaml_forms_and_values(self):
        examples = (
            "\ndocker: {sdp_env: /custom/env.sh} # flow comment\n",
            "\ndocker: # null comment\n",
            "\ndocker:\n  container: # empty comment\n  sdp_env: /custom/env.sh\n",
            "\ndocker:\n  container: '' # empty string\n  sdp_env: /custom/env.sh\n",
            "\ndocker:\n  sdp_env: /custom/env.sh\nother: value\n...\n",
        )
        for extra in examples:
            with self.subTest(extra=extra), tempfile.TemporaryDirectory() as temp_dir:
                project = Path(temp_dir)
                (project / "main.c").write_text("int main(void) { return 0; }\n")
                init_project(project)
                path = project / "qnx.yaml"
                original = path.read_text() + extra
                path.write_text(original)
                before = yaml.safe_load(original)
                configure_docker_container(project, 'my-"container')
                updated = path.read_text()
                before["docker"] = before.get("docker") or {}
                before["docker"]["container"] = 'my-"container'
                self.assertEqual(yaml.safe_load(updated), before)
                for line in extra.splitlines():
                    if "#" in line:
                        self.assertIn(line[line.index("#"):], updated)

    def test_container_update_accepts_flow_document_and_keeps_document_end(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            project = Path(temp_dir)
            (project / "main.c").write_text("int main(void) { return 0; }\n")
            init_project(project)
            path = project / "qnx.yaml"
            original_config = yaml.safe_load(path.read_text())
            path.write_text(yaml.safe_dump(original_config, default_flow_style=True) + "...\n")
            configure_docker_container(project, "existing")
            updated = path.read_text()
            original_config["docker"] = {"container": "existing"}
            self.assertEqual(yaml.safe_load(updated), original_config)
            self.assertTrue(updated.endswith("...\n"))

    def test_container_update_rejects_invalid_or_existing_docker_settings(self):
        for extra in (
            "\ndocker: invalid\n",
            "\ndocker: {container: existing}\n",
            "\nshared: &settings {sdp_env: /custom/env.sh}\ndocker: *settings\n",
        ):
            with self.subTest(extra=extra), tempfile.TemporaryDirectory() as temp_dir:
                project = Path(temp_dir)
                (project / "main.c").write_text("int main(void) { return 0; }\n")
                init_project(project)
                path = project / "qnx.yaml"
                path.write_text(path.read_text() + extra)
                original = path.read_bytes()
                with self.assertRaises(ConfigError):
                    configure_docker_container(project, "new")
                self.assertEqual(path.read_bytes(), original)

    def test_macos_init_reports_environment_override(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            project = Path(temp_dir)
            (project / "main.c").write_text("int main(void) { return 0; }\n")
            output = io.StringIO()
            with (
                contextlib.chdir(project),
                patch("platform.system", return_value="Darwin"),
                patch("sys.stdin.isatty", return_value=True),
                patch("builtins.input", return_value="saved"),
                patch.dict(os.environ, {"QNX_BOX_DOCKER_CONTAINER": "override"}),
                contextlib.redirect_stdout(output),
            ):
                self.assertEqual(main(["init"]), 0)
            self.assertEqual(load_project(project)["docker"]["container"], "saved")
            self.assertIn("QNX_BOX_DOCKER_CONTAINER overrides", output.getvalue())

    def test_linux_and_windows_init_do_not_prompt(self):
        for system in ("Linux", "Windows"):
            with self.subTest(system=system), tempfile.TemporaryDirectory() as temp_dir:
                project = Path(temp_dir)
                (project / "main.c").write_text("int main(void) { return 0; }\n")
                with (
                    contextlib.chdir(project),
                    patch("platform.system", return_value=system),
                    patch("sys.stdin.isatty", return_value=True),
                    patch("builtins.input") as prompt,
                ):
                    self.assertEqual(main(["init"]), 0)
                prompt.assert_not_called()
                self.assertNotIn("docker", load_project(project))


if __name__ == "__main__":
    unittest.main()
