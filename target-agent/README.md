# qnx-agent — QNX-Box telemetry companion

Native QNX 8.0 C program (C11, libc only, no libm). The agent runs on
QNX; only the optional host-side logic test below requires Linux.

## Modes

```
qnx-agent --exec <binary> [args...]
qnx-agent --stats
qnx-agent --help | --version
```

**`--exec`** runs `<binary>` under the cycle counter: `ClockCycles()`
before/after, exit status via `waitpid()`, then writes
`telemetry.json`. The wrapped program's stdout/stderr flow through
untouched, and the agent exits with the program's exit code (127 if
`execvp` fails, 128+signal if it is killed by a signal; the signal
number is recorded in the JSON when that happens).

`telemetry.json` (example):

```json
{"exec_time_us": 384, "exit_code": 0, "command": "/tmp/qnx-box/app --test",
 "pid": 4105, "cycles_per_sec": 2992000000, "timestamp": 1796864592,
 "process_count": 18,
 "processes": [{"pid": 4105, "name": "app", "threads": 1, "priority": 10}]}
```

It is written in two places, best-effort (a write failure warns on
stderr and never masks the wrapped exit code):

1. **Next to the agent binary** — the directory the deployer uploads
   it to (`~/qnx-box/` on the target), which is exactly where the core
   (`qnx_box/core/orchestrator.py`) retrieves `telemetry.json` from.
   The SSH session's working directory is the user's home, not that
   directory, so a current-directory copy alone would be missed.
2. `/tmp/qnx-box/telemetry.json` (the path in the design doc).

**`--stats`** prints a live `/proc` snapshot as JSON on stdout:

```json
{"process_count": 18, "processes": [{"pid": 4105, "name": "app", "threads": 1, "priority": 10}]}
```

## How /proc is read (QNX cookbook pattern, verbatim)

For each numeric entry in `/proc`, open `/proc/<pid>/ctl` and issue:

- `DCMD_PROC_INFO` → `procfs_info.num_threads` (thread count)
- `DCMD_PROC_MAPDEBUG_BASE` → `procfs_debuginfo.path` (executable
  path; basename is reported as `name`)
- `DCMD_PROC_TIDSTATUS` with `tid = 1` → `procfs_status.priority`

Note: `DCMD_PROC_INFO` does **not** return a process name, and the
devctl commands go on the `ctl` node, not the `as` node. Processes
that vanish mid-scan are skipped silently.

## Build (on the Legion, SDP loaded)

```powershell
cd C:\Users\vally\heretic-lab\QNX-Box\target-agent
make            # qcc -Vgcc_ntox86_64 -> bin/qnx-agent
make aarch64    # qcc -Vgcc_ntoaarch64le -> bin/qnx-agent-aarch64le
```

The core uses a matching binary from `target-agent/bin/` when available.
If it is missing on Windows, QNX-Box builds the agent from this checkout's
`src/main.c` with the matching QNX `qcc` target and caches it under the
project's `.qnx-box/target-agent/<architecture>/`. Automatic agent builds are
not implemented on Linux/macOS; those hosts can use a matching prebuilt agent.
If the agent is unavailable, the application still runs directly and the
CLI/Studio explains why telemetry is unavailable. The selected binary is
uploaded to `~/qnx-box/` with chmod 755.

## Optional host logic test (Linux only)

```sh
make host-test   # or: sh tests/host/run-tests.sh
```

This is a Linux-only test harness, not a Linux requirement for the agent.
It builds `src/main.c` against stub QNX headers in `tests/host/include`
(`ClockCycles()` backed by `CLOCK_MONOTONIC_RAW`, `devctl()` answered
from the real Linux `/proc` through a fake tree) and checks: usage,
`--exec` exit codes 0/1/127, real timing (sleep 0.25 s), child stdout
passthrough, signal reporting (128+15 with `"signal": 15`), both
telemetry copies, and `--stats` naming a live process.

## Windows-hosted QNX verification

```powershell
qcc -Vgcc_ntox86_64 -O2 -Wall -Wextra src\main.c -o bin\qnx-agent
qcc -Vgcc_ntoaarch64le -O2 -Wall -Wextra src\main.c -o bin\qnx-agent-aarch64le
```

Both architecture builds succeeded on Windows with QNX SDP 8.0. The
x86_64 and aarch64le agents were automatically built, deployed, and exercised
on their matching QNX/QEMU targets through `qnx-box run` and `qnx-box test`.
Both target runs returned application output and timing telemetry, and both
tests propagated exit code 0.

The current QEMU image lists `/proc` entries but denies opening even the
agent's own `/proc/<pid>/ctl` and `/proc/<pid>/as` nodes with `EPERM` (agent
uid/euid 1000). Consequently, run telemetry reports
`"proc_access":"denied"` and `--stats` returns an empty process list with that
marker. The cached image configuration sets `OPT_SECURE_PROCFS='yes'`, which
is consistent with this access restriction. Timing and wrapped execution
work. Changing QNX `/proc` permissions is a separate image-policy decision
and has not been done.

The Linux host logic test is separate from target integration. Linux build, run,
and test are verified end to end on Ubuntu 24.04. Automatic agent source builds
are supported on Windows and macOS only, so Linux needs a matching prebuilt
agent for timing telemetry.
