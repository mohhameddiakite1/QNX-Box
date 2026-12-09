# 04 - Realtime Timer (CMake, ClockCycles jitter)

A periodic `CLOCK_REALTIME` timer fires a pulse every 10 ms into a QNX
channel. Each wake-up is measured with `ClockCycles()` against the
syspage `cycles_per_sec`, producing per-period jitter in microseconds.

```sh
qnx-box init
qnx-box build       # artifact .qnx-box/build/realtime-timer
qnx-box run         # 300 periods, prints avg/worst jitter
qnx-box test --ci   # 200 periods, exits 0 only if worst jitter <= 2000 us
```

The 2000 us budget is a **QEMU smoke budget**, not a real-time claim:
QEMU on a desktop host cannot hold hard deadlines. On real QNX hardware
tighten `BUDGET_US` in `main.c` (100 us is a sane start) and the same
`--test` becomes a genuine regression gate.
