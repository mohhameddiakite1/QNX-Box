# 01 - Hello QNX (CMake, smoke test)

CMake application that prints the QNX 8.0 system information (`uname`).

Run this example **first**: it proves the whole chain works (SDP found,
cross-compilation with qcc, QEMU boot, SSH deploy) before the other
examples add their own complexity.

```sh
qnx-box init        # detects CMake, generates qnx.yaml
qnx-box build       # cross-compiles to .qnx-box/build/hello-qnx
qnx-box run         # prints sysname/nodename/release/version/machine
qnx-box test        # runs "./hello-qnx --test" headless, then stops QEMU
```

`--test` mode validates the uname fields (and, on the real target, that
`sysname` is exactly `QNX`) and returns 0 only if every check passes.
