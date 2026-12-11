"""Command-line entrypoint for QNX-Box."""

import argparse


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="qnx-box",
        description="Cross-platform QNX 8.0 build, run, and CI orchestrator",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    subparsers.add_parser("init", help="Initialize qnx.yaml")
    subparsers.add_parser("build", help="Cross-compile and bundle artifacts")

    run_parser = subparsers.add_parser("run", help="Build, deploy, and run")
    run_parser.add_argument("--ci", action="store_true")

    test_parser = subparsers.add_parser("test", help="Run the project test command")
    test_parser.add_argument("--ci", action="store_true", help=argparse.SUPPRESS)

    subparsers.add_parser("export-ci", help="Generate GitHub Actions CI")

    studio_parser = subparsers.add_parser("studio", help="Start the Web Control Studio")
    studio_parser.add_argument("--port", type=int, default=5050)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)

    if args.command == "init":
        from qnx_box.core.config import ConfigError, init_project

        try:
            result = init_project(".")
            if result["created"]:
                print("Initialized qnx.yaml")
            else:
                print("qnx.yaml already exists; left unchanged")
            return 0
        except ConfigError as exc:
            print(f"init: {exc}")
            return 1

    if args.command == "studio":
        from qnx_box.server import create_app

        create_app().run(host="127.0.0.1", port=args.port)
        return 0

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
        except (ConfigError, BuildError) as exc:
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
            result = operation(".", ci=args.ci)
            if result["stderr"]:
                print(result["stderr"], end="")
            if result["stdout"]:
                print(result["stdout"], end="")
            if result["telemetry"] is not None:
                print(f"Telemetry: {result['telemetry']}")
            return int(result["exit_code"])
        except RunError as exc:
            print(f"{args.command}: {exc}")
            return 1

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
