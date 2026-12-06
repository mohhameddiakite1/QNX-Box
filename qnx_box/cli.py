"""Command-line entrypoint for QNX-Box."""

import argparse


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="qnx_box.py",
        description="Cross-platform QNX 8.0 build, run, and CI orchestrator",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    subparsers.add_parser("init", help="Initialize qnx.yaml")
    subparsers.add_parser("build", help="Cross-compile and bundle artifacts")

    run_parser = subparsers.add_parser("run", help="Build, deploy, and run")
    run_parser.add_argument("--ci", action="store_true")

    test_parser = subparsers.add_parser("test", help="Run the project test command")
    test_parser.add_argument("--ci", action="store_true")

    subparsers.add_parser("export-ci", help="Generate GitHub Actions CI")

    studio_parser = subparsers.add_parser("studio", help="Start the Web Control Studio")
    studio_parser.add_argument("--port", type=int, default=5050)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.command == "studio":
        from qnx_box.server import create_app

        create_app().run(host="127.0.0.1", port=args.port)
        return 0
    print(f"{args.command}: not implemented")
    return 0
