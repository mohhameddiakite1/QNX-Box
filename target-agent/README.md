# qnx-agent — QNX-Box telemetry companion

Native QNX 8.0 C program (C11, libc only, no libm). YK's piece of the
QNX-Box roadmap: the Studio, the examples, and this agent.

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
make aarch64    # qcc -Vgcc_ntoaarch64le -> bin/qnx-agent-aarch64le (compile-only)
```

The core finds the agent at `target-agent/bin/qnx-agent` (searched
from the project dir, its parent, then its grand-parent) and uploads
it to `~/qnx-box/` on the target with chmod 755.

## Host test (Linux only, never on a target)

```sh
make host-test   # or: sh tests/host/run-tests.sh
```

Builds `src/main.c` against stub QNX headers in `tests/host/include`
(`ClockCycles()` backed by `CLOCK_MONOTONIC_RAW`, `devctl()` answered
from the real Linux `/proc` through a fake tree) and checks: usage,
`--exec` exit codes 0/1/127, real timing (sleep 0.25 s), child stdout
passthrough, signal reporting (128+15 with `"signal": 15`), both
telemetry copies, and `--stats` naming a live process. The first real
qcc compile happens on the Legion; if a `<sys/procfs.h>` field name
differs in the SDP 8.0 headers, the fix is localized in
`proc_info_for()` in `src/main.c`.

## Legion verification (first real check)

```powershell
cd C:\Users\vally\heretic-lab\QNX-Box\target-agent
make
```

Then, inside QEMU (same staging as the core: `~/qnx-box/`, chmod 755):

```sh
./qnx-agent --stats
./qnx-agent --exec /bin/true; cat telemetry.json
./qnx-agent --exec /bin/false; echo $?
```

Expected: `--stats` lists the real QNX processes (procnto, sshd, …);
`telemetry.json` shows `exit_code` 0 with a real `cycles_per_sec`;
the `false` run propagates exit code 1. Integrated check: run
`qnx-box run` on example 01 with `target-agent/bin/qnx-agent`
present — the result must contain a non-null `telemetry` dict.

## Known gap (core side, not this agent)

As of `origin/main`, `qnx_box/core/deployer.py::execute()` runs the
remote binary directly and never wraps it with `qnx-agent --exec`,
even though it uploads the agent and `orchestrator.py` retrieves
`{remote_dir}/telemetry.json` afterwards. Until the core wraps the
command (design doc §5.2: `LD_LIBRARY_PATH={remote_dir}/lib
{remote_dir}/qnx-agent --exec {remote_dir}/{binary} {args}`), no
telemetry is produced on a `qnx-box run`. That one-line wiring is
Diakite's core code; this agent is ready for it as-is.
