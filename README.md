# QNX-Box

**A cross-platform CLI runner and Flask Web Control Studio for building, running, profiling, and CI-testing QNX 8.0 software on Windows, Linux, and macOS.**

QNX-Box removes the manual setup friction of QNX SDP 8.0 development. Define your project once in `qnx.yaml`, and QNX-Box handles cross-compilation (natively on Windows/Linux or via a Docker build bridge on macOS), `.so` shared library bundling, QEMU VM lifecycle management, SSH/SFTP deployment, microsecond profiling, and GitHub Actions CI/CD.

> **Project Status — Active development**  
> The Windows QNX SDP 8.0 build/run path and VM lifecycle commands are implemented and verified. Cross-platform compiler support, `qnx-agent` telemetry, complete Studio integration, and remaining sample workloads are still in development.

## Roadmap Task Status

Status is based on implementation and verification to date. See the [full roadmap](doc/QNX-Box_Roadmap-v2.md) for task details.

**10 complete** &nbsp; ✅  **6 partial** &nbsp; 🟡  **10 pending** &nbsp; ⏳

### Setup & Windows Core

| Status | Task |
|:---:|---|
| ✅ **Done** | Install QNX SDP 8.0 and QEMU on Windows; verify `qcc`. |
| ✅ **Done** | Boot a QNX 8.0 QEMU image and verify SSH access. |
| 🟡 **Partial** | Agree on the shared `qnx_box/core/` API signatures. |
| ✅ **Done** | Implement configuration parsing, project detection, toolchain generation, and SDP discovery. |
| ✅ **Done** | Implement the Windows QNX compiler driver. |
| ✅ **Done** | Wire up `qnx-box init` and `qnx-box build`; verify a Windows QNX build. |
| ✅ **Done** | Implement ELF dependency parsing and shared-library bundling. |
| ✅ **Done** | Implement QEMU lifecycle, status/stop/shell commands, idle auto-stop, and test cleanup. |
| 🟡 **Partial** | Implement SSH/SFTP deployment, execution, output capture, and telemetry retrieval; `qnx-agent` integration remains unfinished. |
| ✅ **Done** | Wire up `qnx-box run` and `qnx-box test`; verify Windows execution and automatic VM cleanup. |
| ✅ **Done** | Implement `qnx_box/core/ci_generator.py` and `qnx-box export-ci`. |

### Cross-Platform Drivers & Target Agent

| Status | Task |
|:---:|---|
| ⏳ **Pending** | Implement the native Linux compiler driver. |
| ⏳ **Pending** | Implement and verify the macOS Docker compiler driver. |
| ⏳ **Pending** | Implement `qnx-agent --exec` profiling and telemetry output. |
| ⏳ **Pending** | Implement `qnx-agent --stats` process statistics. |
| ⏳ **Pending** | Compile and test `qnx-agent` in QEMU. |

### Samples & Web Studio

| Status | Task |
|:---:|---|
| ✅ **Done** | Implement the `01-hello-qnx` sample project. |
| ⏳ **Pending** | Implement the `02-ipc-demo` sample project. |
| ⏳ **Pending** | Implement the `03-realtime-timer` sample project. |
| 🟡 **Partial** | Implement and wire all Flask backend endpoints to core functionality. |
| 🟡 **Partial** | Build the dashboard and status bar with live host, target, SDP, and QEMU status. |
| 🟡 **Partial** | Wire build/run/test controls and stream live output through SSE. |
| 🟡 **Partial** | Complete telemetry panels and the CI workflow preview/copy/save UI. |

### Integration & Release

| Status | Task |
|:---:|---|
| ⏳ **Pending** | Verify the generated workflow by running QNX tests on GitHub Actions. |
| ⏳ **Pending** | Write the beginner `CODELAB.md` tutorial. |
| ⏳ **Pending** | Finalize the project and record the cross-platform demo video. |

---

## Architecture Overview

```mermaid
flowchart LR
    subgraph Host["Host Machine (Windows / Linux / macOS)"]
        YAML["qnx.yaml"] --> Core["qnx_box/core Engine"]
        CLI["CLI (qnx-box)"] --> Core
        UI["Flask Web Studio"] <--> Core

        Core --> Comp["Compiler Drivers<br/>(Native qcc / macOS Docker)"]
        Core --> Bund["ELF .so Bundler<br/>(nto*-readelf)"]
        Core --> QEMU["QEMU VM Manager<br/>(mkqnximage + Warm State)"]
    end

    subgraph Target["QNX 8.0 Neutrino RTOS (Headless QEMU)"]
        Agent["qnx-agent (C)<br/>ClockCycles() & /proc"]
        App["Cross-Compiled QNX App<br/>+ Bundled .so Libs"]
        Agent --> App
    end

    Comp --> Bund
    Bund -- "SFTP Upload" --> Target
    QEMU -- "SSH Execution & Logs" --> Target
    Agent -- "telemetry.json" --> UI
```

---

## Key Features

* **Unified Cross-Platform Builds:** Automatically uses native `qnxsdp-env` + `qcc` on Windows and Linux, and a persistent Linux SDP Docker container on macOS (Intel & Apple Silicon).
* **Automatic `.so` Bundling:** Scans compiled QNX ELF binaries (`nto*-readelf`) and packages required shared libraries automatically.
* **Managed QEMU Lifecycle:** Boots and reuses headless QNX 8.0 QEMU virtual machines (`x86_64` and `aarch64le`) with automatic port allocation and SFTP/SSH deployment.
* **Native QNX Profiling (`qnx-agent`):** Wraps target executables inside QNX 8.0 to measure exact hardware execution time (`ClockCycles()`) and read live `/proc` process stats (`DCMD_PROC_INFO`).
* **Web Control Studio & CI Exporter:** Local Flask dashboard for one-click builds, live log streaming, system telemetry, and generating `.github/workflows/qnx-ci.yml`.

---

## Repository Structure

```text
qnx-box/
├── setup.py                 # Classic editable-install and qnx-box console entrypoint
├── qnx_box.py               # Direct Python entrypoint (init, build, run, test, export-ci, studio)
├── qnx_box/                 # Core orchestration engine, compiler drivers & Flask API
├── studio-ui/               # Web Control Studio frontend (HTML/CSS/JS)
├── target-agent/            # Native QNX 8.0 C telemetry companion (ClockCycles & /proc)
├── examples/                # QNX 8.0 sample projects (hello-qnx, ipc-demo, realtime-timer)
├── docs/                    # High-level overview & technical architecture design
└── .github/workflows/       # Automated QNX 8.0 CI/CD workflow
```

---

## Quickstart (Current Scaffold)

### Prerequisites
* **Python 3.11+** (Python 3.13 recommended)
* **QNX SDP 8.0** & **QEMU** *(required for target compilation and VM execution)*

### 1. Install Dependencies
Create and activate a Conda environment (`qnx-box-env`) or another Python 3.11+ environment, then install QNX-Box in editable mode:

```bash
conda activate qnx-box-env
python -m pip install -r requirements.txt
python -m pip install -e .
qnx-box --help
```

Editable installation makes the `qnx-box` command available globally inside `qnx-box-env`, including from project directories outside the repository.

### 2. Launch the Web Control Studio
Start the local Flask server from your project folder. The Studio controls the project in the current directory: every path (the `qnx.yaml` it loads, the `.qnx-box/build` output, the CI export) is relative to where `qnx-box studio` is launched, so run it from the project you want to work on:

```bash
cd path/to/your-project
qnx-box studio
```

Open **<http://127.0.0.1:5050>** in your browser to view the Control Studio dashboard. You can also verify the API health endpoint directly:

```bash
curl http://127.0.0.1:5050/api/status
```

The Studio provides **Init**, **Build**, **Run**, and **Test** actions, live QEMU
status and a **Stop** control. Use **Shell** to open a browser-based SSH session
to the QNX target; enter a command and press **Send**, then close the shell
without stopping the VM when finished. The **Status** button refreshes the
display immediately (it also refreshes automatically).

---

## CLI Workflow (`qnx.yaml`)

Run these commands from a QNX project directory containing `qnx.yaml`:

```yaml
project:
  name: my-qnx-app

target:
  arch: auto          # auto, x86_64, or aarch64le
  memory: 512M
  idle_timeout_min: 20 # Stop an unused background VM after 20 minutes; 0 disables it

build:
  cmd: cmake -B .qnx-box/build -DCMAKE_TOOLCHAIN_FILE=.qnx-box/qnx800.toolchain.cmake && cmake --build .qnx-box/build
  artifact: .qnx-box/build/my-qnx-app

run:
  cmd: ./my-qnx-app
  test_cmd: ./my-qnx-app --test
  timeout_sec: 30       # Hard timeout for non-interactive `run`
  test_timeout_sec: null # No test timeout unless explicitly configured
```

```bash
qnx-box init        # Auto-detect CMake/Makefile/C and generate qnx.yaml
qnx-box build       # Cross-compile with qcc and bundle .so libraries
qnx-box run         # Deploy to QNX 8.0 QEMU and stream output + telemetry
qnx-box test        # Run tests in headless QEMU, then always stop the VM
qnx-box status      # Show whether QEMU is running, with PID, SSH port, and uptime
qnx-box shell       # Open an interactive SSH shell in the QNX VM
qnx-box stop        # Stop the tracked VM and clear its state
qnx-box export-ci   # Export CI workflow into qnx-ci.yml
```

`qnx-box run` keeps QEMU running after the target program exits and prints its
PID and forwarded SSH port. A run started in an interactive terminal forwards
stdin and has no wall-clock timeout; non-interactive runs use `timeout_sec`
(30 seconds by default). `qnx-box test` has no timeout by default; set
`test_timeout_sec` to a positive number for an optional hard limit. The VM is
stopped after the test finishes or reaches that configured limit. If a test
hangs with no limit configured, stop the VM manually with `qnx-box stop`.

The VM idle watchdog defaults to 20 minutes (`target.idle_timeout_min`); it
warns before stopping an idle background VM. Set it to `0` to disable the
watchdog. `qnx-box status` and `qnx-box stop` can be run outside the project
directory; `run`, `test`, and `shell` use the current project's `qnx.yaml`.

---

## GitHub Actions CI

The repository workflow separates fast Python checks from QNX testing:

- **QNX/QEMU test:** self-hosted runner, on pushes and manual runs only.

### Generate a workflow for your QNX project

From the project directory containing `qnx.yaml`, run:

```bash
qnx-box export-ci
```

This creates `.github/workflows/qnx-ci.yml`. The generated workflow runs
`qnx-box test` on a self-hosted runner labeled with the triggering GitHub
username. It has a five-minute job timeout; a matching runner must be online
for the job to start.

### Set up a runner

1. In your repository, open **Settings → Actions → Runners → New self-hosted runner**.
2. Follow GitHub's setup instructions and add your GitHub username as a runner label.
3. Ensure the runner service can access QNX SDP 8.0 and its license, QEMU on `PATH`,
   and the QNX environment (`QNX_BASE`, `QNX_SDP_PATH`, or `QNX_TARGET`).

To share one runner, change `runs-on` in the generated workflow to
`[self-hosted]`. Restrict that runner to the intended repository.

**Security:** Self-hosted jobs execute repository code on your machine. The
username label routes jobs; it is not an access control. Protect branches that
can trigger pushes, use a dedicated least-privilege runner, and keep unrelated
credentials off it. QNX jobs do not run on pull requests.

---

## Evidence of QNX 8.0 Integration

* **Host Toolchain Orchestration (`qnx_box/core/`):** Wraps QNX SDP 8.0 `qnxsdp-env`, `qcc`, `mkqnximage`, and `nto*-readelf`, and generates QNX 8.0 CMake toolchain files.
* **Native QNX Target Companion (`target-agent/`):** Written in C for QNX Neutrino 8.0, utilizing `ClockCycles()` hardware timers and `/proc` `devctl()` (`DCMD_PROC_INFO`) interfaces.
* **Sample Workloads (`examples/`):** Demonstrates QNX message-passing IPC (`ChannelCreate`, `MsgSend`, `MsgReceive`) and high-resolution real-time timers.

---

## License

This project is licensed under the MIT License - see the [LICENSE](LICENSE) file for details.
