# 03 - Makefile IPC (QNX message passing)

Classic `Makefile` project demonstrating the QNX microkernel IPC core:
`ChannelCreate()` / `ConnectAttach()` / `MsgSend()` / `MsgReceive()` /
`MsgReply()`. A server thread sums each request's payload and replies;
the client verifies every reply (sequence, echoed checksum, exact sum).

```sh
qnx-box init        # detects Makefile, generates qnx.yaml
qnx-box build       # runs `make`, artifact .qnx-box/build/03-makefile-ipc
qnx-box run         # 5 demonstration round-trips
qnx-box test        # 64 round-trips, exits 0 only if bit-exact; stops QEMU
```

Contract note: for Makefile projects QNX-Box expects the artifact at
`.qnx-box/build/<folder-name>`, so the Makefile derives `TARGET` from
the directory name. Do not rename the folder without expecting the
artifact name (and `run.cmd`) to follow it.
