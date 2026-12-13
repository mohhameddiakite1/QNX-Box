# 02 - Single-File Interactive (no build system)

A QNX command-line calculator in **one** `main.c`: no `CMakeLists.txt`,
no `Makefile`. `qnx-box init` detects the "single-file" system and
generates `qcc -Vgcc_ntox86_64 main.c -o .qnx-box/build/app`.

```sh
qnx-box init
qnx-box build
qnx-box test        # non-interactive verification, then stops QEMU
```

Interactive use needs a real terminal on the target (type `2 + 3`,
`help`, `quit`). `qnx-box run` executes without forwarding stdin and closes
the remote input stream, so this program sees EOF and exits. Use the Studio
**Shell** control to interact with the deployed program manually, or use
`qnx-box test` to run the fixed self-test case table.

The code deliberately uses **libc only**: the generated single-file
build does not link libm, and on QNX `fmod()`/`fabs()` are not in libc
(verified link error on QNX 8.0). Both are computed by hand in `main.c`.
