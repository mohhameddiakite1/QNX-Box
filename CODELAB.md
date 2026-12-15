# QNX-Box Codelab: Your First QNX 8.0 App, From Zero to Running Target

**What you will do:** install the QNX SDP 8.0 toolchain, then use a single
command, `qnx-box`, to initialize, cross-compile, deploy, run, and test a
real QNX 8.0 program inside a QEMU virtual machine. No manual QEMU command
lines, no manual `scp`/`ssh`, no hand-built VM image.

**Example used:** `examples/01-hello-qnx`, a small CMake C program that
prints the target's `uname` information. It is the smoke test for the whole
chain: if this example passes, the SDP, the cross-compiler, the QEMU image,
and the SSH deployment all work.

**Hosts covered:** Windows 10/11 and Linux (Ubuntu). Both hosts are proven
end to end against a real, licensed QNX SDP 8.0 (Windows: verified
9 December 2026; Linux: verified 10 December 2026). The Web Studio flow
of Part 2 is also proven end to end on Windows, verified live on
14 December 2026. The commands are the
same on both hosts; only the setup differs, and the Linux differences are
collected in Part 3. On macOS the same commands apply, but builds run in
a Docker container; follow the macOS setup in the [README](README.md)
instead of the Windows/Linux setup in Part 0.

**Time:** about 10 minutes once the SDP is installed, plus the one-time
QEMU image build on the first `run`/`test` (the image is cached afterwards
in `~/.qnx-box/images/` and reused).

> **One rule for every step:** run all `qnx-box` commands **from inside the
> project folder**. There is no `--project` option: the configuration lives
> in the `qnx.yaml` file of the current folder, and QNX-Box works on the
> project it finds there.

---

## Part 0 — Prerequisites

You need five things on the host, on Windows and Linux alike:

| # | Prerequisite | How to check |
|---|---|---|
| 1 | Python 3.11 or newer | `python --version` |
| 2 | QNX SDP 8.0, installed and licensed, **plus the two QEMU driver packages of Step 1, point 5** | see Step 1 |
| 3 | QEMU on the `Path` (`qemu-system-aarch64` for this example's `aarch64le` target) | `qemu-system-aarch64 --version` |
| 4 | CMake | `cmake --version` |
| 5 | Ninja (the CMake builds are generated for Ninja) | `ninja --version` |

### Step 1 — Install QNX SDP 8.0

1. Register for a free **QNX Everywhere** license on the QNX website.
2. Download and install **QNX Software Center**.
3. From QNX Software Center, install **QNX Software Development Platform
   8.0**.
4. Note where it landed. The locations QNX-Box discovers automatically
   include:
   - Windows: `C:\qnx800` and `C:\Users\<your-username>\qnx806`
   - Linux: `~/qnx800` and `/opt/qnx800`
   - or wherever `sdp.path` in `qnx.yaml`, or the `QNX_SDP_PATH`
     environment variable, points.

   If your SDP is somewhere else, either set `QNX_SDP_PATH` to its folder
   or fill in `sdp.path` in the project's `qnx.yaml` (Step 5 shows the
   file). Otherwise `qnx-box build` stops at SDP discovery and tells you
   the SDP was not found.
5. Still in QNX Software Center, install two additional SDP 8.0 packages.
   The base SDP alone cannot produce a working QEMU target; both were
   real blockers during verification, each with its own symptom:
   - **QEMU Virtualization Drivers (Startup)** — provides
     `startup-qemu-virt`, the board startup `mkqnximage` needs to build
     the QEMU image at all.
   - **Virtualization Drivers, Block** — provides `devb-virtio`, the
     guest's virtio disk driver. Without it the image builds without
     complaint, but the guest boots with no disk attached and SSH never
     becomes ready.

### Step 2 — Install QEMU

**Windows:**

```bat
winget install SoftwareFreedomConservancy.QEMU
```

Then add `C:\Program Files\qemu` to the Windows system `Path`
(Settings → "Edit the system environment variables" → Environment
Variables → `Path` → New), **completely close and reopen your terminal**
(and VS Code, if you use it: it caches the `Path` from when it first
opened, which is the classic reason for a misleading
"qemu-system-x86_64: command not found").

Verify:

```bat
qemu-system-x86_64 --version
```

**Linux:** install QEMU from your distribution's packages, then verify the
same way:

```bash
qemu-system-x86_64 --version
which qemu-system-x86_64
```

### Step 3 — Install QNX-Box itself

Clone the repository, create and activate a Python 3.11+ environment (a
`venv` or a Conda environment, whichever you already use), and install the
CLI in editable mode, from the repository root:

```bash
python -m pip install -r requirements.txt
python -m pip install -e .
```

> Do not use `uv` or a `pyproject.toml` flow for this repository: it uses
> the classic `setup.py` + `requirements.txt` setup on purpose.

Verify the tool exists:

```bash
qnx-box --help
```

**What you should see:** the list of subcommands (`init`, `build`, `run`,
`test`, `shell`, `status`, `stop`, `export-ci`, `studio`). If the shell
answers "command not found", the environment where you ran
`pip install -e .` is not the environment active in this terminal:
activate it and retry.

### Step 4 — Linux only, before going further: load the SDP environment and check KVM

Two Linux specifics, both learned during the real-SDP verification on
Ubuntu 24.04 (10 December 2026). Do them now; Part 3 explains why in
detail.

1. In **every new terminal session**, load the SDP environment first:

   ```bash
   . ~/qnx800/qnxsdp-env.sh
   ```

   (Adjust the path if your SDP is elsewhere.) Parts of the toolchain,
   notably the `nto*-readelf` bundler step, expect the SDP tools to be on
   the `PATH` of your shell.

2. Check hardware acceleration:

   ```bash
   ls -l /dev/kvm
   groups
   ```

   `/dev/kvm` must exist and your user must be in the `kvm` group **in the
   session that launches the test**. You will use this in Step 10.

On Windows there is nothing equivalent to do: QNX-Box loads
`qnxsdp-env.bat` for you on every build.

---

## Part 1 — The walkthrough (Windows and Linux)

### Step 5 — Go to the example project

```bash
cd examples/01-hello-qnx
```

Look at what is in the folder: `main.c`, `CMakeLists.txt`, `README.md`,
and a ready-made `qnx.yaml`. The program itself is tiny on purpose: in
normal mode it prints `Hello from QNX 8.0` followed by the target's
`uname` fields; in `--test` mode it checks its own `uname` data and exits
0 only if everything passes.

### Step 6 — Initialize the project: `qnx-box init`

```bash
qnx-box init
```

**What it does:** detects the project type (`CMakeLists.txt` → CMake,
`Makefile` → makefile, bare `.c`/`.cpp` files → single-file), generates
`qnx.yaml` if needed, and, for CMake projects, generates the QNX 8.0
CMake toolchain file at `.qnx-box/qnx800.toolchain.cmake`.

**What you should see** on this example, which already ships a
`qnx.yaml`:

```text
qnx.yaml already exists; left unchanged
```

(On a project without one, the same command prints
`Initialized qnx.yaml`.)

Open `qnx.yaml` and read it — this one file is the whole contract:

```yaml
project:
  name: 01-hello-qnx
target:
  arch: aarch64le
  cpus: 2
  memory: 1G
  extra_qemu_args: []
  image_path: ''
sdp:
  path: ''
build:
  system: cmake
  cmd: cmake -G "Ninja" -S . -B .qnx-box/build -DCMAKE_TOOLCHAIN_FILE=.qnx-box/qnx800.toolchain.cmake
    && cmake --build .qnx-box/build
  artifact: .qnx-box/build/hello-qnx
run:
  cmd: ./hello-qnx
  test_cmd: ./hello-qnx --test
  timeout_sec: 30
```

Points to notice: this example pins its target explicitly
(`arch: aarch64le`, 2 CPUs, 1G of memory); `build.artifact` is the path
the rest of the chain will deploy; `run.test_cmd` is what `qnx-box test`
will execute on the target; `run.timeout_sec` is the time limit for a
non-interactive `qnx-box run` (a `run` in an interactive terminal and
`qnx-box test` have no limit unless you set `run.test_timeout_sec`); and
`target.extra_qemu_args` starts empty — Step 10 uses it on Linux.

### Step 7 — Cross-compile: `qnx-box build`

```bash
qnx-box build
```

**What it does:** discovers the SDP, loads its environment
(`qnxsdp-env.bat` on Windows, `qnxsdp-env.sh` on Linux), runs the
`build.cmd` from `qnx.yaml` — here a CMake + Ninja build driven by the
generated QNX toolchain file, so the compiler doing the work is the real
QNX `qcc` — then checks that the artifact exists **and is a QNX ELF
binary**, and finally inspects it with `nto*-readelf` to bundle the
shared libraries it needs into `.qnx-box/bundle/`.

**What you should see:** the compiler's own output (on a real SDP, CMake
identifies the compiler as QCC 12.2.0), ending with the CLI's own summary
lines, in this form:

```text
Build succeeded: .qnx-box/build/hello-qnx
Bundled libraries: <the libraries the ELF needs, comma-separated>
```

The exact bundled list depends on the host and SDP; on the verified
Linux run it was `libc.so.6` and `libgcc_s.so.1`. If a dependency cannot
be resolved, the CLI prints an `Unresolved dependencies:` line instead of
hiding it.

**If it fails:** a missing SDP stops here with a discovery error (fix:
Step 1, point 4). A missing Ninja stops the CMake generation (fix:
install Ninja and check `ninja --version`).

### Step 8 — Run on the target: `qnx-box run`

```bash
qnx-box run
```

**What it does, in order:** rebuilds if needed, makes sure a QNX 8.0
QEMU VM is available (first time: it generates the QEMU image with
`mkqnximage` and caches it; later runs reuse the warm VM, whose PID and
SSH port are tracked in `~/.qnx-box/state.json`), uploads the artifact
and its bundled libraries over SFTP into `~/qnx-box/` **inside the
guest** (never `/tmp`, which can be mounted `noexec`), marks them
executable, and executes `run.cmd` over SSH.

**What you should see** — the program's own output, printed once:

```text
Hello from QNX 8.0
  sysname : QNX
  nodename: <guest hostname>
  release : 8.0.0
  version : <QNX build version string>
  machine : aarch64le
```

The two lines that prove you are really on QNX are `sysname : QNX` and
`release : 8.0.0`: this output comes from the guest, not from your host.
The `qnx-agent` telemetry companion is deployed with the run, so a
`Telemetry: {...}` line follows with the measured execution data (exit
code and execution time, also written to `.qnx-box/telemetry.json` in
the project folder). If the agent ran but produced no telemetry, the
CLI says so explicitly with a `Telemetry unavailable:` line instead of
staying silent.

The command returns **the target program's own exit code** (0 here).

### Step 9 — Test on the target: `qnx-box test`

```bash
qnx-box test
```

**What it does:** the same build → VM → deploy chain as `run`, but it
executes `run.test_cmd` (`./hello-qnx --test`) instead of `run.cmd`.

**What you should see** — the program's self-test, running inside QNX:

```text
hello-qnx self-test
  [PASS] sysname is non-empty
  [PASS] release is non-empty
  [PASS] version is non-empty
  [PASS] machine is non-empty
  [PASS] nodename is non-empty
  [PASS] sysname is "QNX"
SELF-TEST OK
```

The `sysname is "QNX"` check only exists in target builds; it is the
guard against "the test passed, but on the wrong operating system". The
CLI exits with the target's exit code: 0 on `SELF-TEST OK`, non-zero on
any `[FAIL]`.

> **About the end of a `test`:** the current CLI stops the VM when the
> test finishes (`QEMU VM stopped after test.`) and exits with the
> target's exit code. There is no separate CI flag: plain
> `qnx-box test` is the full unattended chain. If a later step needs
> the guest again, `qnx-box run` warms a fresh VM.

### Step 10 — Linux only: if `run` or `test` times out waiting for SSH, turn on KVM

Symptom, seen during the real Linux verification: QEMU starts without
any error, then the step fails with a timeout waiting for QEMU SSH.

Cause: by default QNX-Box does not request hardware acceleration, so
QEMU emulates the guest in pure software (TCG). On Linux that is slow
enough for the guest's SSH server to miss the startup deadline. This is
an emulation-speed problem, not a QNX problem.

Fix, in the project's `qnx.yaml`, using the escape hatch that exists for
exactly this — the `extra_qemu_args` line is already there, empty; fill
it in:

```yaml
target:
  extra_qemu_args: ["-accel", "kvm"]
```

Then re-run the failing command. With KVM on, the full
build → VM → deploy → test chain passes on Linux. Prerequisites (Step
4): `/dev/kvm` present (on a VM host, nested virtualization enabled) and
your user in the `kvm` group for the launching session.

### Step 11 — Look inside the running target: `qnx-box shell`

With the VM warm from Steps 8–9:

```bash
qnx-box shell
```

**What it does:** opens an SSH session into the running QNX guest, as
user `qnxuser`, so you can inspect the target yourself instead of
trusting the tool.

**What to check once inside** (these are guest commands, run them at the
QNX prompt):

```sh
uname -a
ls ~/qnx-box
./hello-qnx
```

You should find your deployed binary in `~/qnx-box/`, and running it by
hand prints the same `Hello from QNX 8.0` block as Step 8. Leave the
shell with:

```sh
exit
```

> Equivalent by hand, if you ever need it: the SSH port of the current
> VM is the `ssh_port` field of `~/.qnx-box/state.json` (Windows:
> `C:\Users\<your-username>\.qnx-box\state.json`). It changes when the VM
> restarts, which is why `qnx-box shell` exists. A manual connection
> looks like:
> `ssh -m hmac-sha2-512 -p <ssh_port> qnxuser@127.0.0.1`

### Step 12 — Check the machine's state: `qnx-box status`

```bash
qnx-box status
```

**What you should see** depends on the VM's state. Before Step 8, or
after Step 13:

```text
QEMU VM is stopped.
```

With the VM warm from Steps 8–9, one line with the tracked state, plus
a second line about the idle watchdog:

```text
QEMU VM is running: PID <pid>, SSH port <port> (ready), arch aarch64le, uptime <duration>, idle <duration>.
Idle auto-stop is set to 20 minutes. View watchdog messages in ~/.qnx-box/logs/vm-watchdog.log.
```

Run it at the three moments to see it earn its keep: before Step 8 (no
VM yet), after Step 8 (VM running, port shown), and after Step 13 (VM
stopped).

### Step 13 — Shut the target down: `qnx-box stop`

```bash
qnx-box stop
```

**What it does:** stops the warm QEMU VM managed by QNX-Box and clears
its tracked state, so the next `run` starts from a fresh boot instead of
reusing a stale guest.

The command itself answers `QEMU VM stopped.` (or `No running tracked
QEMU VM.` if there was nothing to stop).

**Verify:** run `qnx-box status` once more — it should now answer
`QEMU VM is stopped.` Your build artifacts in `.qnx-box/` are
untouched; only the virtual machine is gone.

### Step 14 — Bonus: the same flow, unattended

Once the interactive flow is green, the two commands a CI pipeline (or
an impatient developer) actually lives on:

```bash
qnx-box test          # full chain unattended, VM stopped at the end, target exit code preserved
qnx-box export-ci     # writes .github/workflows/qnx-ci.yml for this project
```

`export-ci` prints the path of the workflow it wrote
(`CI workflow written: ...`). One honest limitation, verified by reading
the generator: the generated workflow does **not** install the QNX SDP
or QEMU — it assumes a runner that already has them — so it will not
pass as-is on a bare GitHub-hosted runner.

---

## Part 2 — The same codelab in the Web Studio (optional)

Everything above also exists behind buttons. From the **project
folder** (the Studio controls the project of the folder it is started
from):

```bash
qnx-box studio
```

Open the page it serves (default port 5050). What you should see: a
dashboard whose status pills report the host, the target architecture,
`SDP found`, `QEMU running`, and the SSH port. Click
**Build** and watch the cross-compilation stream into the console; click
**Run** and the same `Hello from QNX 8.0` output from Step 8 appears,
with telemetry in the side panel when the agent is present. The Studio
and the CLI call the same core: if a button ever disagrees with the
terminal, believe the terminal and re-run the CLI step.

**Verified live on Windows, 14 December 2026** — a real Studio run of
this example, end to end. With the VM up, the header pills read:

```text
HOST Windows · ARCH aarch64le · SDP found · QEMU running · PID 24092
VM ARCH aarch64le · SSH :52012 ready · UPTIME 34s
```

(PID, SSH port, and uptime are per-boot values; yours will differ.) The
console showed the image build (`mkqnximage` generating the system, data,
and boot partitions), then the program's own output from inside the
guest:

```text
Hello from QNX 8.0
  sysname : QNX
  nodename: noname
  release : 8.0.0
  version : 2026/10/30-09:09:47EDT
  machine : QEMU_virt
[studio] run finished: success=True (31675 ms)
[studio] Run finished: success=true
```

Note `machine : QEMU_virt`: that is the guest reporting the QEMU `virt`
board it runs on. And the **TARGET TELEMETRY** side panel carried the
agent's JSON for the same run:

```json
{
    "command": "/data/home/qnxuser/qnx-box/hello-qnx",
    "cycles_per_sec": 62500000,
    "exec_time_us": 12226,
    "exit_code": 0,
    "pid": 643097,
    "proc_access": "denied",
    "process_count": 0,
    "processes": [],
    "timestamp": 1797280959
}
```

`exit_code: 0` and `exec_time_us: 12226` are the measured execution on
the target; `"proc_access": "denied"` is the expected `/proc` behaviour
explained in the Troubleshooting table, not an error.

---

## Part 3 — Linux notes (read before your first Linux run)

The Linux host is not a port of the Windows flow; it is the same tool
with a native Linux driver, verified against a real licensed SDP 8.0 on
Ubuntu 24.04 on 10 December 2026, and re-verified on 14 December 2026
against the current `core-cli` branch: build with the real `qcc`
("The C compiler identification is QCC 12.2.0"), VM boot, in-guest
execution printing `Hello from QNX 8.0`, the in-guest self-test printing
six `[PASS]` lines and `SELF-TEST OK`, and `qnx-box test` finishing
with exit code 0. The differences that matter:

1. **Load the SDP environment in your shell** (Step 4). The build
   driver sources `qnxsdp-env.sh` for the compile itself, but the
   bundler step calls `nto*-readelf` from your shell's `PATH`, so a
   terminal where the SDP environment was never loaded can build and
   then fail at bundling. `. ~/qnx800/qnxsdp-env.sh` at the start of
   every session removes the whole class.
2. **KVM can matter on slower hosts** (Step 10). Without
   `extra_qemu_args: ["-accel", "kvm"]` in `qnx.yaml`, a Linux host can
   hit "Timed out waiting for QEMU SSH": QEMU is running, just
   emulating too slowly. The 14 December re-verification passed without
   the flag on its host; keep Step 10 in reach if your host is slower.
   `/dev/kvm` must exist and your user must be in the `kvm` group in
   the launching session.
3. **The two QEMU SDP addons are required on Linux too.** For the
   aarch64le target, the SDP needs "QNX SDP 8.0 QEMU Virtualization
   Drivers (Startup)" and "QNX SDP 8.0 Virtualization Drivers, Block"
   installed through the QNX Software Center, exactly as on Windows
   (Part 0). Without the first, image generation fails with
   `Host file 'startup-qemu-virt' not available`; without the second,
   the guest boots with no disk. QEMU itself must also be on the host:
   on Ubuntu, `sudo apt install qemu-system-arm` provides
   `qemu-system-aarch64`.
4. **Telemetry on Linux, stated plainly:** automatic target-agent
   builds are currently supported on Windows and macOS only. On Linux,
   `run` and `test` print `Telemetry unavailable: ... running the
   application directly.` and execute the application without the
   agent: same build, same boot, same guest output and self-test, but
   no `Telemetry: {...}` line and no `telemetry.json` on this host yet.
5. **Paths are the Unix ones:** SDP candidates are `~/qnx800` and
   `/opt/qnx800`; VM state is `~/.qnx-box/state.json`; the guest staging
   folder is `~/qnx-box/` exactly as on Windows.
6. Everything else — commands, `qnx.yaml`, expected outputs — is
   identical to Part 1.

---

## Troubleshooting — known traps and their answers

| Symptom | Cause | Answer |
|---|---|---|
| `qemu-system-x86_64: command not found` (Windows, inside VS Code or a terminal opened earlier) | The terminal cached the old system `Path` | Add `C:\Program Files\qemu` to the system `Path`, then completely close and reopen the terminal / VS Code, and re-check `qemu-system-x86_64 --version` |
| `qnx-box` not found right after installing | The Python environment used for `pip install -e .` is not active in this terminal | Activate your Python environment (`venv` or Conda) and retry `qnx-box --help` |
| Build stops immediately: SDP not found | SDP is not in a discovered location and neither `QNX_SDP_PATH` nor `sdp.path` is set | Set `QNX_SDP_PATH` to the SDP folder, or set `sdp.path` in `qnx.yaml` (Step 1) |
| CMake generation fails mentioning Ninja | The generated build forces `-G "Ninja"` and Ninja is absent | Install Ninja; verify with `ninja --version` before building |
| Linux: build compiles, then the bundling step cannot find `ntox86_64-readelf` | SDP environment never loaded in this shell (see Part 3, note 1) | `. ~/qnx800/qnxsdp-env.sh`, then rebuild |
| Linux: "Timed out waiting for QEMU SSH", QEMU itself started fine | Pure software emulation (TCG), no hardware acceleration requested | Add `extra_qemu_args: ["-accel", "kvm"]` under `target:` in `qnx.yaml`; check `/dev/kvm` and the `kvm` group (Step 10) |
| Manual `scp`/`ssh` to the guest fails with "Corrupted MAC on input" (Windows OpenSSH) | The default `umac-128-etm` MAC conflicts with the QNX 8.0 `sshd` | For manual commands only, force `scp -o MACs=hmac-sha2-512` / `ssh -m hmac-sha2-512`. QNX-Box itself uses Paramiko and is not affected |
| "cannot execute — Permission denied" inside QNX | Binary uploaded without executable permission, or staged somewhere mounted `noexec` | QNX-Box already stages in `~/qnx-box/` and sets mode 755; if you copied a binary by hand, `chmod +x` it there. And there is no `sudo` on QNX: use `su` (password `root`) or log in as `root` |
| You ran QEMU by hand with `mkqnximage --run` and networking does not work (Windows) | The `runimage` wrapper does not set up user-mode port forwarding on Windows | Do not drive QEMU by hand for this workflow: `qnx-box run` builds the image with `mkqnximage --build` and launches QEMU with the right `hostfwd` forwarding itself |
| `qnx-agent --stats` reports denied access instead of process data | The standard QNX image locks `/proc` for non-root users (EPERM), and the agent is running as `qnxuser` | This is expected and reported honestly: the agent answers with `"proc_access":"denied"` in its JSON rather than inventing numbers. Execution telemetry from `--exec` (timing, exit code, `telemetry.json` written next to the agent binary) is unaffected |
| A later step says the VM is not running, after `qnx-box test` | `test` stops the VM when it finishes, by design | Run `qnx-box run` again to warm a fresh VM (Step 9) |
| First `run` is slow, later runs are fast | The QEMU image is generated once and cached in `~/.qnx-box/images/` | Normal. Keep the cache; only delete it if you change SDP or architecture |

---

## What just happened, under the hood

One command per stage, and each stage is a real QNX tool, not a
simulation:

1. `init` — project detection and a generated QNX 8.0 CMake toolchain
   (`.qnx-box/qnx800.toolchain.cmake`).
2. `build` — the SDP's own `qcc` cross-compiler, then an ELF inspection
   (`nto*-readelf -d`) that bundles exactly the `.so` libraries the
   binary needs.
3. `run` / `test` — a QEMU image built by the SDP's `mkqnximage`,
   cached and reused warm, with the binary deployed over SFTP/SSH
   (Paramiko) and executed on the guest; the target's exit code becomes
   the CLI's exit code.
4. `shell` / `status` / `stop` — direct control of that same warm VM:
   go inside it, inspect its state, shut it down.

## Where to go next

- `examples/02-single-file-interactive` — a single-file interactive
  program. In an interactive terminal, `qnx-box run` forwards your
  keyboard input and has no time limit, so you can use the program
  directly. Without an interactive terminal (a script or CI) the program
  receives EOF; use `qnx-box test` for its fixed self-test cases.
- `examples/03-makefile-ipc` — the same chain on a Makefile project,
  exercising QNX inter-process communication.
- `examples/04-realtime-timer` — a periodic timer whose jitter is
  measured with `ClockCycles()`; under QEMU the jitter budget is an
  emulation budget, not a hardware figure.
- `qnx-box studio` — the Web Control Studio from Part 2.
- `doc/QNX_Windows_Setup_Guide-v2.md` — the manual, under-the-tool
  version of the Windows setup (raw `qcc`, `mkqnximage`, and QEMU
  command lines) that this codelab automates.
