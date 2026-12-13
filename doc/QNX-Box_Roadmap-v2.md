# QNX-Box: Components Overview & Per-Person Roadmap

## Current Task Status

The checkboxes below track implementation. End-to-end verification that is
still outstanding is called out explicitly in the task description.

| Status | Area | Current state |
|:---:|---|---|
| ✅ Done | Windows support | Build, run, and test verified on x86_64 and aarch64le QNX/QEMU targets; timing telemetry works. |
| 🟡 In progress | Linux support | Native compiler driver is implemented; end-to-end confirmation against the latest changes is pending. |
| 🟡 In progress | macOS support | Docker-based builds and native QEMU execution verified end-to-end for x86_64 on an Intel Mac; Apple Silicon and ARM VM verification remain outstanding. |
| ✅ Done | CLI and core workflow | Project configuration, build, QEMU lifecycle, deployment, run/test, and shared core API are implemented. |
| ✅ Done | Web Control Studio | Flask API, dashboard actions, live output, status controls, timing telemetry, and CI workflow UI are implemented. |
| ✅ Done | Sample projects | Hello QNX, single-file, IPC, and real-time timer samples are present. |
| ✅ Done | GitHub Actions CI | Workflow generation is implemented and the QNX CI workflow has been tested. |
| ⏳ Planned | Beginner documentation | Write the `CODELAB.md` tutorial. |
| ⏳ Planned | Final demo | Record the cross-platform project demo video. |

## 1. Project Components at a Glance

| Component | Path | Owner | What It Does | Why It's Needed |
| :--- | :--- | :--- | :--- | :--- |
| **CLI Entrypoint** | `setup.py`, `qnx_box/cli.py` | MD | Installs the `qnx-box` command and provides `init`, `build`, `run`, `test`, `status`, `stop`, `shell`, `export-ci`, and `studio`. | Lets developers and GitHub Actions run and manage QNX workflows with one command. |
| **Config & Toolchain Discovery** | `qnx_box/core/config.py` | MD | Parses `qnx.yaml`, discovers native QNX SDP 8.0, and generates `qnx800.toolchain.cmake`; on macOS, SDP discovery happens inside the container. | Eliminates manual environment variable setup and CMake cross-compile config. |
| **Cross-Platform Compilers** | `qnx_box/core/compilers/` | MD | Runs `qcc` natively on Windows and Linux, or in a user-prepared Docker container on macOS. | Lets supported host platforms build QNX applications using their installed SDP. |
| **ELF `.so` Bundler** | `qnx_box/core/bundler.py` | MD | Scans compiled QNX binaries (`nto*-readelf`) and copies required `.so` libraries. | Prevents *"error loading shared libraries"* crashes when running apps on QNX. |
| **QEMU VM Manager** | `qnx_box/core/qemu_manager.py` | MD | Boots/reuses headless QNX 8.0 QEMU VMs with automatic free port forwarding. | Automates VM startup and saves time by keeping a warm QNX VM running. |
| **SSH/SFTP Deployer** | `qnx_box/core/deployer.py` | MD | Uploads binaries + `.so` libs + `qnx-agent` to QEMU and runs the app, streaming interactive output or capturing non-interactive output. | Replaces manual `scp` and `ssh` commands during development and CI testing. |
| **CI Workflow Generator** | `qnx_box/core/ci_generator.py` | MD | Generates a ready-to-use `.github/workflows/qnx-ci.yml` pipeline. | Automates QNX 8.0 build and QEMU testing on GitHub Actions. |
| **Flask Web Server** | `qnx_box/server.py` | YK | Exposes REST APIs (`/api/build`, `/api/run`, etc.) and live log streaming (SSE). | Connects the `qnx_box/core/` Python functions to the Web Control Studio UI. |
| **Web Control Studio UI** | `studio-ui/` | YK | Local web dashboard with Build/Run/Test buttons, live console, telemetry cards, and CI exporter. | Gives newcomers an intuitive visual control panel instead of memorizing CLI flags. |
| **QNX Telemetry Helper (`qnx-agent`)** | `target-agent/src/main.c` | YK | Tiny C program inside QNX that measures application execution time with `ClockCycles()`. | Reports execution-time telemetry to the CLI and Web Studio. |
| **QNX Sample Projects** | `examples/` | YK | QNX 8.0 hello-world, single-file, IPC, and real-time timer samples; most include `qnx.yaml`. | Gives users and hackathon judges runnable examples of QNX 8.0 development. |

---

## 2. Why Both Tracks Are Independent (No Blocking)

* **MD owns the entire CLI + `qnx_box/core/` Python library:** MD builds and verifies every feature (`init`, `build`, `run`, `test`, `export-ci`) directly from the command line without touching web frontend or Flask code.
* **YK owns the entire Studio stack (`qnx_box/server.py` + `studio-ui/`), `qnx-agent`, and `examples/`:** YK can build and test the Flask routes and UI immediately using placeholder/mock responses, and then swap in MD's `qnx_box.core` function calls once the CLI commands are working.
* **YK can compile & test `qnx-agent` and `examples/` standalone:** Using standard QNX SDP 8.0 (`qcc`) + the default QNX QEMU image, YK can verify native QNX execution independently.

---

## 3. Per-Person Execution Roadmap

### Phase 1: Shared Setup & Python API Agreement (Both Teammates)
* [x] **Install QNX SDP 8.0 & QEMU on Windows:** Install QNX SDP 8.0 via QNX Software Center and QEMU (`qemu-system-x86_64`, `qemu-system-aarch64`), then verify `qcc -V` works.
* [x] **Boot a Base QNX 8.0 QEMU Image:** Launch a base QNX 8.0 QEMU VM once and verify SSH login (`qnxuser` / `qnxuser`).
* [x] **Agree on `qnx_box/core/` Function Signatures:** Confirm the Python function inputs/return dicts (`build_project()`, `run_project()`, `test_project()`, `QemuManager.status()`, `export_ci()`) used by the CLI and Studio.

---

### MD Roadmap: Core Python Engine, Cross-Platform Drivers & CLI

#### Milestone 1: Config & Native Windows Compilation (`init` + `build`)
* [x] **Implement `qnx_box/core/config.py`:** Parse `qnx.yaml`, auto-detect CMake/Makefile/C projects for `qnx-box init`, generate `.qnx-box/qnx800.toolchain.cmake`, and implement 3-tier QNX SDP 8.0 auto-discovery (`qnx.yaml` -> `QNX_SDP_PATH` -> `C:\qnx800` / `~/qnx800`).
* [x] **Implement `qnx_box/core/compilers/windows.py`:** Run a temporary batch file that loads `qnxsdp-env.bat` and executes the build command, capturing build logs.
* [x] **Wire up `qnx-box init` and `qnx-box build`:** Verify compiling a sample C file on Windows produces a valid QNX ELF binary.

#### Milestone 2: `.so` Bundler, QEMU Manager & SSH Deployer (`run` + `test`)
* [x] **Implement `qnx_box/core/bundler.py`:** Run `nto*-readelf -d` on compiled binaries to parse `NEEDED` `.so` libraries and stage them into `.qnx-box/bundle/lib/`.
* [x] **Implement `qnx_box/core/qemu_manager.py`:** Support `target.image_path` or auto-generate/cache via `mkqnximage --type=qemu`, allocate free local TCP ports, and track warm VM state in `~/.qnx-box/state.json`; `qnx-box test` always tears down its VM.
* [x] **Implement `qnx_box/core/deployer.py`:** Upload binary + `lib/*.so` + `qnx-agent` via `paramiko` SFTP, execute over SSH (wrapping with `qnx-agent --exec` when present), stream interactive output or capture non-interactive `stdout`/`stderr`, and pull `telemetry.json`.
* [x] **Wire up `qnx-box run` and `qnx-box test`:** Verify full build-to-QEMU CLI execution on Windows.

#### Milestone 3: CI Workflow Generator & Cross-Platform Drivers
* [x] **Implement `qnx_box/core/ci_generator.py` & `qnx-box export-ci`:** Generate `.github/workflows/qnx-ci.yml`.
* [x] **Implement `qnx_box/core/compilers/linux.py`:** Native `bash` + `source qnxsdp-env.sh` driver. End-to-end confirmation against the latest changes is pending.
* [x] **Implement `qnx_box/core/compilers/mac_docker.py`:** Reuse an existing user-prepared QNX Docker container and verify x86_64 build, run, and test on an Intel Mac. Apple Silicon and ARM VM verification remain outstanding.

---

### YK Roadmap: Flask Server, Web Control Studio UI, `qnx-agent` & Sample Apps

#### Milestone 1: Native QNX Telemetry Helper (`target-agent/src/main.c`)
* [x] **Implement `--exec <binary> [args...]`:** Measure exact execution duration with `ClockCycles()` + `SYSPAGE_ENTRY(qtime)->cycles_per_sec`, capture exit code via `waitpid()`, and write `/tmp/qnx-box/telemetry.json`.
* [x] **Build and verify matching agents on Windows:** Build for `x86_64` and `aarch64le`; run each agent with its matching QNX/QEMU target and verify timing telemetry.

#### Milestone 2: QNX 8.0 Sample Workloads (`examples/`)
* [x] **`examples/01-hello-qnx/`:** Basic C/CMake project printing QNX 8.0 `uname` info + `qnx.yaml`.
* [x] **IPC sample:** Native QNX microkernel message-passing example (`examples/03-makefile-ipc`).
* [x] **Real-time timer sample:** High-resolution periodic timer benchmark (`examples/04-realtime-timer`).
* [x] **Single-file sample:** Interactive single-file QNX application (`examples/02-single-file-interactive`).

#### Milestone 3: Flask Web Server (`qnx_box/server.py`) & Control Studio UI (`studio-ui/`)
* [x] **Build Flask Backend (`qnx_box/server.py`):** Implement the project, status, build, run, telemetry, CI export, and live-log streaming APIs, wiring them to `qnx_box/core/`.
* [x] **Build Dashboard & Status Bar (`index.html`, `styles.css`, `app.js`):** Display host OS, target architecture, SDP status, and QEMU VM status.
* [x] **Build Action Controls & Live Console:** Wire **Build**, **Run**, and **Test** buttons to the backend; stream progress logs and show captured non-interactive output after execution.
* [x] **Build Telemetry & CI Exporter Panels:** Display execution-time telemetry and exit codes, with a GitHub Actions workflow preview/copy/save UI.

---

### Phase 4: Integration, Codelab & Submission (Both Teammates)
* [x] **Verify GitHub Actions CI:** Run the generated workflow and confirm QNX 8.0 tests pass on GitHub Actions.
* [ ] **Write `CODELAB.md`:** Create a step-by-step 10-minute beginner tutorial for the **$3,500 Best Codelab / Tutorial** bonus prize.
* [ ] **Final Polish & < 3-Minute Demo Video:** Finalize `README.md` and record a public YouTube demo showing Windows, macOS, and GitHub Actions execution.
