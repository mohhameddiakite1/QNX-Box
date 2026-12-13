# QNX-Box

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
| Linux | Implemented; awaiting confirmation |
| macOS | Under development |

See the [roadmap](doc/QNX-Box_Roadmap-v2.md#current-task-status) for the status
of the project's major tasks.

## How it works

1. QNX-Box reads your project settings from `qnx.yaml`.
2. It uses the QNX compiler (`qcc`) from your installed SDP to build a QNX program.
3. QEMU starts a QNX virtual machine, and QNX-Box transfers the program to it.
4. QNX-Box runs the program and shows its output and execution time.

You can use the command line or the local Web Studio to build and run projects.

## What you need

- **QNX SDP 8.0** installed and licensed. This provides the QNX compiler and
  target files; QNX-Box does not include the SDP.
- **QEMU**, used to run the QNX virtual machine.
- **Python 3.11 or newer**.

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

On Linux, use:

```bash
python3 -m venv .venv
source .venv/bin/activate
```

Then, from the repository root on either platform, install QNX-Box:

```bash
python -m pip install -r requirements.txt
python -m pip install -e .
```

Once installed, the `qnx-box` command is available in that environment.

### 2. Run the included example

The `01-hello-qnx` sample is the simplest end-to-end check. It builds a QNX
program, runs it in QEMU, and prints information from the QNX system:

```powershell
cd examples\01-hello-qnx
qnx-box build
qnx-box run
```

Run its automated smoke test with `qnx-box test`. The sample's `qnx.yaml`
selects the target architecture; make sure your QNX SDP and QEMU installation
include support for that target.

For a different project, run `qnx-box init` in its directory to create a
starter `qnx.yaml`, then edit the generated build and run commands as needed.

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
must be online and have access to QNX SDP, its license, QEMU, and the required
QNX environment variables. Change `working-directory` to the project folder
that contains the `qnx.yaml` you want to test. `qnx-box test` builds and runs
that project's test command in QEMU and stops the VM afterward.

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

## QNX-specific components

QNX-Box uses the QNX SDP compiler and tools to build QNX binaries. Its
[`qnx-agent`](target-agent/) companion measures application execution time on
the QNX target. The [`examples/`](examples/) directory includes a hello-world
program, an IPC demonstration, and a real-time timer sample.

---

## License

This project is licensed under the MIT License - see the [LICENSE](LICENSE) file for details.
