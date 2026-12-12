import unittest
from unittest.mock import MagicMock, patch

import qnx_box.server as server


class StudioApiTests(unittest.TestCase):
    def setUp(self):
        self.stdout_patch = patch.object(
            server.sys,
            "stdout",
            server._TeeStream(server.sys.stdout),
        )
        self.stdout_patch.start()
        self.app = server.create_app()
        self.app.config.update(TESTING=True)
        self.client = self.app.test_client()
        with server._shell_lock:
            server._shell_session = None

    def tearDown(self):
        with server._shell_lock:
            session = server._shell_session
            server._shell_session = None
            if session is not None:
                session["deployer"].close()
        self.stdout_patch.stop()

    def test_run_calls_noninteractive_runner_without_ci_argument(self):
        result = {"success": True, "exit_code": 0, "stdout": "", "stderr": ""}
        with patch("qnx_box.server.run_project", return_value=result) as run_project:
            response = self.client.post("/api/run", json={"mode": "run", "ci": True})

        self.assertEqual(response.status_code, 200)
        run_project.assert_called_once_with(".", interactive=False)

    def test_run_test_mode_calls_test_project_without_ci_argument(self):
        result = {"success": True, "exit_code": 0, "stdout": "", "stderr": ""}
        with patch("qnx_box.server.test_project", return_value=result) as test_project:
            response = self.client.post("/api/run", json={"mode": "test", "ci": True})

        self.assertEqual(response.status_code, 200)
        test_project.assert_called_once_with(".")

    def test_run_rejects_unknown_mode(self):
        response = self.client.post("/api/run", json={"mode": "shell"})

        self.assertEqual(response.status_code, 400)
        self.assertIn("mode must be", response.get_json()["error"])

    def test_status_returns_live_vm_fields(self):
        manager = MagicMock()
        manager._read_state.return_value = {
            "pid": 123,
            "ssh_port": 2222,
            "arch": "x86_64",
            "started_at": 88,
            "last_activity": 98,
        }
        manager.is_pid_alive.return_value = True
        manager.is_ssh_ready.return_value = True
        with (
            patch("qnx_box.server.QemuManager", return_value=manager),
            patch("qnx_box.server.load_project", return_value={}),
            patch(
                "qnx_box.server.resolve_architecture",
                return_value="x86_64",
            ),
            patch("qnx_box.server.discover_sdp"),
            patch("qnx_box.server.time.time", return_value=100),
        ):
            response = self.client.get("/api/status")

        self.assertEqual(response.status_code, 200)
        status = response.get_json()
        self.assertTrue(status["qemu_running"])
        self.assertEqual(status["qemu_pid"], 123)
        self.assertEqual(status["ssh_port"], 2222)
        self.assertTrue(status["ssh_ready"])
        self.assertEqual(status["uptime_sec"], 12)
        self.assertEqual(status["idle_sec"], 2)

    def test_stop_stops_vm(self):
        with patch("qnx_box.server.QemuManager") as manager_class:
            manager_class.return_value.stop_vm.return_value = True
            response = self.client.post("/api/stop")

        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.get_json()["stopped"])
        self.assertTrue(response.get_json()["success"])
        self.assertIn("duration_ms", response.get_json())
        manager_class.assert_called_once_with(None)
        manager_class.return_value.stop_vm.assert_called_once_with()

    def test_stop_closes_active_shell_before_stopping_vm(self):
        deployer = MagicMock()
        with server._shell_lock:
            server._shell_session = {
                "id": "test-session",
                "channel": MagicMock(),
                "deployer": deployer,
                "manager": MagicMock(),
                "token": "",
            }
        with patch("qnx_box.server.QemuManager") as manager_class:
                manager_class.return_value.stop_vm.return_value = True
                response = self.client.post("/api/stop")

        self.assertEqual(response.status_code, 200)
        deployer.close.assert_called_once_with()
        manager_class.return_value.stop_vm.assert_called_once_with()
        with server._shell_lock:
            self.assertIsNone(server._shell_session)

    def test_shell_open_input_output_and_close(self):
        manager = MagicMock()
        manager.ensure_vm.return_value = {"ssh_port": 2222, "token": "vm-token"}
        channel = MagicMock()
        channel.recv_ready.side_effect = [True, False]
        channel.recv.return_value = b"QNX shell\r\n"
        channel.closed = False
        channel.exit_status_ready.return_value = False
        deployer = MagicMock()
        deployer.client.invoke_shell.return_value = channel

        with (
            patch("qnx_box.server.QemuManager", return_value=manager),
            patch("qnx_box.server.Deployer", return_value=deployer),
        ):
            opened = self.client.post("/api/shell")
            session_id = opened.get_json()["session_id"]

            sent = self.client.post(
                f"/api/shell/{session_id}/input",
                json={"data": "uname\n"},
            )
            output = self.client.get(f"/api/shell/{session_id}/output")
            closed = self.client.post(f"/api/shell/{session_id}/close")

        self.assertEqual(opened.status_code, 200)
        self.assertEqual(sent.status_code, 200)
        self.assertEqual(output.get_json()["output"], "QNX shell\r\n")
        self.assertTrue(output.get_json()["active"])
        self.assertEqual(closed.status_code, 200)
        channel.sendall.assert_called_once_with(b"uname\n")
        deployer.close.assert_called_once_with()
        self.assertEqual(manager.touch_activity.call_count, 2)
        self.assertEqual(
            self.client.get(f"/api/shell/{session_id}/output").status_code,
            404,
        )

    def test_shell_input_rejects_invalid_or_oversized_data(self):
        with server._shell_lock:
            server._shell_session = {
                "id": "test-session",
                "channel": MagicMock(),
                "deployer": MagicMock(),
                "manager": MagicMock(),
                "token": "",
            }

        response = self.client.post(
            "/api/shell/test-session/input",
            json={"data": "x" * 4097},
        )

        self.assertEqual(response.status_code, 400)
        self.assertIn("4096", response.get_json()["error"])


if __name__ == "__main__":
    unittest.main()
