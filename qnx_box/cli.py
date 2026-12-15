"""Command-line entrypoint for QNX-Box."""

import argparse
import os
import platform
import sys


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="qnx-box",
        description="Cross-platform QNX 8.0 build, run, and CI orchestrator",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    subparsers.add_parser("init", help="Initialize qnx.yaml")
    subparsers.add_parser("build", help="Cross-compile and bundle artifacts")

    subparsers.add_parser("run", help="Build, deploy, and run")
    subparsers.add_parser("test", help="Run tests and stop QEMU afterward")
    subparsers.add_parser("status", help="Inspect the QNX QEMU VM")
    subparsers.add_parser("stop", help="Stop the tracked QNX QEMU VM")
    subparsers.add_parser("shell", help="Open an interactive shell in QNX")

    subparsers.add_parser("export-ci", help="Generate GitHub Actions CI")

    studio_parser = subparsers.add_parser("studio", help="Start the Web Control Studio")
    studio_parser.add_argument("--port", type=int, default=5050)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)

    if args.command == "init":
        from qnx_box.core.config import (
            ConfigError,
            configure_docker_container,
            init_project,
        )

        try:
            result = init_project(".")
            if result["created"]:
                print("Initialized qnx.yaml")
            updated = False
            if platform.system() == "Darwin":
                docker = result["config"].get("docker")
                if docker is not None and not isinstance(docker, dict):
                    raise ConfigError("docker must be a mapping")
                current = docker.get("container") if docker else None
                if current is not None and not isinstance(current, str):
                    raise ConfigError("docker.container must be a string")
                override = os.environ.get("QNX_BOX_DOCKER_CONTAINER", "")
                if not current or not current.strip():
                    current = None
                    if sys.stdin.isatty():
                        try:
                            container = input(
                                "Existing Docker container name or ID "
                                "(leave blank to configure later): "
                            ).strip()
                        except EOFError:
                            container = ""
                        if container:
                            configure_docker_container(".", container)
                            print("Saved Docker container in qnx.yaml")
                            current = container
                            updated = True
                        else:
                            print("No Docker container saved.")
                    if not current and not override:
                        print(
                            "Set docker.container in qnx.yaml or "
                            "QNX_BOX_DOCKER_CONTAINER before building on macOS."
                        )
                if override:
                    if not override.strip():
                        print(
                            "Warning: QNX_BOX_DOCKER_CONTAINER is blank and will "
                            "prevent macOS builds; unset it or supply a container."
                        )
                    elif not current:
                        print("Using QNX_BOX_DOCKER_CONTAINER for macOS builds.")
                    elif override.strip() != current.strip():
                        print(
                            "Note: QNX_BOX_DOCKER_CONTAINER overrides "
                            "the saved container."
                        )
            if not result["created"] and not updated:
                print("qnx.yaml already exists; left unchanged")
            return 0
        except (ConfigError, OSError) as exc:
            print(f"init: {exc}")
            return 1
        except KeyboardInterrupt:
            print("\ninit cancelled")
            return 130

    if args.command == "studio":
        from qnx_box.server import create_app

        create_app().run(host="127.0.0.1", port=args.port)
        return 0

    if args.command == "status":
        from qnx_box.core.qemu_manager import QemuError, QemuManager

        try:
            status = QemuManager(None).status()
            if status["status"] == "stopped":
                print("QEMU VM is stopped.")
            else:
                ssh_status = "ready" if status["ssh_ready"] else "not ready"
                uptime = _format_duration(status["uptime_sec"])
                idle = _format_duration(status["idle_sec"])
                print(
                    f"QEMU VM is running: PID {status['pid']}, "
                    f"SSH port {status['ssh_port']} ({ssh_status}), "
                    f"arch {status['arch']}, uptime {uptime}, idle {idle}."
                )
                timeout = status.get("idle_timeout_min", 20)
                if timeout:
                    print(
                        f"Idle auto-stop is set to {timeout} minutes. "
                        "View watchdog messages in ~/.qnx-box/logs/vm-watchdog.log."
                    )
            return 0
        except QemuError as exc:
            print(f"status: {exc}")
            return 1

    if args.command == "stop":
        from qnx_box.core.qemu_manager import QemuError, QemuManager

        try:
            stopped = QemuManager(None).stop_vm()
            print("QEMU VM stopped." if stopped else "No running tracked QEMU VM.")
            return 0
        except QemuError as exc:
            print(f"stop: {exc}")
            return 1

    if args.command == "build":
        from qnx_box.core.build import BuildError, build_project
        from qnx_box.core.config import ConfigError

        try:
            result = build_project(".")
            print(f"Build succeeded: {result['artifact']}")
            if result["bundled_libraries"]:
                print(
                    "Bundled libraries: "
                    + ", ".join(result["bundled_libraries"])
                )
            if result["unresolved_dependencies"]:
                print(
                    "Unresolved dependencies: "
                    + ", ".join(result["unresolved_dependencies"])
                )
            return 0
        except (ConfigError, BuildError, OSError) as exc:
            print(f"build: {exc}")
            return 1

    if args.command in ("run", "test"):
        from qnx_box.core.orchestrator import (
            RunError,
            run_project,
            test_project,
        )

        try:
            operation = run_project if args.command == "run" else test_project
            result = operation(".")
            if result["stderr"]:
                print(result["stderr"], end="")
            if result["stdout"] and not result.get("interactive", False):
                print(result["stdout"], end="")
            if result["telemetry"] is not None:
                print(f"Telemetry: {result['telemetry']}")
            if result.get("telemetry_warning"):
                print(result["telemetry_warning"])
            if args.command == "run" and result.get("vm"):
                vm = result["vm"]
                print(
                    f"QEMU VM remains running in the background "
                    f"(PID {vm['pid']}, forwarded SSH port {vm['ssh_port']}). "
                    "Stop it with `qnx-box stop`."
                )
            elif args.command == "test":
                print("QEMU VM stopped after test.")
            return int(result["exit_code"])
        except RunError as exc:
            print(f"{args.command}: {exc}")
            return 1

    if args.command == "shell":
        from qnx_box.core.deployer import Deployer, DeployError
        from qnx_box.core.config import ConfigError
        from qnx_box.core.qemu_manager import QemuError, QemuManager

        if not sys.stdin.isatty():
            print("shell: qnx-box shell requires an interactive terminal")
            return 1

        manager = None
        deployer = None
        try:
            manager = QemuManager(".")
            vm = manager.ensure_vm()
            token = str(vm.get("token", ""))
            deployer = Deployer(ssh_port=int(vm["ssh_port"]))
            deployer.connect()
            return deployer.shell(
                on_activity=lambda: manager.touch_activity(token)
            )
        except (ConfigError, DeployError, QemuError) as exc:
            print(f"shell: {exc}")
            return 1
        finally:
            if deployer is not None:
                deployer.close()

    if args.command == "export-ci":
        from qnx_box.core.ci_generator import export_ci
        from qnx_box.core.config import ConfigError

        try:
            result = export_ci(".", write_file=True)
            print(f"CI workflow written: {result['path']}")
            return 0
        except (ConfigError, OSError) as exc:
            print(f"export-ci: {exc}")
            return 1
    print(f"{args.command}: not implemented")
    return 0


def _format_duration(seconds: int | None) -> str:
    if seconds is None:
        return "unknown"
    hours, remainder = divmod(seconds, 3600)
    minutes, seconds = divmod(remainder, 60)
    if hours:
        return f"{hours}h {minutes}m"
    if minutes:
        return f"{minutes}m {seconds}s"
    return f"{seconds}s"
