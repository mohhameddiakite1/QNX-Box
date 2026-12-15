# QNX-Box: High-Level Overview & Execution Task List

## 1. High-Level Project Overview

**What It Is:**  
**QNX-Box** is a cross-platform CLI runner and local **Flask Web Control Studio** that gives QNX 8.0 development the simplicity of `docker compose` or `cargo run`. Developers define their project once in `qnx.yaml`, and `QNX-Box` handles cross-compilation, `.so` library bundling, QEMU virtual machine management, SSH deployment, microsecond profiling, and GitHub Actions CI/CD across **Windows, Linux, and macOS**. On macOS, the x86_64 and aarch64le workflows have been verified on an Intel Mac; Apple Silicon remains unverified.

### Core Problem Solved
* **Platform Fragmentation:** Windows and Linux have native QNX SDP 8.0 tools (`qcc`, `mkqnximage`), whereas macOS requires a Linux Docker build container. `QNX-Box` abstracts this away behind a single declarative configuration.
* **Manual Build-to-Target Friction:** Automates cross-compilation, `nto*-readelf` shared library (`.so`) resolution, QEMU port forwarding, SFTP artifact transfer, and remote execution.
* **CI/CD Complexity:** Replaces fragile GitHub Actions shell glue with `qnx-box test` and a one-command workflow exporter.

### How the Pieces Fit Together
1. **Declarative Config (`qnx.yaml`):** Auto-generated via `qnx-box init` for CMake, Makefile, or single-file C/C++ projects.
2. **Cross-Platform Core Engine (`qnx_box/core/`):** Automatically selects native `qnxsdp-env` + `qcc` on Windows/Linux or an existing user-prepared QNX Docker container on macOS, resolves `.so` dependencies via `nto*-readelf`, boots/reuses a headless QEMU QNX 8.0 VM, and deploys binaries over SFTP/SSH. On macOS, QEMU runs on the host; QNX-Box does not install or license the SDP.
3. **Native QNX Target Helper (`qnx-agent`):** A lightweight C program running inside QNX 8.0 that wraps user apps (`--exec`) to record exact hardware execution time (`ClockCycles()`) and reads `/proc` kernel process stats (`DCMD_PROC_INFO`).
4. **Flask Web Control Studio (`studio-ui/`):** A local web dashboard wrapping the core engine with one-click **Build**, **Run**, **Test**, live terminal log streaming (SSE), QNX telemetry cards, and a **GitHub Actions YAML Exporter**.

---

## 2. Execution Task List

### Track A: Shared Foundation
- [x] **Environment Setup:** Install QNX SDP 8.0 via QNX Software Center and QEMU (`qemu-system-x86_64`, `qemu-system-aarch64`) on Windows; verify `qcc -V` and boot a base QNX 8.0 QEMU image.
- [x] **Repository Initialization:** Create public GitHub repo with MIT `LICENSE` at root, multi-platform `.gitignore`, `requirements.txt`, and the agreed folder layout (`qnx_box/`, `studio-ui/`, `target-agent/`, `examples/`).

---

### Track B: MD — Core Python Engine, Cross-Platform Drivers & Flask Server

#### 1. Configuration & Toolchain Discovery (`qnx_box/core/config.py`)
- [x] Implement `qnx.yaml` schema loader and `qnx-box init` auto-detector (`CMakeLists.txt`, `Makefile`, or `.c`/`.cpp` files).
- [x] Implement built-in `.qnx-box/qnx800.toolchain.cmake` generator for CMake projects.
- [x] Implement 3-tier QNX SDP 8.0 path discovery (`qnx.yaml` -> `QNX_SDP_PATH` -> `C:\qnx800` / `~/qnx800`) and target architecture resolver (`x86_64` vs. `aarch64le`).

#### 2. Cross-Platform Compiler Drivers (`qnx_box/core/compilers/`)
- [x] Build `WindowsCompiler` (`cmd.exe` + `qnxsdp-env.bat` + `qcc`).
- [x] Build `LinuxCompiler` (`bash` + `source qnxsdp-env.sh` + `qcc`) for Linux desktops and provisioned self-hosted GitHub Actions runners.
- [x] Reuse an existing user-prepared QNX Docker container for macOS builds; verify x86_64 and aarch64le build, run, and test on an Intel Mac. Apple Silicon verification remains outstanding.

#### 3. ELF Shared Library Bundler (`qnx_box/core/bundler.py`)
- [x] Run `ntox86_64-readelf -d` (or `ntoaarch64-readelf -d`) on compiled binaries to extract `NEEDED` `.so` libraries.
- [x] Locate matching `.so` files in `$QNX_TARGET/{arch}/lib` and `usr/lib` and stage them into `.qnx-box/bundle/lib/`.

#### 4. QEMU VM Manager & SSH/SFTP Deployer (`qemu_manager.py` & `deployer.py`)
- [x] Implement hybrid image loader (use `target.image_path` if set, otherwise build & cache via `mkqnximage --type=qemu`).
- [x] Implement ephemeral TCP port allocation, warm VM tracking, `qnx-box status`/`stop`/`shell`, and idle auto-stop; `qnx-box test` always tears down its VM.
- [x] Implement `paramiko` SFTP upload (`binary`, `lib/*.so`, `qnx-agent` -> `~/qnx-box/`), remote execution via `qnx-agent --exec`, live `stdout`/`stderr` streaming, and `telemetry.json` retrieval.

#### 5. CLI Entrypoint, CI Generator & Flask API (`qnx_box.py`, `ci_generator.py`, `server.py`)
- [x] Implement CLI commands: `init`, `build`, `run`, `test`, `status`, `stop`, `shell`, `export-ci`, and `studio`.
- [x] Implement `.github/workflows/qnx-ci.yml` template generator.
- [x] Build Flask server (`server.py`) exposing `/api/status`, `/api/project`, `/api/build`, `/api/run`, `/api/stats`, `/api/export-ci`, and `/api/logs/stream` (SSE).

---

### Track C: YK — Web Control Studio UI, `qnx-agent` & Sample Apps

#### 1. Native QNX Target Companion (`target-agent/src/main.c`)
- [x] Implement `--exec <binary> [args...]`: measure execution duration with `ClockCycles()` + `SYSPAGE_ENTRY(qtime)->cycles_per_sec`, capture exit code via `waitpid()`, and write `/tmp/qnx-box/telemetry.json`.
- [x] Implement `--stats`: iterate `/proc/<pid>/as` using QNX `devctl(..., DCMD_PROC_INFO, ...)` to output active process IDs, names, thread counts, and scheduling priorities as JSON.
- [x] Cross-compile `qnx-agent` for both `x86_64` and `aarch64le` with `qcc`.

#### 2. Web Control Studio Frontend (`studio-ui/`)
- [x] Build main dashboard layout (`index.html`, `styles.css`, `app.js`) displaying host OS, target arch, SDP status, and QEMU VM status (`/api/status`).
- [x] Wire up one-click **Build**, **Run**, and **Test** action buttons (`/api/build`, `/api/run`) and connect a live terminal output pane to `/api/logs/stream` (SSE).
- [x] Build **QNX Telemetry Cards & Process Table** rendering `exec_time_us`, exit codes, and `/proc` process stats from `qnx-agent`.
- [x] Build **GitHub Actions CI Exporter** modal/drawer (`/api/export-ci`) with copy-to-clipboard and one-click file save.

#### 3. QNX 8.0 Sample Workloads (`examples/`)
- [x] `examples/01-hello-qnx/`: Basic CMake/C project printing QNX system info (`uname`).
- [x] `examples/02-single-file-interactive/`: Single-file interactive calculator with no build system.
- [x] `examples/03-makefile-ipc/`: Native QNX microkernel message-passing client/server (`ChannelCreate`, `MsgSend`, `MsgReceive`, `MsgReply`) built with a Makefile.
- [x] `examples/04-realtime-timer/`: High-resolution periodic timer benchmark demonstrating `ClockCycles()` microsecond precision.

---

### Track D: Final Integration, Bonus Prize & Submission
- [ ] **End-to-End Cross-Platform Verification:** Test identical `qnx.yaml` sample projects on Windows, 2020 Intel Mac, and live GitHub Actions CI (`.github/workflows/qnx-ci.yml`).
- [x] **Bonus Prize (`CODELAB.md`):** Write a beginner-friendly 10-minute walkthrough tutorial for the **$3,500 Best Codelab / Tutorial** prize.
- [ ] **Submission Package:** Finalize `README.md` (with explicit **"Evidence of QNX 8.0 Use"** section) and record a public **< 3-minute YouTube demo video** showing Windows, macOS, and GitHub Actions execution.
