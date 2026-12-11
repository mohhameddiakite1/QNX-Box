# QNX-Box

**A cross-platform CLI runner and Flask Web Control Studio for building, running, profiling, and CI-testing QNX 8.0 software on Windows, Linux, and macOS.**

QNX-Box removes the manual setup friction of QNX SDP 8.0 development. Define your project once in `qnx.yaml`, and QNX-Box handles cross-compilation (natively on Windows/Linux or via a Docker build bridge on macOS), `.so` shared library bundling, QEMU VM lifecycle management, SSH/SFTP deployment, microsecond profiling, and GitHub Actions CI/CD.

> **Project Status — Active development**  
> The core repository structure, CLI entrypoint, Flask Control Studio UI, and endpoint skeletons are in place and runnable. Full QNX SDP 8.0 compilation, QEMU orchestration, `qnx-agent` telemetry, and sample workloads are currently under active development.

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
| ✅ **Done** | Implement QEMU image lifecycle, port allocation, warm state, and CI teardown. |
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
Start the local Flask server from the repository root:

```bash
qnx-box studio
```

Open **<http://127.0.0.1:5050>** in your browser to view the Control Studio dashboard. You can also verify the API health endpoint directly:

```bash
curl http://127.0.0.1:5050/api/status
```

---

## Planned Workflow (`qnx.yaml`)

Once complete, running any QNX 8.0 project requires only a declarative `qnx.yaml` file at the project root:

```yaml
project:
  name: my-qnx-app

target:
  arch: auto          # auto, x86_64, or aarch64le
  memory: 512M

build:
  cmd: cmake -B .qnx-box/build -DCMAKE_TOOLCHAIN_FILE=.qnx-box/qnx800.toolchain.cmake && cmake --build .qnx-box/build
  artifact: .qnx-box/build/my-qnx-app

run:
  cmd: ./my-qnx-app
  test_cmd: ./my-qnx-app --test
```

```bash
qnx-box init        # Auto-detect CMake/Makefile/C and generate qnx.yaml
qnx-box build       # Cross-compile with qcc and bundle .so libraries
qnx-box run         # Deploy to QNX 8.0 QEMU and stream output + telemetry
qnx-box test        # Run tests in headless QEMU, then always stop the VM
```

---

## GitHub Actions CI

The repository workflow in `.github/workflows/qnx-ci.yml` runs Python unit tests
on GitHub-hosted Ubuntu runners for pushes and pull requests. Its QNX end-to-end
job runs only on pushes or manual dispatch and requires a self-hosted runner
with QNX SDP 8.0, a valid license, Python 3.11+, and QEMU installed. Fork pull
requests do not run on the self-hosted runner.

To register a per-user runner, open **Settings → Actions → Runners → New
self-hosted runner** in the repository and follow GitHub's setup instructions.
When configuring the runner, add your GitHub username as an additional label
(for example, `./config.sh --url <repository-url> --token <registration-token>
--labels <github-username>` on Linux). The runner must have the QNX environment
available to the service account, including `QNX_BASE`, `QNX_SDP_PATH`, or
`QNX_TARGET`, and the QEMU executable on `PATH`. Keep registration tokens
private and install the runner as a service if it should be available when
you are logged out.

`qnx-box export-ci` generates a workflow for a user's QNX project with only
the QNX QEMU test job. It runs on `[self-hosted, "${{ github.actor }}"]` for
pushes or manual dispatch, with a five-minute job timeout. A teammate needs an
online runner carrying their username label; jobs may otherwise wait in the
queue. To share one runner, change `runs-on` in the generated file to
`[self-hosted]` and ensure that runner is restricted to the repository.

The actor label is for runner routing, not authorization. Self-hosted runners
execute repository code with the runner account's permissions, so use a
dedicated, least-privilege machine, restrict its runner group to the intended
repository, avoid storing unrelated credentials there, and protect branches
that can trigger pushes. 

---

## Evidence of QNX 8.0 Integration

* **Host Toolchain Orchestration (`qnx_box/core/`):** Wraps QNX SDP 8.0 `qnxsdp-env`, `qcc`, `mkqnximage`, and `nto*-readelf`, and generates QNX 8.0 CMake toolchain files.
* **Native QNX Target Companion (`target-agent/`):** Written in C for QNX Neutrino 8.0, utilizing `ClockCycles()` hardware timers and `/proc` `devctl()` (`DCMD_PROC_INFO`) interfaces.
* **Sample Workloads (`examples/`):** Demonstrates QNX message-passing IPC (`ChannelCreate`, `MsgSend`, `MsgReceive`) and high-resolution real-time timers.

---

## License

This project is licensed under the MIT License - see the [LICENSE](LICENSE) file for details.
