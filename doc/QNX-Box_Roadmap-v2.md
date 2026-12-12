# QNX-Box: Components Overview & Per-Person Roadmap

## 1. Project Components at a Glance

| Component | Path | Owner | What It Does | Why It's Needed |
| :--- | :--- | :--- | :--- | :--- |
| **CLI Entrypoint** | `setup.py`, `qnx_box/cli.py` | MD | Installs the `qnx-box` command and provides `init`, `build`, `run`, `test`, `status`, `stop`, `shell`, `export-ci`, and `studio`. | Lets developers and GitHub Actions run and manage QNX workflows with one command. |
| **Config & Toolchain Discovery** | `qnx_box/core/config.py` | MD | Parses `qnx.yaml`, finds QNX SDP 8.0 on the machine, and generates `qnx800.toolchain.cmake`. | Eliminates manual environment variable setup and CMake cross-compile config. |
| **Cross-Platform Compilers** | `qnx_box/core/compilers/` | MD | Runs `qcc` natively on Windows/Linux or via a Docker container on macOS. | Lets Windows, Linux, and Mac teammates build the exact same project seamlessly. |
| **ELF `.so` Bundler** | `qnx_box/core/bundler.py` | MD | Scans compiled QNX binaries (`nto*-readelf`) and copies required `.so` libraries. | Prevents *"error loading shared libraries"* crashes when running apps on QNX. |
| **QEMU VM Manager** | `qnx_box/core/qemu_manager.py` | MD | Boots/reuses headless QNX 8.0 QEMU VMs with automatic free port forwarding. | Automates VM startup and saves time by keeping a warm QNX VM running. |
| **SSH/SFTP Deployer** | `qnx_box/core/deployer.py` | MD | Uploads binaries + `.so` libs + `qnx-agent` to QEMU, runs the app, and streams logs. | Replaces manual `scp` and `ssh` commands during development and CI testing. |
| **CI Workflow Generator** | `qnx_box/core/ci_generator.py` | MD | Generates a ready-to-use `.github/workflows/qnx-ci.yml` pipeline. | Automates QNX 8.0 build and QEMU testing on GitHub Actions. |
| **Flask Web Server** | `qnx_box/server.py` | YK | Exposes REST APIs (`/api/build`, `/api/run`, etc.) and live log streaming (SSE). | Connects the `qnx_box/core/` Python functions to the Web Control Studio UI. |
| **Web Control Studio UI** | `studio-ui/` | YK | Local web dashboard with Build/Run/Test buttons, live console, telemetry cards, and CI exporter. | Gives newcomers an intuitive visual control panel instead of memorizing CLI flags. |
| **QNX Telemetry Helper (`qnx-agent`)** | `target-agent/src/main.c` | YK | Tiny C program inside QNX that times app execution (`ClockCycles()`) and reads `/proc` stats. | Collects microsecond runtime metrics and live QNX process info for the dashboard. |
| **QNX Sample Projects** | `examples/` | YK | 3 starter QNX 8.0 apps (`hello-qnx`, `ipc-demo`, `realtime-timer`) with `qnx.yaml`. | Gives users and hackathon judges instant one-click demos showing QNX 8.0 features. |

---

## 2. Why Both Tracks Are Independent (No Blocking)

* **MD owns the entire CLI + `qnx_box/core/` Python library:** MD builds and verifies every feature (`init`, `build`, `run`, `test`, `export-ci`) directly from the command line without touching web frontend or Flask code.
* **YK owns the entire Studio stack (`qnx_box/server.py` + `studio-ui/`), `qnx-agent`, and `examples/`:** YK can build and test the Flask routes and UI immediately using placeholder/mock responses, and then swap in MD's `qnx_box.core` function calls once the CLI commands are working.
* **YK can compile & test `qnx-agent` and `examples/` standalone:** Using standard QNX SDP 8.0 (`qcc`) + the default QNX QEMU image, YK can verify native QNX execution independently.

---

## 3. Per-Person Execution Roadmap

### Phase 1: Shared Setup & Python API Agreement (Both Teammates)
* [ ] **Install QNX SDP 8.0 & QEMU on Windows:** Install QNX SDP 8.0 via QNX Software Center and QEMU (`qemu-system-x86_64`, `qemu-system-aarch64`), then verify `qcc -V` works.
* [ ] **Boot a Base QNX 8.0 QEMU Image:** Launch a base QNX 8.0 QEMU VM once and verify SSH login (`qnxuser` / `qnxuser`).
* [ ] **Agree on `qnx_box/core/` Function Signatures:** Confirm the Python function inputs/return dicts (`build_project()`, `run_project()`, `get_status()`, `get_stats()`, `generate_ci_yaml()`) that `cli.py` and `server.py` will both call.

---

### MD Roadmap: Core Python Engine, Cross-Platform Drivers & CLI

#### Milestone 1: Config & Native Windows Compilation (`init` + `build`)
* [ ] **Implement `qnx_box/core/config.py`:** Parse `qnx.yaml`, auto-detect CMake/Makefile/C projects for `qnx-box init`, generate `.qnx-box/qnx800.toolchain.cmake`, and implement 3-tier QNX SDP 8.0 auto-discovery (`qnx.yaml` -> `QNX_SDP_PATH` -> `C:\qnx800` / `~/qnx800`).
* [ ] **Implement `qnx_box/core/compilers/windows.py`:** Execute `cmd.exe /c ""{sdp_path}\qnxsdp-env.bat" && {build_cmd}"` and capture build logs.
* [ ] **Wire up `qnx-box init` and `qnx-box build`:** Verify compiling a sample C file on Windows produces a valid QNX ELF binary.

#### Milestone 2: `.so` Bundler, QEMU Manager & SSH Deployer (`run` + `test`)
* [ ] **Implement `qnx_box/core/bundler.py`:** Run `nto*-readelf -d` on compiled binaries to parse `NEEDED` `.so` libraries and stage them into `.qnx-box/bundle/lib/`.
* [ ] **Implement `qnx_box/core/qemu_manager.py`:** Support `target.image_path` or auto-generate/cache via `mkqnximage --type=qemu`, allocate free local TCP ports, and track warm VM state in `~/.qnx-box/state.json`; `qnx-box test` always tears down its VM.
* [ ] **Implement `qnx_box/core/deployer.py`:** Upload binary + `lib/*.so` + `qnx-agent` via `paramiko` SFTP, execute over SSH (wrapping with `qnx-agent --exec` when present), stream live `stdout`/`stderr`, and pull `telemetry.json`.
* [ ] **Wire up `qnx-box run` and `qnx-box test`:** Verify full build-to-QEMU CLI execution on Windows.

#### Milestone 3: CI Workflow Generator & Cross-Platform Drivers
* [ ] **Implement `qnx_box/core/ci_generator.py` & `qnx-box export-ci`:** Generate `.github/workflows/qnx-ci.yml`.
* [ ] **Implement `qnx_box/core/compilers/linux.py`:** Native `bash` + `source qnxsdp-env.sh` driver (for Linux desktops and GitHub Actions).
* [ ] **Implement `qnx_box/core/compilers/mac_docker.py`:** Build `qnx-sdp-800` Docker image with Linux SDP 8.0 + license, test via Docker Desktop on Windows, and verify end-to-end on your **2020 Intel Mac**.

---

### YK Roadmap: Flask Server, Web Control Studio UI, `qnx-agent` & Sample Apps

#### Milestone 1: Native QNX Telemetry Helper (`target-agent/src/main.c`)
* [ ] **Implement `--exec <binary> [args...]`:** Measure exact execution duration with `ClockCycles()` + `SYSPAGE_ENTRY(qtime)->cycles_per_sec`, capture exit code via `waitpid()`, and write `/tmp/qnx-box/telemetry.json`.
* [ ] **Implement `--stats`:** Iterate `/proc/<pid>/as` via `devctl(..., DCMD_PROC_INFO, ...)` and output active PIDs, names, thread counts, and real-time priorities as JSON.
* [ ] **Compile & test standalone in QEMU:** Build `qnx-agent` with `qcc` (`-Vgcc_ntox86_64` and `-Vgcc_ntoaarch64le`) and verify JSON output directly inside QNX.

#### Milestone 2: QNX 8.0 Sample Workloads (`examples/`)
* [ ] **`examples/01-hello-qnx/`:** Basic C/CMake project printing QNX 8.0 `uname` info + `qnx.yaml`.
* [ ] **`examples/02-ipc-demo/`:** Native QNX microkernel message-passing client/server (`ChannelCreate`, `MsgSend`, `MsgReceive`, `MsgReply`).
* [ ] **`examples/03-realtime-timer/`:** High-resolution periodic timer benchmark measuring jitter with `ClockCycles()`.

#### Milestone 3: Flask Web Server (`qnx_box/server.py`) & Control Studio UI (`studio-ui/`)
* [ ] **Build Flask Backend (`qnx_box/server.py`):** Implement `/api/status`, `/api/project`, `/api/build`, `/api/run`, `/api/stats`, `/api/export-ci`, and `/api/logs/stream` (SSE), wiring them directly to `qnx_box/core/` functions.
* [ ] **Build Dashboard & Status Bar (`index.html`, `styles.css`, `app.js`):** Display host OS, target arch, SDP status, and QEMU VM status (`GET /api/status`).
* [ ] **Build Action Controls & Live Console:** Wire **Build**, **Run**, and **Test** buttons to `POST /api/build` and `POST /api/run`, streaming live output from `GET /api/logs/stream` (SSE).
* [ ] **Build Telemetry & CI Exporter Panels:** Display `exec_time_us`, exit codes, and `/proc` process stats, plus a GitHub Actions YAML preview/copy/save modal (`POST /api/export-ci`).

---

### Phase 4: Integration, Codelab & Submission (Both Teammates)
* [ ] **Verify GitHub Actions CI:** Push `.github/workflows/qnx-ci.yml` and confirm automated QNX 8.0 tests pass on GitHub.
* [ ] **Write `CODELAB.md`:** Create a step-by-step 10-minute beginner tutorial for the **$3,500 Best Codelab / Tutorial** bonus prize.
* [ ] **Final Polish & < 3-Minute Demo Video:** Finalize `README.md` and record a public YouTube demo showing Windows, macOS, and GitHub Actions execution.
