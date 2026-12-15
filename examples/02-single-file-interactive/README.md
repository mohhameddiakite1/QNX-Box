# 02 - Single-File Interactive (no build system)

A QNX command-line calculator in **one** `main.c`: no `CMakeLists.txt`,
no `Makefile`. `qnx-box init` detects the "single-file" system and
generates `qcc -Vgcc_ntox86_64 main.c -o .qnx-box/build/app`. QNX-Box
updates this generated command in `qnx.yaml` to match `target.arch` when
building and reports the change. Stop a running VM before changing settings.

```sh
qnx-box init
qnx-box build
qnx-box test        # non-interactive verification, then stops QEMU
```

Run `qnx-box run` in an interactive terminal to use the calculator (type
`2 + 3`, `help`, or `quit`). Without an interactive terminal, the program
receives EOF and exits. Use `qnx-box test` to run the fixed self-test cases.

The code deliberately uses **libc only**: the generated single-file
build does not link libm, and on QNX `fmod()`/`fabs()` are not in libc
(verified link error on QNX 8.0). Both are computed by hand in `main.c`.
