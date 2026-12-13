import io
import json
import math
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stderr
from pathlib import Path
from unittest.mock import MagicMock, patch

from qnx_box.cli import build_parser, main
from qnx_box.core.config import ConfigError, validate_project
from qnx_box.core.deployer import Deployer
from qnx_box.core.interactive import pump_interactive_channel
from qnx_box.core.qemu_manager import QemuManager
from qnx_box.core.vm_watchdog import run_watchdog


class VmLifecycleTests(unittest.TestCase):
    def test_exited_child_is_not_treated_as_running(self):
        manager = object.__new__(QemuManager)
        with (
            patch("qnx_box.core.qemu_manager.os.waitpid", return_value=(321, 0)),
            patch("qnx_box.core.qemu_manager.os.kill") as kill,
        ):
            self.assertFalse(manager.is_pid_alive(321))
        kill.assert_not_called()

    def test_idle_timeout_config_must_be_non_negative(self):
        project = {
            "project": {"name": "idle-test"},
            "target": {"arch": "x86_64", "idle_timeout_min": -1},
            "build": {"cmd": "qcc main.c -o app", "artifact": "app"},
            "run": {"cmd": "./app"},
        }
        with self.assertRaisesRegex(ConfigError, "idle_timeout_min"):
            validate_project(project)
        project["target"]["idle_timeout_min"] = math.nan
        with self.assertRaisesRegex(ConfigError, "idle_timeout_min"):
            validate_project(project)

    def test_cli_no_longer_accepts_ci_flags_and_has_lifecycle_commands(self):
        parser = build_parser()
        self.assertIn("status", parser._subparsers._group_actions[0].choices)
        self.assertIn("stop", parser._subparsers._group_actions[0].choices)
        self.assertIn("shell", parser._subparsers._group_actions[0].choices)
        with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            parser.parse_args(["run", "--ci"])
        with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            parser.parse_args(["test", "--ci"])

    def test_status_works_without_project_and_reports_vm_details(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "state.json"
            now = 1000.0
            path.write_text(
                json.dumps(
                    {
                        "pid": os.getpid(),
                        "ssh_port": 2222,
                        "arch": "x86_64",
                        "started_at": now - 60,
                        "last_activity": now - 10,
                    }
                ),
                encoding="utf-8",
            )
            manager = QemuManager(None, path)
            with (
                patch("qnx_box.core.qemu_manager.time.time", return_value=now),
                patch.object(manager, "is_ssh_ready", return_value=True),
                patch.object(manager, "is_qemu_process", return_value=True),
            ):
                result = manager.status()

            self.assertEqual(result["status"], "running")
            self.assertEqual(result["pid"], os.getpid())
            self.assertEqual(result["ssh_port"], 2222)
            self.assertEqual(result["arch"], "x86_64")
            self.assertEqual(result["uptime_sec"], 60)
            self.assertEqual(result["idle_sec"], 10)

    def test_status_clears_dead_vm_state(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "state.json"
            path.write_text('{"pid": 999999999}', encoding="utf-8")
            manager = QemuManager(None, path)
            with patch.object(manager, "is_pid_alive", return_value=False):
                result = manager.status()
            self.assertEqual(result, {"status": "stopped"})
            self.assertFalse(path.exists())

    def test_stop_uses_monitor_then_clears_state(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "state.json"
            path.write_text(
                json.dumps(
                    {"pid": 321, "monitor_port": 4444, "token": "vm-token"}
                ),
                encoding="utf-8",
            )
            with (
                patch.object(
                    QemuManager,
                    "is_pid_alive",
                    side_effect=[True, False, False, False],
                ),
                patch.object(QemuManager, "is_qemu_process", return_value=True),
                patch.object(
                    QemuManager,
                    "_request_monitor_quit",
                    return_value=True,
                ) as request_quit,
                patch("qnx_box.core.qemu_manager.time.sleep"),
            ):
                self.assertTrue(QemuManager.stop_state_vm(path, "vm-token"))

            request_quit.assert_called_once_with(4444)
            self.assertFalse(path.exists())

    def test_stop_does_not_stop_replaced_vm_state(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "state.json"
            path.write_text('{"pid": 321, "token": "new-vm"}', encoding="utf-8")
            with patch.object(QemuManager, "is_pid_alive") as is_alive:
                self.assertFalse(QemuManager.stop_state_vm(path, "old-vm"))
            is_alive.assert_not_called()
            self.assertTrue(path.exists())

    def test_watchdog_warns_then_stops_idle_vm(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "state.json"
            log_path = Path(temp_dir) / "watchdog.log"
            path.write_text(
                json.dumps(
                    {
                        "pid": 321,
                        "token": "vm-token",
                        "idle_timeout_min": 0.001,
                        "last_activity": 1,
                        "watchdog_log": str(log_path),
                    }
                ),
                encoding="utf-8",
            )
            with patch(
                "qnx_box.core.vm_watchdog.QemuManager.stop_state_vm",
                return_value=True,
            ) as stop_vm:
                run_watchdog(path, "vm-token", poll_interval_sec=0.001, warning_grace_sec=0)

            stop_vm.assert_called_once_with(path, "vm-token")
            self.assertIn("WARNING:", log_path.read_text(encoding="utf-8"))
            self.assertIn("Stopped idle QEMU", log_path.read_text(encoding="utf-8"))

    def test_windows_interactive_pump_forwards_stdin(self):
        channel = MagicMock()
        channel.recv_ready.return_value = False
        channel.recv_stderr_ready.return_value = False
        channel.exit_status_ready.side_effect = [False, True]
        channel.recv_exit_status.return_value = 0
        terminal = MagicMock()
        terminal.isatty.return_value = True
        terminal.encoding = "utf-8"
        msvcrt = MagicMock()
        msvcrt.kbhit.side_effect = [True, False, False]
        msvcrt.getwch.return_value = "7"
        with (
            patch("qnx_box.core.interactive.sys.stdin", terminal),
            patch("qnx_box.core.interactive.os.name", "nt"),
            patch.dict(sys.modules, {"msvcrt": msvcrt}),
            patch("qnx_box.core.interactive.time.sleep"),
            patch("qnx_box.core.interactive.sys.stdout"),
        ):
            result = pump_interactive_channel(channel)
        self.assertEqual(result, 0)
        channel.send.assert_called_once_with(b"7")

    def test_interactive_pump_closes_cleanly_on_keyboard_interrupt(self):
        channel = MagicMock()
        channel.recv_ready.return_value = False
        channel.recv_stderr_ready.return_value = False
        channel.exit_status_ready.return_value = False
        channel.closed = False
        terminal = MagicMock()
        terminal.isatty.return_value = False
        with (
            patch("qnx_box.core.interactive.sys.stdin", terminal),
            patch(
                "qnx_box.core.interactive.time.sleep",
                side_effect=KeyboardInterrupt,
            ),
            patch("qnx_box.core.interactive.sys.stdout"),
        ):
            result = pump_interactive_channel(channel)
        self.assertEqual(result, 130)
        channel.close.assert_called_once()

    def test_interactive_remote_execution_requests_pty(self):
        deployer = Deployer(2222)
        deployer.client = MagicMock()
        channel = MagicMock()
        stdout = MagicMock()
        stdout.channel = channel
        stdin = MagicMock()
        deployer.client.exec_command.return_value = (stdin, stdout, MagicMock())
        with patch(
            "qnx_box.core.deployer.pump_interactive_channel",
            return_value=0,
        ):
            result = deployer.execute(
                "/home/qnxuser/qnx-box/app",
                timeout_sec=None,
                interactive=True,
            )
        self.assertEqual(result["exit_code"], 0)
        self.assertTrue(result["interactive"])
        deployer.client.exec_command.assert_called_once_with(
            "/home/qnxuser/qnx-box/app",
            timeout=None,
            get_pty=True,
        )
        stdin.close.assert_not_called()

    def test_shell_opens_interactive_ssh_session(self):
        deployer = Deployer(2222)
        deployer.client = MagicMock()
        channel = MagicMock()
        deployer.client.invoke_shell.return_value = channel
        with (
            patch(
                "qnx_box.core.deployer.sys.stdin",
                MagicMock(isatty=MagicMock(return_value=True)),
            ),
            patch(
                "qnx_box.core.deployer.pump_interactive_channel",
                return_value=0,
            ) as pump,
        ):
            self.assertEqual(deployer.shell(), 0)
        deployer.client.invoke_shell.assert_called_once()
        pump.assert_called_once_with(channel, on_activity=None)

    def test_cli_status_reports_stopped_vm(self):
        with (
            patch("qnx_box.core.qemu_manager.QemuManager.status", return_value={"status": "stopped"}),
            patch("builtins.print") as print_mock,
        ):
            self.assertEqual(main(["status"]), 0)
        print_mock.assert_called_once_with("QEMU VM is stopped.")

    def test_cli_run_reports_background_vm_controls(self):
        result = {
            "exit_code": 0,
            "stdout": "finished\n",
            "stderr": "",
            "telemetry": None,
            "telemetry_warning": None,
            "interactive": False,
            "vm": {"pid": 123, "ssh_port": 2222},
        }
        with (
            patch("qnx_box.core.orchestrator.run_project", return_value=result),
            patch("builtins.print") as print_mock,
        ):
            self.assertEqual(main(["run"]), 0)
        print_mock.assert_any_call(
            "QEMU VM remains running in the background "
            "(PID 123, forwarded SSH port 2222). Stop it with `qnx-box stop`."
        )

    def test_cli_stop_reports_stopped_vm(self):
        with (
            patch("qnx_box.core.qemu_manager.QemuManager.stop_vm", return_value=True),
            patch("builtins.print") as print_mock,
        ):
            self.assertEqual(main(["stop"]), 0)
        print_mock.assert_called_once_with("QEMU VM stopped.")

    def test_shell_requires_tty_before_starting_vm(self):
        with (
            patch(
                "qnx_box.cli.sys.stdin",
                MagicMock(isatty=MagicMock(return_value=False)),
            ),
            patch("qnx_box.core.qemu_manager.QemuManager.ensure_vm") as ensure_vm,
            patch("builtins.print") as print_mock,
        ):
            self.assertEqual(main(["shell"]), 1)
        ensure_vm.assert_not_called()
        print_mock.assert_called_once_with(
            "shell: qnx-box shell requires an interactive terminal"
        )


if __name__ == "__main__":
    unittest.main()
