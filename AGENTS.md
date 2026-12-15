# AGENTS.md — QNX-Box Engineering Guide

## What & Why
**QNX-Box** is a cross-platform CLI runner and local Flask Web Control Studio for building, bundling `.so` dependencies, deploying to QEMU, profiling (`ClockCycles()` + `/proc`), and CI-testing QNX Neutrino RTOS 8.0 applications across Windows, Linux, and macOS.

## Tech Stack & Hard Rules
- **Python Environment:** Python 3.11+ (3.13 recommended) using standard `venv`/`conda` and `requirements.txt` (`pip install -r requirements.txt`). **Do NOT use `uv` or `pyproject.toml`.**
- **Project Commands:** Use the contributor's active Python environment, such as `.venv` or Conda. The `qnx-box-env` Conda environment is specific to the existing Windows setup and is not required elsewhere.
- **CLI Installation:** Install this repository in editable mode with `python -m pip install -e .` from the workspace root. Use `qnx-box` from any directory while that environment is active; keep `setup.py` and `requirements.txt` instead of adding `pyproject.toml` or `uv` tooling.
- **Web Framework:** Use **Flask** (`qnx_box/server.py`) with Server-Sent Events (`/api/logs/stream`). **Do NOT use FastAPI.**
- **SSH/SFTP:** Use `paramiko` (and keep `bcrypt==4.0.1; sys_platform == "darwin" and platform_machine == "x86_64"` in `requirements.txt`).
- **Target C Code:** Standard C11 compiled with QNX `qcc` (`-Vgcc_ntox86_64` or `-Vgcc_ntoaarch64le`).

## Component Boundaries
- `setup.py` & `qnx_box/core/`: Editable-installable `qnx-box` console entrypoint, `qnx.yaml` config/SDP discovery, Windows/Linux/macOS-Docker compilers, `nto*-readelf` `.so` bundler, QEMU VM lifecycle, SFTP/SSH deployer, and GitHub Actions YAML generator.
- `qnx_box/server.py` & `studio-ui/`: Flask REST/SSE server and browser control panel (HTML/CSS/JS).
- `target-agent/`: Native QNX 8.0 C telemetry companion (`qnx-agent`) using `ClockCycles()` and `/proc` `DCMD_PROC_INFO`.
- `examples/`: Standalone QNX 8.0 sample workloads (`01-hello-qnx`, `02-ipc-demo`, `03-realtime-timer`).

## Agent Behavior & Verification (Use `verify` Skill)
- **Outline First:** Briefly list the files you plan to create or modify before making multi-file edits.
- **Preserve Working Code:** Do not delete or rewrite unrelated working features when fixing a bug.
- **Run Verification Checks:** Use the `verify` skill after code changes to confirm files compile, import cleanly, and pass functional checks before finishing.

## Verified QNX 8.0 Windows Environment
- **Windows Prerequisites:** QNX SDP 8.0 is installed and licensed at `C:\Users\Utilisateur\qnx806`; QEMU is installed and the setup is verified as documented in `doc/QNX_Windows_Setup_Guide-v2.md`.

## Verified QNX 8.0 Windows Commands & Quirks
- **Load SDP 8.0 (PowerShell):**
  `cmd.exe /c "`"C:\Users\Utilisateur\qnx806\qnxsdp-env.bat`" & set" | ForEach-Object { if ($_ -match "^([^=]+)=(.*)$") { [System.Environment]::SetEnvironmentVariable($matches[1], $matches[2], "Process") } }`
- **Compile:** `qcc -Vgcc_ntox86_64 <src.c> -o <output_elf>`
- **Build QEMU Image (once):** `mkqnximage --type=qemu --arch=x86_64 --ssh-ident=none --sshd-pregen=yes --noprompt --build`
- **Boot QEMU (never use `mkqnximage --run` on Windows):**
  `qemu-system-x86_64 -smp 2 -cpu max -m 1G -drive file=output/disk-qemu.vmdk,if=ide,id=drv0 -kernel output/ifs.bin -nographic -serial mon:stdio -netdev user,id=net0,hostfwd=tcp::2222-:22 -device virtio-net-pci,netdev=net0`
- **Deploy Rules:** Always stage target binaries in `~/qnx-box/` (avoid `/tmp` `noexec`) and set executable permissions (`chmod +x` / `sftp.chmod(..., 0o755)`). CLI `scp`/`ssh` on Windows requires `-o MACs=hmac-sha2-512` / `-m hmac-sha2-512`.
- **Never run "Create QNX Project" at the repository root**—keep QNX C files strictly inside `target-agent/` and `examples/`.

## Detailed Docs
- Architecture & API contract: `docs/QNX-Box_Technical_Design-v2.md`
- High-level Overview: `docs/QNX-Box_High_Level_Overview`
- Windows QNX/QEMU setup: `doc/QNX_Windows_Setup_Guide-v2.md`
- Task split: `docs/QNX-Box_Roadmap-v2.md`
