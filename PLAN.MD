# Plan: Complete the QNX-Box Core and CLI

**TL;DR:** Turn the argparse skeleton and stubbed core modules into one shared, testable orchestration layer, then wire every CLI command to it. Build and verify Windows natively first, add Linux and macOS Docker drivers, and leave Flask UI implementation to the existing team boundary while providing the core APIs it can consume.

**Current baseline:**
- `qnx_box.py` delegates to `qnx_box/cli.py`; argparse defines `init`, `build`, `run`, `test`, `export-ci`, and `studio`, but non-studio commands are stubs.
- `load_project()` is the only working config behavior; SDP discovery, validation, initialization, and CMake generation are absent.
- Every compiler driver and every core engine module (`bundler`, `qemu_manager`, `deployer`, `ci_generator`) is a stub.
- `qnx.yaml` in the hello example confirms the documented project schema.
- The target must remain QNX 8.0 `x86_64` or `aarch64le`, using `qcc`, `nto*-readelf`, QEMU, Paramiko, and SFTP.

**Steps**

1. **Establish one core API and schema contract**
   - In `qnx_box/core/config.py`, define validation for `project`, `target`, `sdp`, `build`, and `run`.
   - Preserve `target.arch`, `target.cpus`, `target.memory`, `target.extra_qemu_args`, `target.image_path`, and `run.timeout_sec`.
   - Define shared result dictionaries for success/failure, logs, artifact path, bundled libraries, exit code, and telemetry.
   - Add internal exceptions for missing config, missing SDP, unsupported architecture, build failure, VM failure, and deployment failure.
   - Keep CLI and future Studio calls in headless `qnx_box/core/` functions rather than in CLI or Flask handlers.

2. **Implement project discovery and initialization**
   - Add project detection in `qnx_box/core/config.py` for `CMakeLists.txt`, `Makefile`, or raw `.c/.cpp` sources.
   - Implement `init_project(project_dir)`: generate `qnx.yaml`, create `.qnx-box/`, and generate `.qnx-box/qnx800.toolchain.cmake` for CMake projects.
   - Generate documented CMake, Makefile, or single-file build commands and artifact paths.
   - Implement 3-tier SDP discovery: `qnx.yaml sdp.path`, `QNX_SDP_PATH`/`QNX_TARGET`, then standard Windows, Linux, and user-local paths.
   - Resolve `arch: auto`: Windows/Linux default to `x86_64`; Apple Silicon chooses `aarch64le`.
   - Map architecture to `-Vgcc_nto...`, `nto*-readelf`, and QEMU executable names.

3. **Implement native compiler drivers**
   - Expand `qnx_box/core/compilers/base.py` only as needed for working directory and process exit semantics.
   - Implement `WindowsCompiler` with the SDP batch file and `cmd.exe /c`, preserving output and exit code.
   - Implement `LinuxCompiler` with `source <SDP>/qnxsdp-env.sh` and `/bin/bash -c`, for Linux desktops and CI.
   - Centralize platform selection rather than embedding it in CLI commands.

4. **Wire `init` and `build` first**
   - Dispatch `init_project()` from `qnx_box/cli.py` with clear success/error text and exit code `0`/`1`.
   - Implement `build_project(project_dir, arch=None)` in core: load config, resolve SDP/architecture, run the configured build, verify the ELF artifact, and invoke bundling.
   - Keep the current-directory project assumption; add flags only if the contract requires them.
   - Verify against `examples/01-hello-qnx` on Windows and at least one raw C project.

5. **Implement ELF shared-library bundling**
   - Complete `qnx_box/core/bundler.py` using the architecture-specific `nto*-readelf -d` executable.
   - Parse `NEEDED` entries, search `$QNX_TARGET/<arch>/lib` and `$QNX_TARGET/<arch>/usr/lib`, and stage required libraries under `.qnx-box/bundle/lib/`.
   - Return bundled library names in build results and report unresolved dependencies explicitly.

6. **Implement QEMU lifecycle**
   - Complete `qnx_box/core/qemu_manager.py` for `target.image_path`, cached `~/.qnx-box/images/<arch>/`, and `mkqnximage --type=qemu --arch=<arch>` generation.
   - Allocate a free TCP forwarding port and launch the appropriate x86_64 or AArch64 QEMU command headlessly.
   - Use `~/.qnx-box/state.json` for PID, SSH port, architecture, and image state; reuse only a live, reachable SSH endpoint.
   - Poll SSH readiness with bounded retries, preserve startup logs, and implement stop/CI teardown.

7. **Implement SFTP deployment and target execution**
   - Complete `qnx_box/core/deployer.py` using Paramiko and Windows-compatible SSH behavior.
   - Connect with `127.0.0.1:<ssh_port>`, `qnxuser` / `qnxuser`, stage in `~/qnx-box/`, not `/tmp`, and set executable modes.
   - Upload the artifact and bundle libraries over SFTP.
   - Execute the artifact directly over SSH and capture its exit status.
   - Stream output, enforce `run.timeout_sec`, capture the target exit status, and retrieve telemetry JSON when generated.

8. **Add `run_project()` and `test_project()` orchestration**
   - Implement `run_project(project_dir, ci=False)`: build as needed, ensure VM availability, deploy, execute `run.cmd`, return output and telemetry, and preserve warm state unless CI mode ends it.
   - Implement `test_project(project_dir, ci=False)` with `run.test_cmd`; preserve target exit code and perform teardown in `ci=True`.
   - Wire `run`, `run --ci`, `test`, and `test --ci` in the CLI with no business logic in handlers.

9. **Implement CI workflow export**
   - Complete `qnx_box/core/ci_generator.py` to generate `.github/workflows/qnx-ci.yml` and a host setup/build/test pipeline.
   - Use Python 3.11+, pip requirements, SDP/QEMU prerequisites, and the installed `qnx-box build` / `qnx-box test --ci` commands.
   - Implement `generate_ci_yaml(project_dir, write_file=True)` and `export-ci`; verify output is parseable YAML.

10. **Add macOS Docker support**
   - Implement `MacDockerCompiler` using `qnx-sdp-800:latest`, a project mount, Linux SDP environment, and license mount where required.
   - Report Docker/image prerequisites with actionable errors.
   - Test Intel macOS with `x86_64`; test Apple Silicon with `aarch64le` if environment and license permit.

11. **Add focused automated coverage**
   - Test config discovery/validation, architecture mapping, CMake generation, ELF parsing, state reuse/teardown, CI YAML, and CLI dispatch.
   - Mock subprocess, Docker, QEMU, and Paramiko boundaries so tests run without QNX/QEMU.
   - Add a Windows end-to-end integration test and a dependency-independent missing-prerequisite smoke test.

**Relevant files**
- `qnx_box/cli.py` and `qnx_box.py`: CLI dispatch and process exit codes.
- `qnx_box/core/config.py`: schema, initialization, SDP and architecture resolution.
- `qnx_box/core/compilers/base.py`, `windows.py`, `linux.py`, `mac_docker.py`, `compilers/__init__.py`: compiler strategies and platform selection.
- `qnx_box/core/bundler.py`: ELF dependency parsing and bundle staging.
- `qnx_box/core/qemu_manager.py`: image cache, QEMU process, ports, warm state, and teardown.
- `qnx_box/core/deployer.py`: SFTP upload, SSH execution, streaming, and telemetry retrieval.
- `qnx_box/core/ci_generator.py`: GitHub Actions workflow generation.
- `examples/01-hello-qnx/qnx.yaml`: primary integration fixture.
- `target-agent/src/main.c`: future target telemetry integration, outside core/CLI scope.

**Verification**
1. Run parser/help and unit tests for every CLI command dispatch path.
2. From the repository root, install the CLI with `python -m pip install -e .`. Then, on Windows with SDP 8.0, run `qnx-box init` and `qnx-box build` from `examples/01-hello-qnx`; confirm QNX ELF output and staged libraries.
3. Boot/reuse QEMU, run `run`, and run `test --ci`; confirm logs, target exit code, telemetry if available, and clean teardown.
4. Export CI and parse `.github/workflows/qnx-ci.yml`; verify the documented CI runner can invoke it.
5. Run Linux native tests with real or mocked SDP; run macOS Docker tests when licenses and hardware are available.

**Decisions and boundaries**
- Core/CLI scope is complete after roadmap milestones 1-3 are implemented and verified.
- Flask server/UI remains integration-ready but is not required for this core/CLI plan.
- The target helper is outside this core/CLI phase and is not a dependency for completing the core/CLI implementation.
- GitHub-hosted licensing and QEMU availability are external prerequisites; CI generator must document or validate them.
- Keep standard Python 3.11+ `venv`/`requirements.txt`, Flask, PyYAML, Paramiko, and Docker usage.
