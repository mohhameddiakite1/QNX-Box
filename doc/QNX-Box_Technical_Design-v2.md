# QNX-Box: Technical Design & Architecture Specification

**Version:** 1.1  
**Target Platform:** QNX Neutrino RTOS 8.0 (`x86_64` & `aarch64le`) via QEMU  
**Hackathon Category:** Developer Tooling & Host Tools *(Bonus Eligibility: Best Codelab / Tutorial & Best use of QNX-specific Technologies)*

---

## 1. System Overview & Architectural Goals

**QNX-Box** is a cross-platform CLI orchestrator and local **Flask Web Control Studio** that standardizes building, packaging, deploying, profiling, and CI-testing QNX 8.0 software across **Windows, Linux, and macOS (Intel & Apple Silicon)**.

### Core Design Principles
1. **CLI-First, UI-Backed:** All core orchestration lives inside a headless Python package (`qnx_box/core/`) invoked via the installed `qnx-box` command. The Flask web server (`qnx-box studio`) wraps the same Python APIs without duplicating business logic.
2. **Host OS Transparency:** Developers define their project once in `qnx.yaml`. `QNX-Box` automatically selects native QNX SDP 8.0 execution on Windows/Linux or a persistent Ubuntu+SDP Docker build container on macOS.
3. **Zero-Config Shared Library & Image Management:** Automatically inspects compiled ELF binaries to bundle required `.so` libraries and caches QEMU images/active VM state in `~/.qnx-box/` for fast iterative runs.
4. **Native QNX Observability:** Deploys a lightweight C helper (`qnx-agent`) inside QNX 8.0 to measure exact hardware execution time (`ClockCycles()`).

---

## 2. End-to-End Architecture & Data Flow

```text
+-----------------------------------------------------------------------------------+
| HOST MACHINE (Windows / Linux / macOS Intel & Apple Silicon)                      |
|                                                                                   |
|  [ CLI: `qnx-box run` ]             [ Flask Web Studio: `qnx-box studio` ]          |
|               |                                      |                            |
|               +------------------+-------------------+                            |
|                                  v                                                |
|                  +-------------------------------+                                |
|                  |   qnx_box/core/ Orchestrator  |                                |
|                  +-------------------------------+                                |
|                     |            |            |                                   |
|        +------------+            |            +-------------+                     |
|        v                         v                          v                     |
| [Compiler Driver]        [ELF .so Bundler]          [QEMU VM Manager]             |
| - Windows: .bat+qcc      - nto*-readelf -d          - Hybrid Image Loader         |
| - Linux/CI: .sh+qcc      - Collects QNX .so         - Ephemeral Port Allocator    |
| - macOS: Docker planned    from $QNX_TARGET         - ~/.qnx-box/state.json       |
|        |                         |                          |                     |
|        +------------+------------+                          |                     |
|                     v                                       v                     |
|           [ Build Bundle (.tar / dir) ] ---------> [ SSH/SFTP Deployer ]          |
+-------------------------------------------------------------|---------------------+
                                                              | (Paramiko over TCP)
                                                              v
+-----------------------------------------------------------------------------------+
| QNX 8.0 NEUTRINO RTOS TARGET (Headless QEMU VM: x86_64 or aarch64le)              |
|                                                                                   |
|  /tmp/qnx-box/                                                                    |
|   ├── qnx-agent          <-- Native QNX C Wrapper (ClockCycles() + /proc devctl)  |
|   ├── <user_binary>      <-- Cross-compiled QNX ELF Executable                    |
|   └── lib/*.so           <-- Auto-bundled QNX Shared Libraries                    |
|                                                                                   |
|  Outputs: stdout/stderr -> Streamed to Host | /tmp/telemetry.json -> Pulled Host  |
+-----------------------------------------------------------------------------------+
```

---

## 3. Technology Stack

| Layer | Technology / Library | Purpose |
| :--- | :--- | :--- |
| **CLI Entrypoint** | Python 3.11+, `argparse`, `PyYAML` (`requirements.txt`) | Cross-platform commands (`init`, `build`, `run`, `test`, `status`, `stop`, `shell`, `export-ci`, `studio`) |
| **Web Server & Streaming** | `Flask`, Server-Sent Events (`text/event-stream`) | Serves `studio-ui/`, exposes REST endpoints, and streams live build/QNX logs |
| **Host Build Drivers** | `subprocess`, CMake, Ninja, Docker SDK | Invokes native Windows/Linux `qnxsdp-env` or, when implemented, a macOS Docker SDP build container |
| **ELF & Dependency Tools** | QNX SDP 8.0 `nto*-readelf`, `qcc`, `mkqnximage` | Cross-compilation, `.so` dependency resolution, and QEMU system image generation |
| **VM & Target Transport** | `qemu-system-x86_64` / `aarch64`, `paramiko` | Headless VM lifecycle, dynamic port forwarding, SFTP upload, SSH execution |
| **Web Control Studio UI** | Vanilla HTML5/CSS3/JS *(or React/TS)* | Dashboard controls, live terminal console, telemetry cards, GitHub Actions exporter |
| **QNX Target Companion** | C11 compiled with QNX `qcc` (`<sys/neutrino.h>`, `<sys/procfs.h>`) | Runs inside QNX 8.0 to measure `ClockCycles()` runtime and inspect `/proc` |

---

## 4. Declarative Project Configuration (`qnx.yaml`)

Every QNX project managed by `QNX-Box` uses a root `qnx.yaml` file generated by `qnx-box init`:

```yaml
project:
  name: my-qnx-app

target:
  arch: auto              # "auto" (matches host), "x86_64", or "aarch64le"
  cpus: 2                 # Maps to -smp <cpus>
  memory: 1G              # Maps to -m <memory>
  idle_timeout_min: 20    # Stop an idle background VM after 20 minutes; 0 disables watchdog
  extra_qemu_args: []     # Optional escape hatch for extra QEMU flags (e.g., ["-device", "usb-mouse"])
  image_path: ""          # Optional: path to existing QNX 8.0 QEMU VM image/dir.
                          # If empty, QNX-Box auto-generates & caches via mkqnximage.

sdp:
  path: ""                # Optional override; auto-discovers \$QNX_SDP_PATH, ~/qnx806, C:\qnx800, or ~/qnx800

build:
  system: cmake           # Auto-detected: "cmake", "makefile", or "single-file"
  cmd: cmake -B .qnx-box/build -DCMAKE_TOOLCHAIN_FILE=.qnx-box/qnx800.toolchain.cmake && cmake --build .qnx-box/build
  artifact: .qnx-box/build/my-qnx-app

run:
  cmd: ./my-qnx-app
  test_cmd: ./my-qnx-app --test
  timeout_sec: 30
  test_timeout_sec: null  # Optional hard test limit; null means no limit
  max_latency_us: 0       # Optional real-time threshold in microseconds (0 = disabled)
```

### Auto-Detection Rules (`qnx-box init`)
1. **`CMakeLists.txt` present:** Generates `.qnx-box/qnx800.toolchain.cmake` (configuring `CMAKE_SYSTEM_NAME QNX`, `qcc`, and target sysroot) and populates `cmake` build commands.
2. **`Makefile` present:** Sets `build.cmd: make`.
3. **Raw `.c`/`.cpp` files only:** Sets `build.cmd: qcc -Vgcc_nto${QNX_ARCH} src/*.c -o .qnx-box/build/app`.

---

## 5. Module-by-Module Engineering Specification

### 5.1 Repository Layout
```text
qnx-box/
├── LICENSE                         # MIT License (detectable at repo root)
├── README.md                       # Setup guide + "Evidence of QNX 8.0 Use"
├── CODELAB.md                      # Step-by-step tutorial (Best Codelab prize)
├── requirements.txt                # App and host-build dependencies (Flask, PyYAML, paramiko, CMake, Ninja, Docker)
├── qnx_box.py                      # Optional source-tree wrapper for the CLI
├── qnx_box/                        # [PERSON 1] Python Core Engine & Flask Server
│   ├── __init__.py
│   ├── cli.py                      # CLI commands: init, build, run, test, export-ci, studio
│   ├── server.py                   # Flask REST API + SSE log streaming server
│   └── core/
│       ├── config.py               # qnx.yaml parser, 3-tier SDP discovery, CMake generator
│       ├── compilers/
│       │   ├── base.py             # Abstract CompilerDriver interface
│       │   ├── windows.py          # Native cmd.exe + qnxsdp-env.bat driver
│       │   ├── linux.py            # Native bash + qnxsdp-env.sh (Linux & GitHub Actions)
│       │   └── mac_docker.py       # Docker container build wrapper for macOS
│       ├── bundler.py              # Parses `nto*-readelf -d` to resolve & stage .so libs
│       ├── qemu_manager.py         # Hybrid image loader, ephemeral port finder, warm VM state
│       ├── deployer.py             # Paramiko SFTP upload, qnx-agent execution, log collector
│       └── ci_generator.py         # Generates .github/workflows/qnx-ci.yml
├── studio-ui/                      # [PERSON 2] Web Control Studio Frontend
│   ├── index.html
│   ├── styles.css
│   └── app.js                      # Connects to Flask REST & SSE endpoints
├── target-agent/                   # [PERSON 2] Native QNX 8.0 C Telemetry Helper
│   ├── Makefile
│   └── src/
│       └── main.c                  # ClockCycles() execution wrapper + /proc DCMD_PROC_INFO
├── examples/                       # [PERSON 2] Ready-to-Run QNX 8.0 Sample Projects
│   ├── 01-hello-qnx/
│   ├── 02-ipc-demo/                # Native QNX ChannelCreate / MsgSend / MsgReceive
│   └── 03-realtime-timer/          # High-resolution QNX timer + ClockCycles() jitter test
└── .github/workflows/qnx-ci.yml    # Live CI/CD pipeline testing QNX-Box on GitHub Actions
```

---

### 5.2 Core Engine Modules (`qnx_box/core/` — MD)

1. **`config.py` (SDP Discovery & Architecture Resolution):**
   * **SDP Lookup:** Checks `qnx.yaml` (`sdp.path`) -> `QNX_SDP_PATH`, `QNX_BASE`, or `QNX_TARGET` (including SDP ancestors of `QNX_TARGET`) -> standard installation paths.
   * **Architecture Mapping:**
     * `x86_64` -> compiler `-Vgcc_ntox86_64`, readelf `ntox86_64-readelf`, QEMU `qemu-system-x86_64`
     * `aarch64le` -> compiler `-Vgcc_ntoaarch64le`, readelf `ntoaarch64-readelf`, QEMU `qemu-system-aarch64`

2. **`compilers/` (Cross-Platform Build Drivers):**
   * **`WindowsCompiler`:** Executes `cmd.exe /c ""{sdp_path}\qnxsdp-env.bat" && {build_cmd}"` inside the project root.
   * **`LinuxCompiler`:** Executes `bash -c "source '{sdp_path}/qnxsdp-env.sh' && {build_cmd}"`. Used natively on Linux desktops and on provisioned self-hosted Linux runners.
   * **`MacDockerCompiler`:** Mounts the project directory into a persistent local Docker image (`qnx-sdp-800:latest` containing Linux SDP 8.0 + `.qnx` license) via `docker run --rm -v "{project_dir}:/workspace" -w /workspace qnx-sdp-800:latest bash -c "source /opt/qnx800/qnxsdp-env.sh && {build_cmd}"`.

3. **`bundler.py` (ELF Shared Library Resolver):**
   * Runs `{arch}-readelf -d {artifact_path}` and parses all `NEEDED` library entries (e.g., `libsocket.so.4`, `libc++.so.1`).
   * Locates matching `.so` binaries inside `$QNX_TARGET/{arch}/lib` and `$QNX_TARGET/{arch}/usr/lib` and stages non-base shared libraries into `.qnx-box/bundle/lib/`.

4. **`qemu_manager.py` (Hybrid Image & Warm VM Lifecycle):**
   * **Image Resolution:** Uses `target.image_path` if specified in `qnx.yaml`; otherwise checks `~/.qnx-box/images/{arch}/` and invokes `mkqnximage --type=qemu --arch={arch}` if not cached.
   * **Architecture-Specific QEMU:** x86_64 uses IDE disk and PCI VirtIO devices. AArch64 uses the `virt-5.2` machine with Cortex-A57, VirtIO block/network/RNG devices, and requires the QNX AArch64 `startup-qemu-virt` and `devb-virtio` components. Both architectures have passed Windows CLI run/test verification.
   * **Warm VM State (`~/.qnx-box/state.json`):** Tracks the QEMU PID, executable identity, forwarded SSH and monitor ports, architecture, start/activity timestamps, idle timeout, and watchdog token. `run` reuses a live tracked VM; otherwise it starts QEMU and polls SSH until ready. The `status` and `stop` commands inspect and control this tracked VM.
   * **Cached Image Recovery:** Cached images are reused when their expected files exist; disk integrity is not automatically checked. If a cached disk is corrupted, users currently need to preserve/rename it and let QNX-Box build a replacement.
   * **Idle Watchdog:** Background VMs default to a 20-minute idle timeout (`target.idle_timeout_min`); set it to `0` to disable. The watchdog warns before stopping an idle VM.
   * **Run/Test Lifecycle:** `qnx-box run` leaves the VM running. Interactive runs forward terminal input and have no wall-clock timeout; non-interactive runs use `run.timeout_sec`. `qnx-box test` stops the VM after execution and has no timeout by default; `run.test_timeout_sec` optionally sets a hard maximum.

5. **`deployer.py` (SFTP Sync & `qnx-agent` Execution):**
   * Connects via `paramiko` to `127.0.0.1:{ssh_port}` (`qnxuser` / `qnxuser`).
   * Uploads the compiled binary, `lib/*.so`, and optional architecture-matched `qnx-agent` into `~/qnx-box/` under the target user's home directory.
   * On Windows, when the matching agent binary is missing, builds it from the cloned checkout's `target-agent/src/main.c` with the architecture-specific QNX `qcc` target and caches it under the project's `.qnx-box/target-agent/`. Automatic source builds are not implemented on Linux/macOS. If preparation fails or is unsupported, the application runs directly and the CLI/Studio reports why telemetry is unavailable.
   * Executes:
     ```sh
     LD_LIBRARY_PATH=~/qnx-box/lib ~/qnx-box/qnx-agent --exec ~/qnx-box/{binary} {args}
     ```
     When no matching agent binary is available, the target executable runs directly.
   * Streams `stdout`/`stderr` to the CLI/SSE queue, pulls `~/qnx-box/telemetry.json` via SFTP, and returns the wrapped application's exit code. The agent also writes `/tmp/qnx-box/telemetry.json` as a secondary copy.
   * The Studio `/api/stats` endpoint runs the deployed agent's `--stats` mode and returns its process snapshot. On the currently verified QEMU image, process-node access is denied to the SSH user and the response reports `"proc_access":"denied"`.

---

### 5.3 Target Companion (`target-agent/src/main.c` — YK)

Compiled with QNX `qcc` for both `x86_64` and `aarch64le`, `qnx-agent` supports two lightweight CLI modes:

1. **`--exec <binary> [args...]` (Execution & Microsecond Profiler):**
   * Records `uint64_t t_start = ClockCycles();`.
   * Forks and `execvp()`s the user's binary, waiting via `waitpid()` to capture its exact exit status.
   * Records `uint64_t t_end = ClockCycles();` and computes elapsed microseconds using `SYSPAGE_ENTRY(qtime)->cycles_per_sec`.
   * Queries `/proc` via `DCMD_PROC_INFO` to snapshot active process/thread counts and writes `/tmp/qnx-box/telemetry.json`:
     ```json
     {
       "exec_time_us": 384,
       "exit_code": 0,
       "cycles_per_sec": 2992000000,
       "process_count": 18,
       "processes": [
         {"pid": 4105, "name": "my-qnx-app", "threads": 1, "priority": 10}
       ]
     }
     ```
2. **`--stats` (On-Demand System Snapshot):**
   * Scans `/proc/<pid>/as` with `devctl(fd, DCMD_PROC_INFO, ...)` and prints live JSON process, thread, and scheduling priority data to `stdout` for the Web Control Studio system monitor panel.

---

## 6. CLI & Flask REST/SSE API Contract

### 6.1 CLI Commands (`qnx-box <command>`)
Install the CLI from the repository root with `python -m pip install -e .`; then run these commands from a QNX project directory:
* `qnx-box init` — Detects project type (`CMake`, `Makefile`, C/C++) and generates `qnx.yaml` (+ `.qnx-box/qnx800.toolchain.cmake`).
* `qnx-box build` — Compiles the project for the target architecture and bundles `.so` dependencies.
* `qnx-box run` — Builds (if needed), boots/reuses QEMU, deploys the artifact, executes `run.cmd`, and leaves the VM running. Interactive terminal runs forward stdin and do not time out; non-interactive runs use `run.timeout_sec` (30 seconds by default). Prints the VM PID, forwarded SSH port, and stop instruction.
* `qnx-box test` — Runs `test_cmd`, returns its exit code, and always stops the VM after it exits. No timeout is applied by default; set `run.test_timeout_sec` to a positive number for an optional hard limit.
* `qnx-box status` — Reports whether the tracked VM is running, including PID, SSH port/readiness, architecture, uptime, and idle time. Does not require a project directory.
* `qnx-box stop` — Gracefully stops the tracked VM and removes its state. Does not require a project directory.
* `qnx-box shell` — Starts or reuses the project's VM and opens an interactive SSH shell for live QNX diagnostics. Ctrl+C exits the local shell cleanly; the VM remains available until stopped or idle auto-stop occurs.
* `qnx-box export-ci` — Writes a self-hosted GitHub Actions workflow that runs the QNX QEMU test on pushes or manual dispatch. The generated workflow uses a runner labeled with the triggering GitHub username and has a five-minute timeout.

The repository's own workflow separates hosted Python unit tests from the QNX
end-to-end test. Python tests run on `ubuntu-latest`; the QNX job runs only on
pushes or manual dispatch using an actor-labeled self-hosted runner with QNX
SDP 8.0, a valid license, and QEMU installed. It intentionally does not run on
pull requests. Teams may change the generated `runs-on` labels to
`[self-hosted]` to share a runner, but runner labels are routing rather than
authorization. Restrict runner access to the repository and use a dedicated,
least-privilege machine because workflow code executes on the runner.
* `qnx-box studio [--port 5050]` — Starts the Flask server on localhost.

### 6.2 Flask API Endpoints (`qnx_box/server.py` <-> `studio-ui/`)

| Endpoint | Method | Request Body | Response JSON |
| :--- | :--- | :--- | :--- |
| `/` | `GET` | — | Serves `studio-ui/index.html` |
| `/api/status` | `GET` | — | Host/SDP status and live QEMU state, including SSH readiness, PID, uptime, and idle time |
| `/api/project` | `GET` | — | Returns parsed `qnx.yaml` configuration and detected project files |
| `/api/build` | `POST` | `{"arch": "x86_64"}` | `{"success": true, "artifact": "...", "bundled_libs": ["libsocket.so.4"], "build_ms": 620}` |
| `/api/run` | `POST` | `{"mode": "run"}` *(or `"test"`)* | `{"success": true, "exit_code": 0, "telemetry": {"exec_time_us": 384, "processes": [...]}}` |
| `/api/stop` | `POST` | — | Stops the tracked QEMU VM and closes any active Studio shell |
| `/api/shell` | `POST` | — | Opens a browser SSH shell and returns a session ID |
| `/api/shell/<id>/output` | `GET` | — | Reads available shell output and reports whether the session is active |
| `/api/shell/<id>/input` | `POST` | `{"data": "uname\\n"}` | Sends up to 4096 characters to the shell |
| `/api/shell/<id>/close` | `POST` | — | Closes the SSH shell without stopping QEMU |
| `/api/stats` | `GET` | — | Runs `qnx-agent --stats` on active QEMU VM and returns live QNX `/proc` JSON |
| `/api/export-ci` | `POST` | `{"write_file": true}` | `{"yaml": "name: QNX 8.0 CI...", "path": ".github/workflows/qnx-ci.yml"}` |
| `/api/logs/stream` | `GET` | — | Server-Sent Events (`text/event-stream`) pushing real-time build & QNX `stdout` lines |

---

## 7. Platform Implementation and Verification Status

| Host Platform | Build Implementation | QEMU / Target Verification | Agent Auto-Build |
| :--- | :--- | :--- | :--- |
| **Windows 10/11** | Native `qnxsdp-env.bat` + `qcc` | Verified end-to-end on x86_64 and aarch64le QNX/QEMU using CLI `run` and `test`; Studio was user-tested on Windows | Implemented and verified for both targets |
| **Linux** | Native `qnxsdp-env.sh` + `qcc` driver implemented; current confirmation pending | Await confirmation against current code | Not implemented; matching prebuilt agent is needed for timing telemetry |
| **macOS (Intel / Apple Silicon)** | Docker compiler stub; not implemented | Not verified | Not implemented |

---

## 8. Hackathon Compliance & Submission Checklist

* **Public Open-Source Repository:** Hosted on GitHub with an MIT `LICENSE` file at the repository root so GitHub's license badge is automatically detected.
* **Explicit Evidence of QNX 8.0 Use:**
  1. Direct orchestration of QNX SDP 8.0 `qcc`, `mkqnximage`, and `nto*-readelf` in `qnx_box/core/`.
  2. Auto-generated QNX 8.0 CMake toolchain (`qnx800.toolchain.cmake`).
  3. Native QNX 8.0 C target binary (`target-agent/src/main.c`) using `ClockCycles()` and QNX `/proc` `devctl()` APIs.
  4. Working QNX 8.0 sample applications (`examples/01-hello-qnx`, `02-ipc-demo`, `03-realtime-timer`) verified via live GitHub Actions CI.
* **Bonus Prize Readiness:** `CODELAB.md` at the repository root provides a reproducible 10-minute walkthrough for newcomers to build, run, and CI-test their first QNX 8.0 application using `QNX-Box`.
