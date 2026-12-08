# QNX-Box Progress Checkpoint

## Objective
Complete the cross-platform core and CLI for QNX 8.0 build, run, test, and CI workflows, starting with verified Windows support.

## Done
- **VERIFIED:** Config validation, SDP discovery, architecture resolution, initialization, and CMake toolchain generation in [config.py](qnx_box/core/config.py).
- **VERIFIED:** Windows QNX compiler, raw-C source expansion, `qcc` cross-build, ELF verification, dependency parsing, and library bundling in [windows.py](qnx_box/core/compilers/windows.py), [build.py](qnx_box/core/build.py), and [bundler.py](qnx_box/core/bundler.py).
- **VERIFIED:** QEMU cached image staging/promotion, logging, IPv4 loopback SSH forwarding, SSH-banner readiness, early-exit reporting, Windows PID liveness, and CI teardown in [qemu_manager.py](qnx_box/core/qemu_manager.py).
- **VERIFIED:** Paramiko SSH/SFTP deployment, executable permissions, remote output capture, timeout handling, telemetry retrieval, and exit-code preservation in [deployer.py](qnx_box/core/deployer.py).
- **VERIFIED:** Run/test orchestration and CLI dispatch in [orchestrator.py](qnx_box/core/orchestrator.py) and [cli.py](qnx_box/cli.py).
- **VERIFIED:** SDP environment batch output is suppressed in the Windows build and QEMU image batch scripts; target stdout is printed once by the CLI.
- **VERIFIED:** `qnx-box run` on [01-hello-qnx](examples/01-hello-qnx) cross-built and ran successfully; output showed `Hello from QNX 8.0` once.
- **VERIFIED:** `qnx-box test --ci` previously completed end-to-end on [01-hello-qnx](examples/01-hello-qnx), including VM teardown.
- **VERIFIED:** 32 unit tests pass; modified Python files pass syntax compilation and import checks.
- **VERIFIED:** CI workflow export in [ci_generator.py](qnx_box/core/ci_generator.py), including CLI and Flask API wiring plus generated-YAML validation.

## Decisions
- Use Python 3.11+, Conda `qnx-box-env`, `requirements.txt`, and classic `setup.py`; do not use `uv` or `pyproject.toml`.
- Keep orchestration in `qnx_box/core/`, with thin CLI and Flask integration.
- Prioritize native Windows, then Linux, then macOS Docker.
- Use QNX 8.0 `x86_64` or `aarch64le`, `nto*-readelf`, QEMU, Paramiko, and SFTP.
- Preserve target exit codes and clean up QEMU in `--ci` mode.

## Next Steps
1. Implement Linux and macOS compiler drivers.
2. Expand focused unit and Windows end-to-end coverage for deployment, VM lifecycle, run/test orchestration, and CI export.

## Blockers
- None currently.
