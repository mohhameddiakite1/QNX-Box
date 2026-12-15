import os
import shlex
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from qnx_box.core.compilers.mac_docker import MacDockerCompiler
from qnx_box.core.config import ConfigError
from qnx_box.core.mac_container import ContainerLease, release_vm_container
from qnx_box.core.qemu_manager import QemuManager


class MacDockerTests(unittest.TestCase):
    def test_container_override_and_invalid_script(self):
        with patch.dict(os.environ, {"QNX_BOX_DOCKER_CONTAINER": "local"}):
            compiler = MacDockerCompiler({"docker": {"container": "shared"}})
            self.assertEqual(compiler.container, "local")
        with patch.dict(os.environ, {}, clear=True):
            with self.assertRaisesRegex(ConfigError, "absolute"):
                MacDockerCompiler({"docker": {"container": "sdk", "sdp_env": "relative"}})

    def test_maps_nested_project_to_most_specific_writable_mount(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            project = root / "repo with spaces" / "example"
            project.mkdir(parents=True)
            mounts = [
                {"Type": "bind", "RW": True, "Source": str(root), "Destination": "/all"},
                {"Type": "bind", "RW": True, "Source": str(project.parent), "Destination": "/work"},
            ]
            self.assertEqual(MacDockerCompiler.mapped_path(project, mounts), "/work/example")
            mounts[1]["RW"] = False
            with self.assertRaisesRegex(ConfigError, "read-only"):
                MacDockerCompiler.mapped_path(project, mounts)
            with self.assertRaisesRegex(ConfigError, "writable bind mount"):
                MacDockerCompiler.mapped_path(root.parent, mounts)

    def test_executes_with_setup_script_as_argument(self):
        compiler = MacDockerCompiler({"docker": {"container": "sdk", "sdp_env": "/opt/qnx/qnxsdp-env.sh"}})
        process = subprocess.CompletedProcess([], 0, "output", "")
        with (
            patch.object(compiler, "workdir", return_value="/work with spaces"),
            patch.object(compiler, "environment_script", return_value="/opt/qnx/qnxsdp-env.sh"),
            patch("qnx_box.core.compilers.mac_docker.subprocess.run", return_value=process) as run,
        ):
            self.assertEqual(compiler.run(".", "qcc main.c").stdout, "output")
        args = run.call_args.args[0]
        self.assertEqual(args[2:6], ["--workdir", "/work with spaces", "--", "sdk"])
        self.assertEqual(args[-2:], ["/opt/qnx/qnxsdp-env.sh", "qcc main.c"])

    def test_discovery_requires_a_unique_script(self):
        compiler = MacDockerCompiler({"docker": {"container": "sdk"}})
        with patch.object(compiler, "_exec", return_value=subprocess.CompletedProcess([], 0, "/a\n/b\n", "")):
            with self.assertRaisesRegex(ConfigError, "uniquely discover"):
                compiler.environment_script("/workspace")

    def test_owned_container_stops_after_last_operation(self):
        container_id = "a" * 64
        info = {"id": container_id, "running": False, "started_at": "", "mounts": []}
        compiler = MacDockerCompiler({"docker": {"container": container_id}})

        def docker(operation, *_args):
            if operation == "start":
                info.update(running=True, started_at="first")
            elif operation == "stop":
                info["running"] = False

        with (
            tempfile.TemporaryDirectory() as temp,
            patch("qnx_box.core.mac_container.Path.home", return_value=Path(temp)),
            patch.object(compiler, "inspect", side_effect=lambda: dict(info)),
            patch.object(compiler, "_docker", side_effect=docker) as invoke,
        ):
            with ContainerLease(compiler):
                with ContainerLease(compiler):
                    self.assertTrue(info["running"])
                self.assertTrue(info["running"])
            self.assertFalse(info["running"])
            self.assertEqual([call.args[0] for call in invoke.call_args_list], ["start", "stop"])

    def test_preexisting_container_is_never_stopped(self):
        container_id = "b" * 64
        info = {"id": container_id, "running": True, "started_at": "first", "mounts": []}
        compiler = MacDockerCompiler({"docker": {"container": container_id}})
        with (
            tempfile.TemporaryDirectory() as temp,
            patch("qnx_box.core.mac_container.Path.home", return_value=Path(temp)),
            patch.object(compiler, "inspect", return_value=info),
            patch.object(compiler, "_docker") as invoke,
            patch("builtins.print") as notify,
        ):
            with ContainerLease(compiler):
                pass
        invoke.assert_not_called()
        self.assertIn("remains running", notify.call_args.args[0])

    def test_preexisting_container_is_reported_when_vm_ends(self):
        container_id = "f" * 64
        info = {"id": container_id, "running": True, "started_at": "first", "mounts": []}
        compiler = MacDockerCompiler({"docker": {"container": container_id}})
        with (
            tempfile.TemporaryDirectory() as temp,
            patch("qnx_box.core.mac_container.Path.home", return_value=Path(temp)),
            patch.object(MacDockerCompiler, "inspect", return_value=info),
            patch.object(MacDockerCompiler, "_docker") as invoke,
            patch("builtins.print") as notify,
        ):
            with ContainerLease(compiler) as lease:
                state = lease.retain_for_vm("vm-token")
            notify.assert_not_called()
            release_vm_container(state, "vm-token")
        invoke.assert_not_called()
        self.assertIn("remains running", notify.call_args.args[0])

    def test_vm_retention_stops_only_same_started_instance(self):
        container_id = "c" * 64
        info = {"id": container_id, "running": False, "started_at": "", "mounts": []}
        compiler = MacDockerCompiler({"docker": {"container": container_id}})

        def docker(operation, *_args):
            if operation == "start":
                info.update(running=True, started_at="first")
            elif operation == "stop":
                info["running"] = False

        with (
            tempfile.TemporaryDirectory() as temp,
            patch("qnx_box.core.mac_container.Path.home", return_value=Path(temp)),
            patch.object(MacDockerCompiler, "inspect", side_effect=lambda: dict(info)),
            patch.object(MacDockerCompiler, "_docker", side_effect=docker) as invoke,
        ):
            with ContainerLease(compiler) as lease:
                state = lease.retain_for_vm("vm-token")
            self.assertTrue(info["running"])
            info["started_at"] = "externally-restarted"
            release_vm_container(state, "vm-token")
            self.assertTrue(info["running"])
            self.assertNotIn("stop", [call.args[0] for call in invoke.call_args_list])

    def test_auto_remove_container_is_not_started(self):
        container_id = "d" * 64
        info = {
            "id": container_id, "running": False, "started_at": "",
            "mounts": [], "auto_remove": True,
        }
        compiler = MacDockerCompiler({"docker": {"container": container_id}})
        with (
            tempfile.TemporaryDirectory() as temp,
            patch("qnx_box.core.mac_container.Path.home", return_value=Path(temp)),
            patch.object(compiler, "inspect", return_value=info),
            patch.object(compiler, "_docker") as invoke,
            self.assertRaisesRegex(ConfigError, "auto-remove"),
        ):
            with ContainerLease(compiler):
                self.fail("An auto-remove container must not be started")
        invoke.assert_not_called()

    def test_failure_stops_container_started_by_qnx_box(self):
        container_id = "e" * 64
        info = {"id": container_id, "running": False, "started_at": "", "mounts": []}
        compiler = MacDockerCompiler({"docker": {"container": container_id}})

        def docker(operation, *_args):
            if operation == "start":
                info.update(running=True, started_at="first")
            elif operation == "stop":
                info["running"] = False

        with (
            tempfile.TemporaryDirectory() as temp,
            patch("qnx_box.core.mac_container.Path.home", return_value=Path(temp)),
            patch.object(compiler, "inspect", side_effect=lambda: dict(info)),
            patch.object(compiler, "_docker", side_effect=docker),
            self.assertRaisesRegex(RuntimeError, "build failed"),
        ):
            with ContainerLease(compiler):
                raise RuntimeError("build failed")
        self.assertFalse(info["running"])

    def test_build_uses_container_and_correct_generated_architecture(self):
        from qnx_box.core.build import build_project

        with tempfile.TemporaryDirectory() as temp:
            project = Path(temp)
            (project / "main.c").write_text("int main(void) { return 0; }\n")
            (project / "qnx.yaml").write_text(
                "project: {name: test}\n"
                "target: {arch: auto}\n"
                "docker: {container: sdk}\n"
                "build: {system: single-file, cmd: 'qcc -Vgcc_ntox86_64 main.c -o .qnx-box/build/app', "
                "artifact: .qnx-box/build/app}\n"
                "run: {cmd: ./app}\n"
            )
            compiler = unittest.mock.MagicMock()

            def build(_project, command):
                self.assertIn("-Vgcc_ntoaarch64le", command)
                header = bytearray(20)
                header[:6] = b"\x7fELF\x02\x01"
                header[18:20] = (183).to_bytes(2, "little")
                (project / ".qnx-box/build/app").write_bytes(header)
                return 0

            compiler.build.side_effect = build
            compiler.bundle.return_value = {
                "bundle_dir": str(project / ".qnx-box/bundle/lib"),
                "bundled": ["libc.so.6"], "unresolved": [],
            }
            with (
                patch("qnx_box.core.build.platform.system", return_value="Darwin"),
                patch("qnx_box.core.config.platform.machine", return_value="arm64"),
                patch("qnx_box.core.build.MacDockerCompiler", return_value=compiler),
                patch("qnx_box.core.build.ContainerLease"),
                patch("qnx_box.core.build.discover_sdp") as discover,
            ):
                result = build_project(project)
            discover.assert_not_called()
            self.assertEqual(result["architecture"], "aarch64le")
            self.assertEqual(result["bundled_libraries"], ["libc.so.6"])
            self.assertIsNone(result["sdp"])

    def test_macos_prefers_raw_when_both_disk_formats_exist(self):
        manager = object.__new__(QemuManager)
        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp)
            (directory / "disk-qemu").touch()
            (directory / "disk-qemu.vmdk").touch()
            with patch("qnx_box.core.qemu_manager.platform.system", return_value="Darwin"):
                self.assertEqual(manager._disk_path(directory).name, "disk-qemu")

    def test_macos_arm_vm_uses_native_qemu_and_explicit_raw_format(self):
        with tempfile.TemporaryDirectory() as temp:
            project = Path(temp)
            (project / "qnx.yaml").write_text(
                "project: {name: test}\n"
                "target: {arch: aarch64le}\n"
                "build: {cmd: 'qcc main.c', artifact: app}\n"
                "run: {cmd: ./app}\n"
            )
            manager = QemuManager(project, project / "state.json")
            disk = project / "disk,dir" / "disk-qemu"
            process = unittest.mock.MagicMock()
            process.pid = 12345
            process.poll.return_value = None
            with (
                patch.dict(os.environ, {}, clear=True),
                patch("qnx_box.core.qemu_manager.platform.system", return_value="Darwin"),
                patch("qnx_box.core.qemu_manager.Path.home", return_value=project),
                patch("qnx_box.core.qemu_manager.shutil.which", return_value="/usr/local/bin/qemu-system-aarch64") as which,
                patch("qnx_box.core.qemu_manager.subprocess.Popen", return_value=process) as popen,
                patch.object(manager, "reuse_or_clear_state", return_value=None),
                patch.object(manager, "require_built_configuration"),
                patch.object(manager, "resolve_image", return_value=(disk, project / "ifs.bin")),
                patch.object(manager, "allocate_port", side_effect=[23456, 23457]),
                patch.object(manager, "is_ssh_ready", return_value=True),
                patch.object(manager, "_ensure_watchdog"),
            ):
                manager.start_vm()
            which.assert_called_once_with("qemu-system-aarch64")
            command = popen.call_args.args[0]
            self.assertIn(
                f"file={str(disk).replace(',', ',,')},format=raw,if=none,id=drv0",
                command,
            )
            self.assertIn("virtio-blk-device,drive=drv0", command)

    def test_macos_image_build_stages_in_project_and_promotes_raw_image(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            project = root / "project"
            project.mkdir()
            manager = object.__new__(QemuManager)
            manager.project_dir = project
            manager.architecture = "x86_64"
            manager.config = {"docker": {"container": "sdk"}}
            compiler = unittest.mock.MagicMock()

            def generate(_project, command):
                staging = project / shlex.split(command)[1]
                self.assertEqual(list(staging.iterdir()), [])
                output = staging / "output"
                output.mkdir()
                (output / "disk-qemu").write_bytes(b"\0" * 512)
                (output / "disk-qemu.vmdk").write_text(
                    '# Disk DescriptorFile\nparentCID=ffffffff\n'
                    'isNativeSnapshot="no"\ncreateType="monolithicFlat"\n'
                    'RW 1 FLAT "disk-qemu" 0\n',
                    encoding="ascii",
                )
                (output / "ifs.bin").write_bytes(b"kernel")
                (output / "unneeded-build-file").write_bytes(b"temporary")
                return subprocess.CompletedProcess([], 0, "", "")

            compiler.run.side_effect = generate
            cache = root / "cache" / "x86_64"
            with (
                patch("qnx_box.core.qemu_manager.platform.system", return_value="Darwin"),
                patch("qnx_box.core.qemu_manager.MacDockerCompiler", return_value=compiler),
            ):
                manager._build_image(cache, None)
            self.assertEqual((cache / "output/disk-qemu").read_bytes(), b"\0" * 512)
            self.assertFalse((cache / "output/unneeded-build-file").exists())
            self.assertFalse(list((project / ".qnx-box").iterdir()))

    def test_studio_reports_stopped_container_without_starting_it(self):
        import qnx_box.server as server

        config = {"target": {"arch": "x86_64"}, "docker": {"container": "sdk"}}
        compiler = unittest.mock.MagicMock()
        compiler.inspect.return_value = {"running": False}
        manager = unittest.mock.MagicMock()
        manager._read_state.return_value = {}
        with (
            patch("qnx_box.server.platform.system", return_value="Darwin"),
            patch("qnx_box.server.load_project", return_value=config),
            patch("qnx_box.server.MacDockerCompiler", return_value=compiler),
            patch("qnx_box.server.QemuManager", return_value=manager),
        ):
            status = server._real_status()
        self.assertEqual(status["container_status"], "stopped")
        self.assertFalse(status["sdp_found"])
        compiler._docker.assert_not_called()
        compiler.environment_script.assert_not_called()


if __name__ == "__main__":
    unittest.main()
