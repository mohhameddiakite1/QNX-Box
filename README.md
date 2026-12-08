# QNX-Box

**A cross-platform CLI runner and Flask Web Control Studio for building, running, profiling, and CI-testing QNX 8.0 software on Windows, Linux, and macOS.**

QNX-Box removes the manual setup friction of QNX SDP 8.0 development. Define your project once in `qnx.yaml`, and QNX-Box handles cross-compilation (natively on Windows/Linux or via a Docker build bridge on macOS), `.so` shared library bundling, QEMU VM lifecycle management, SSH/SFTP deployment, microsecond profiling, and GitHub Actions CI/CD.

> **Project Status — Active development**  
> The core repository structure, CLI entrypoint, Flask Control Studio UI, and endpoint skeletons are in place and runnable. Full QNX SDP 8.0 compilation, QEMU orchestration, `qnx-agent` telemetry, and sample workloads are currently under active development.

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
qnx-box test --ci   # Run automated tests in headless QEMU and return exit code
```

---

## Evidence of QNX 8.0 Integration

* **Host Toolchain Orchestration (`qnx_box/core/`):** Wraps QNX SDP 8.0 `qnxsdp-env`, `qcc`, `mkqnximage`, and `nto*-readelf`, and generates QNX 8.0 CMake toolchain files.
* **Native QNX Target Companion (`target-agent/`):** Written in C for QNX Neutrino 8.0, utilizing `ClockCycles()` hardware timers and `/proc` `devctl()` (`DCMD_PROC_INFO`) interfaces.
* **Sample Workloads (`examples/`):** Demonstrates QNX message-passing IPC (`ChannelCreate`, `MsgSend`, `MsgReceive`) and high-resolution real-time timers.

---

## License

This project is licensed under the MIT License - see the [LICENSE](LICENSE) file for details.
