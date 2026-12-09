# 04 - Realtime Timer (CMake, ClockCycles jitter)

A periodic `CLOCK_REALTIME` timer fires a pulse every 10 ms into a QNX
channel. Each wake-up is measured with `ClockCycles()` against the
syspage `cycles_per_sec`, producing per-period jitter in microseconds.

```sh
qnx-box init
qnx-box build       # artifact .qnx-box/build/realtime-timer
qnx-box run         # 300 periods, prints avg/worst jitter
qnx-box test --ci   # 200 periods, exits 0 only if worst jitter <= 100 ms (emulation budget)
```

The 100 ms budget is an **emulation budget**, not a real-time claim.
Measured on the real setup (QNX 8.0 under QEMU on a Windows host,
2026-12-09): worst jitter 23 to 79 ms, dominated by the host scheduler.
The `--test` therefore gates on the measurement pipeline working end to
end. On real QNX hardware tighten `BUDGET_US` in `main.c` (100 us is a
sane start) and the same `--test` becomes a genuine regression gate.
