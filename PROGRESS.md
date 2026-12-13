# QNX-Box Progress Checkpoint

## Objective
Complete the cross-platform core and CLI for QNX 8.0 build, run, test, and CI workflows, starting with verified Windows support.

## Done
- **VERIFIED:** Config validation, SDP discovery, architecture resolution, initialization, and CMake toolchain generation in [config.py](qnx_box/core/config.py).
- **VERIFIED:** Windows QNX compiler, raw-C source expansion, `qcc` cross-build, ELF verification, dependency parsing, and library bundling in [windows.py](qnx_box/core/compilers/windows.py), [build.py](qnx_box/core/build.py), and [bundler.py](qnx_box/core/bundler.py).
- **VERIFIED:** QEMU cached image staging/promotion, logging, IPv4 loopback SSH forwarding, SSH-banner readiness, early-exit reporting, Windows PID liveness, and CI teardown in [qemu_manager.py](qnx_box/core/qemu_manager.py).
- **VERIFIED:** Paramiko SSH/SFTP deployment, executable permissions, remote output capture, timeout handling, telemetry retrieval, and exit-code preservation in [deployer.py](qnx_box/core/deployer.py).
- **VERIFIED:** Architecture-matched `qnx-agent` upload and `--exec` wrapping, fresh telemetry retrieval, and direct-execution fallback in [target_agent.py](qnx_box/core/target_agent.py), [deployer.py](qnx_box/core/deployer.py), and [orchestrator.py](qnx_box/core/orchestrator.py).
- **VERIFIED:** Windows auto-build/cache from the checkout's C source for x86_64 and aarch64le; agent build failures are reported while the app uses direct execution, and telemetry is not retrieved for that run.
- **VERIFIED:** Windows QNX `qcc` builds and end-to-end `qnx-box run` / `qnx-box test` for both x86_64 and aarch64le on QNX/QEMU, using automatically built matching agents and returning timing telemetry.
- **VERIFIED:** Architecture-specific AArch64 QEMU launch configuration (`virt-5.2` machine, Cortex-A57, VirtIO block/network devices, and VirtIO RNG) on Windows.
- **VERIFIED:** Windows Web Studio workflow was previously tested by the user; the recent AArch64 end-to-end validation used the CLI.
- **IMPLEMENTED; RECONFIRMATION PENDING:** The native Linux compiler driver is present. Current end-to-end confirmation after recent changes is pending. Automatic missing-agent builds remain Windows-only.
- **LIMITATION:** The current QEMU image sets `OPT_SECURE_PROCFS='yes'` and denies agent uid/euid 1000 access to `/proc/<pid>/ctl` and `/proc/<pid>/as` with EPERM, including its own process and PID 1. Run telemetry indicates `proc_access: denied`; the Studio stats route exposes the same target result. No image security setting was changed.
- **VERIFIED:** All 73 Python unit tests pass on Windows, including architecture-specific QEMU launch, agent caching/failure fallback, deployment, orchestration, and Studio API coverage.
- **VERIFIED:** Run/test orchestration and CLI dispatch in [orchestrator.py](qnx_box/core/orchestrator.py) and [cli.py](qnx_box/cli.py).
- **VERIFIED:** SDP environment batch output is suppressed in the Windows build and QEMU image batch scripts; target stdout is printed once by the CLI.
- **VERIFIED:** `qnx-box run` on [01-hello-qnx](examples/01-hello-qnx) cross-built and ran successfully; output showed `Hello from QNX 8.0` once.
- **VERIFIED:** `qnx-box test --ci` previously completed end-to-end on [01-hello-qnx](examples/01-hello-qnx), including VM teardown.
- **VERIFIED:** CI workflow export in [ci_generator.py](qnx_box/core/ci_generator.py), including CLI and Flask API wiring plus generated-YAML validation.

## Decisions
- Use Python 3.11+, Conda `qnx-box-env`, `requirements.txt`, and classic `setup.py`; do not use `uv` or `pyproject.toml`.
- Keep orchestration in `qnx_box/core/`, with thin CLI and Flask integration.
- Prioritize native Windows, then Linux, then macOS Docker.
- Use QNX 8.0 `x86_64` or `aarch64le`, `nto*-readelf`, QEMU, Paramiko, and SFTP.
- Preserve target exit codes and clean up QEMU in `--ci` mode.

## Next Steps
1. Get confirmation of the Linux build/run/test path against the current code.
2. Implement the macOS Docker compiler driver and verify its build path.


## Blockers
- None currently.
