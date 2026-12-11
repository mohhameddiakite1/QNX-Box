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
`help`, `quit`). Note: `qnx-box run` deploys over SSH **without stdin**,
so the interactive loop would wait on `fgets()` until `run.timeout_sec`
expires. That is expected for this example; automated verification goes
through `qnx-box test`, whose `--test` mode feeds a fixed case table to
the same evaluator as the interactive loop.

The code deliberately uses **libc only**: the generated single-file
build does not link libm, and on QNX `fmod()`/`fabs()` are not in libc
(verified link error on QNX 8.0). Both are computed by hand in `main.c`.
