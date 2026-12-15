<p align="center">
  <img src="doc/assets/qnx-box-logo.svg" alt="QNX-Box logo" width="128" height="128">
</p>

<h1 align="center">QNX-Box</h1>

<p align="center"><strong>QNX 8.0 development, from any laptop.</strong><br>
One command-line tool to build, run, test and ship QNX programs on Windows, Linux and macOS.</p>

<p align="center">
  <img alt="QNX SDP 8.0" src="https://img.shields.io/badge/QNX%20SDP-8.0-0d0d0d?style=flat-square">
  <img alt="Python 3.11+" src="https://img.shields.io/badge/python-3.11%2B-2b59ff?style=flat-square&logo=python&logoColor=white">
  <img alt="Platforms" src="https://img.shields.io/badge/platforms-Windows%20%7C%20Linux%20%7C%20macOS-16a34a?style=flat-square">
  <img alt="Runs in QEMU" src="https://img.shields.io/badge/runs%20in-QEMU-ff6600?style=flat-square&logo=qemu&logoColor=white">
  <img alt="GitHub Actions" src="https://img.shields.io/badge/CI-GitHub%20Actions-2088ff?style=flat-square&logo=githubactions&logoColor=white">
  <a href="LICENSE"><img alt="License: MIT" src="https://img.shields.io/badge/license-MIT-0d0d0d?style=flat-square"></a>
</p>

Building for QNX usually means juggling the QNX toolchain, target libraries,
virtual-machine setup, and the steps to copy and run a program on the target.
QNX-Box brings that workflow together: configure your project once, then use a
few commands to build it with QNX SDP, run it in a QEMU-based QNX virtual
machine, and see its output and execution time. QNX-Box can also bundle the
libraries your program needs and provides a local Web Studio and GitHub Actions
workflow support.

| Platform | Status |
|---|---|
| Windows | Working and verified for x86_64 (Intel/AMD) and aarch64le (Arm) targets |
| Linux | Working and verified end to end (build, run, test) on Ubuntu 24.04; timing telemetry needs a prebuilt `qnx-agent` |
| macOS | x86_64 and aarch64le build, run, and test verified on an Intel Mac; Apple Silicon not yet verified |

See the [roadmap](doc/QNX-Box_Roadmap-v2.md#current-task-status) for the status
of the project's major tasks.

## How it works

1. QNX-Box reads your project settings from `qnx.yaml`.
2. It uses the QNX compiler (`qcc`) from your installed SDP to build a QNX program.
3. QEMU starts a QNX virtual machine, and QNX-Box transfers the program to it.
4. QNX-Box runs the program and shows its output and execution time.

You can use the command line or the local Web Studio to build and run projects.
On macOS, QNX-Box builds inside an existing Docker container and runs QEMU
on your Mac.

## What you need

- **QNX SDP 8.0** installed and licensed. This provides the QNX compiler and
  target files; QNX-Box does not include the SDP.
- **QNX SDP 8.0 QEMU Virtualization Drivers (Startup)**, which provides **startup-qemu-virt**, required to build the QEMU image.
- **QNX SDP 8.0 Virtualization Drivers, Block**, which provides **devb-virtio**, required for the guest to access its disk;
- **QEMU**, used to run the QNX virtual machine.
- **Python 3.11 or newer**.

On macOS, you also need **Docker** running and an existing container with QNX
SDP 8.0 installed and licensed. Mount your project folder into the container
with write access. The container can be stopped; QNX-Box starts it when needed.
It must not be configured for Docker auto-removal. QNX-Box does not install or
activate the SDP or manage your license.

### macOS: prepare the container

Your container needs the QNX SDP x86_64 tools (`qcc` and `ntox86_64-readelf`)
and target libraries, Bash, and standard Linux utilities. The included example
also needs CMake 3.20 or newer and Ninja; Makefile projects need `make`. To
generate a QNX image, the container also needs `mkqnximage`.

For an existing **Ubuntu or Debian** container, replace `my-qnx-container`
with its name and run these commands in your Mac terminal:

```bash
docker ps -a
docker start my-qnx-container
docker exec -u root my-qnx-container apt-get update
docker exec -u root my-qnx-container apt-get install -y bash coreutils findutils cmake ninja-build make
docker exec my-qnx-container cmake --version
```

For another Linux distribution, use its package manager. These commands do not
install or activate QNX SDP. Starting the container yourself leaves it running;
stop it with `docker stop my-qnx-container` when you no longer need it.

## Get started

The commands below assume you have cloned this repository and installed the
prerequisites above. Run them from the repository root.

### 1. Install QNX-Box

Create and activate a Python environment, then install the project. In
PowerShell:

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\Activate.ps1
```

On Linux or macOS, use:

```bash
python3 -m venv .venv
source .venv/bin/activate
```

Then, from the repository root, install QNX-Box:

```bash
python -m pip install -r requirements.txt
python -m pip install -e .
```

Once installed, the `qnx-box` command is available in that environment.

### 2. Run the included example

The `01-hello-qnx` sample is the simplest end-to-end check. It builds a QNX
program, runs it in QEMU, and prints information from the QNX system.

On Windows:

```powershell
cd examples\01-hello-qnx
qnx-box build
qnx-box run
```

On Linux, use the same commands with `cd examples/01-hello-qnx`.

On macOS, first choose the container for this project:

```bash
cd examples/01-hello-qnx
qnx-box init
```

Enter the name or ID of your existing container when prompted. QNX-Box saves
your choice in the existing `qnx.yaml`. If a container is already configured,
`init` leaves it unchanged and does not prompt. For this x86_64 walkthrough,
open `qnx.yaml` and change the `arch` line under `target`:

```yaml
target:
  arch: x86_64
```

Keep the other settings, then run:

```bash
qnx-box build
qnx-box run
qnx-box test
```

`qnx-box test` runs the example's automated smoke test. On Windows or Linux,
you can run it from the example directory too. Your QNX SDP and QEMU installation
must support the architecture selected in `qnx.yaml`.

For a different project, run `qnx-box init` in its directory to create a
starter `qnx.yaml`, then edit the generated build and run commands as needed.
On macOS, `init` also offers to add a container to an existing project that
does not already have one configured.

### 3. Open the Web Studio (optional)

From a project directory containing `qnx.yaml`, start the local dashboard:

```powershell
qnx-box studio
```

Open <http://127.0.0.1:5050>. The Studio provides Build, Run, and Test actions,
live output, QEMU status controls, a browser-based SSH shell, execution-time
measurements, and CI workflow export. It works with the project in the
directory where you start it.

---

## macOS container settings

Normally, entering your container name during `qnx-box init` is all you need.
QNX-Box finds your project through the container's existing mount and looks for
the QNX environment script inside the container.

If QNX-Box cannot find that script, add `sdp_env` under the existing `docker`
section in your project's `qnx.yaml`. Keep your container name and replace
the example path with the script's absolute path **inside the container**:

```yaml
docker:
  container: my-qnx-container
  sdp_env: /path/to/qnxsdp-env.sh
```

QNX-Box stops a container it started after it is no longer needed. If the
container was already running, QNX-Box leaves it running and tells you.

### Optional: select a container for the current terminal

You do not need an environment variable when your project has a container
saved in `qnx.yaml`. To temporarily use a different container for commands
run from your Mac terminal, use:

```bash
export QNX_BOX_DOCKER_CONTAINER=my-qnx-container
```

While this variable is set, QNX-Box uses that container instead of the one
saved in `qnx.yaml`, for projects run from that terminal. To go back to each
project's saved container, run:

```bash
unset QNX_BOX_DOCKER_CONTAINER
```

The variable can also be set in a CI runner's environment when there is no
interactive prompt.

---

## CLI commands and project settings

QNX-Box reads `qnx.yaml` in the current project directory. It tells QNX-Box
which target to build for and which commands to use to build and run your app.
Here is a simplified example:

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
qnx-box run         # Run in QEMU and show output + execution time
qnx-box test        # Run tests in headless QEMU, then always stop the VM
qnx-box status      # Show whether QEMU is running, with PID, SSH port, and uptime
qnx-box shell       # Open an interactive SSH shell in the QNX VM
qnx-box stop        # Stop the tracked VM and clear its state
qnx-box export-ci   # Export CI workflow into qnx-ci.yml
```

### Changing project settings

Edit `qnx.yaml` to change how your project is built and run:

- `build.cmd` is the build command. Changing `build.system` alone does not
  change that command. You can use your own command, such as a Ninja command.
- `run.cmd` must name the built program. You can also add arguments, such as
  `./my-qnx-app --verbose`.
- For a generated single-file project, QNX-Box updates the compiler command
  when the target architecture changes and tells you what it changed.

If you change a setting while the VM is running, stop it and build again:

```bash
qnx-box stop
qnx-box build
```

Changing only comments or formatting does not require a restart. `run` and
`test` also build automatically, but they will not stop a running VM to apply
new settings. Stopping the VM interrupts its programs and may lose files that
have not yet been saved to its disk.

### Running and stopping the VM

- `qnx-box run` leaves the VM running after your program exits. In a terminal,
  you can interact with the program and there is no time limit. Without an
  interactive terminal, `timeout_sec` applies (30 seconds by default).
- `qnx-box test` stops the VM when the test finishes. Tests have no time limit
  by default; set `test_timeout_sec` to a positive number to add one. If a
  test hangs, use `qnx-box stop`.
- An idle VM stops after 20 minutes by default, with a warning first. Change
  `target.idle_timeout_min` to adjust this, or set it to `0` to disable it.

You can run `qnx-box status` and `qnx-box stop` from any directory. Run
`qnx-box run`, `qnx-box test`, and `qnx-box shell` from your project directory.

### If a cached image cannot be used

QNX-Box uses the raw disk for its generated images and checks existing images
before using them. Custom images configured with `target.image_path` keep
their existing behavior.

If QNX-Box reports an incomplete or unverifiable cached image, stop the VM
and move `~/.qnx-box/images/<arch>` to a backup location. The next run creates
a fresh image. Files saved inside the old VM remain in the backup; they are
not copied to the new image automatically.

---

## GitHub Actions CI

QNX-Box can generate a GitHub Actions workflow that runs your project's
`qnx-box test` command whenever code is pushed, or when you start the workflow
manually. Because QNX SDP and QEMU must be installed and licensed, the job runs
on a **self-hosted runner**: a computer you control that has those tools.

### Generate a workflow for your QNX project

From the project directory containing `qnx.yaml`, run:

```bash
qnx-box export-ci
```

This creates `.github/workflows/qnx-ci.yml` in the repository. A generated
workflow looks like this (the project directory below is an example):

```yaml
name: QNX app CI

on:
  push:                 # Run when commits are pushed
  workflow_dispatch:    # Also allow a manual run from GitHub

permissions:
  contents: read        # Allow checkout, but no repository writes

jobs:
  qnx-test:
    if: github.event_name == 'push' || github.event_name == 'workflow_dispatch'
    runs-on: [self-hosted, "${{ github.actor }}"]  # Your runner's labels
    timeout-minutes: 5                             # Stop a stuck job
    defaults:
      run:
        working-directory: examples/01-hello-qnx  # Folder containing qnx.yaml
    steps:
      - name: Checkout repository
        uses: actions/checkout@v4

      - name: Set up Python
        uses: actions/setup-python@v5
        with:
          python-version: "3.11"

      - name: Show working directory
        run: pwd

      - name: Install QNX-Box
        working-directory: ${{ github.workspace }} # Install from repository root
        run: |
          python -m pip install --upgrade pip
          python -m pip install -r requirements.txt
          python -m pip install -e .

      - name: Run QNX tests
        run: qnx-box test
```

`runs-on` selects a self-hosted runner with both the `self-hosted` label and a
label matching the GitHub username that triggered the workflow. The runner
must be online and have access to QNX SDP, its license, and QEMU. Change
`working-directory` to the project folder
that contains the `qnx.yaml` you want to test. `qnx-box test` builds and runs
that project's test command in QEMU and stops the VM afterward.

### Set up a runner

1. In your repository, open **Settings → Actions → Runners → New self-hosted runner**.
2. Follow GitHub's setup instructions and add your GitHub username as a runner label.
3. Ensure the runner service can access QNX SDP 8.0 and its license and QEMU on
   `PATH`. On Windows and Linux, also configure the QNX environment
   (`QNX_BASE`, `QNX_SDP_PATH`, or `QNX_TARGET`).

On a macOS runner, the SDP must be set up and licensed inside the existing
container, and the checkout must be in a writable bind mount. The runner
service needs access to Docker and host QEMU. Set `docker.container` in the
project's `qnx.yaml` or `QNX_BOX_DOCKER_CONTAINER` in the runner service's
environment; CI does not prompt for a container.

To share one runner, change `runs-on` in the generated workflow to
`[self-hosted]`. Restrict that runner to the intended repository.

**Security:** Self-hosted jobs execute repository code on your machine. The
username label routes jobs; it is not an access control. Protect branches that
can trigger pushes, use a dedicated least-privilege runner, and keep unrelated
credentials off it. QNX jobs do not run on pull requests.

---

## QNX-specific components

QNX-Box uses the QNX SDP compiler and tools to build QNX binaries. Its
[`qnx-agent`](target-agent/) companion measures application execution time on
the QNX target. The [`examples/`](examples/) directory includes a hello-world
program, a single-file interactive calculator, an IPC demonstration, and a
real-time timer sample.

---

## License

This project is licensed under the MIT License - see the [LICENSE](LICENSE) file for details.
