# QNX 8.0 Windows Setup, QEMU & SSH Quick-Reference Guide

This guide documents the exact, verified workflow for installing QNX SDP 8.0 and QEMU on Windows, cross-compiling C code, building a QNX 8.0 QEMU VM image, and deploying/running binaries over SSH without hitting common Windows/QEMU pitfalls.

---

## 1. Prerequisites & Installation (Windows 10/11)

1. **Install QNX SDP 8.0:**
   * Register for a free **QNX Everywhere** license, download **QNX Software Center**, and install **QNX Software Development Platform 8.0**.
   * *Default install location:* `C:\Users\<username>\qnx806` *(or `C:\qnx800`)*.
2. **Install QEMU:**
   * Open PowerShell or Command Prompt and run:
     ```bat
     winget install SoftwareFreedomConservancy.QEMU
     ```
3. **Add QEMU to Windows System PATH:**
   * Press **Windows Key** -> search **"Edit the system environment variables"** -> **Environment Variables...** -> under **System variables**, edit **`Path`** -> click **New** -> add:
     ```text
     C:\Program Files\qemu
     ```
   * **Important:** Completely close and reopen VS Code (or your terminal) so the updated `PATH` takes effect.
   * Verify with:
     ```bat
     qemu-system-x86_64 --version
     ```

---

## 2. Step-by-Step: Compile, Build VM, Boot & Run

### Step 1: Load the QNX SDP 8.0 Environment

* **In PowerShell (recommended for VS Code default terminal):**
  ```powershell
  cmd.exe /c "`"C:\Users\<username>\qnx806\qnxsdp-env.bat`" & set" | ForEach-Object {
    if ($_ -match "^([^=]+)=(.*)$") {
      [System.Environment]::SetEnvironmentVariable($matches[1], $matches[2], "Process")
    }
  }
  ```

* **In Command Prompt (`cmd.exe`):**
  ```bat
  C:\Users\<username>\qnx806\qnxsdp-env.bat
  ```

Verify the compiler works:
```bat
qcc -V
```

### Step 2: Cross-Compile a C Program for QNX 8.0 (`x86_64`)
```bat
qcc -Vgcc_ntox86_64 examples\01-hello-qnx\main.c -o hello_qnx
```
* `-Vgcc_ntox86_64`: Targets 64-bit x86 QNX Neutrino RTOS (`aarch64le` uses `-Vgcc_ntoaarch64le`).
* `-o hello_qnx`: Outputs a QNX ELF binary (no `.exe` extension).

### Step 3: Build a QNX 8.0 QEMU Disk Image (One-Time Setup)
Create an empty working directory for the VM image and run `mkqnximage`:
```bat
mkdir tmp\qnx-vm
cd tmp\qnx-vm
mkqnximage --type=qemu --arch=x86_64 --ssh-ident=none --sshd-pregen=yes --noprompt --build
```
* `--type=qemu --arch=x86_64`: Builds a 64-bit x86 virtual machine image (`output/ifs.bin` + `output/disk-qemu.vmdk`).
* `--sshd-pregen=yes`: Pre-generates SSH host keys during image creation so SSH is immediately available on boot.
* `--ssh-ident=none --noprompt`: Skips interactive prompts for automated/headless setup.

### Step 4: Boot QNX 8.0 in QEMU with SSH Port Forwarding
Inside `tmp\qnx-vm`, launch QEMU directly with user-mode networking forwarding host port `2222` to guest SSH port `22`:
```bat
qemu-system-x86_64 -smp 2 -cpu max -m 1G -drive file=output/disk-qemu.vmdk,if=ide,id=drv0 -kernel output/ifs.bin -nographic -serial mon:stdio -netdev user,id=net0,hostfwd=tcp::2222-:22 -device virtio-net-pci,netdev=net0
```
* `-smp 2 -cpu max -m 1G`: Allocates 2 virtual CPU cores (with full host CPU features) and 1 GB of RAM to the VM.
* `-drive file=output/disk-qemu.vmdk,if=ide,id=drv0`: Attaches the generated QNX virtual hard disk via a standard IDE interface.
* `-kernel output/ifs.bin`: Boots the QNX 8.0 Image File System (microkernel + startup drivers) directly.
* `-nographic -serial mon:stdio`: Runs QEMU headlessly without a GUI window and routes the QNX serial console directly to your terminal.
* `-netdev user,id=net0,hostfwd=tcp::2222-:22 -device virtio-net-pci,netdev=net0`: Creates a user-mode virtual network adapter (`vtnet0`) and forwards local host port `2222` to guest SSH port `22`.
* Wait ~3–5 seconds until you see `QNX localhost 8.0.0` (`#`).
* **To stop QEMU cleanly:** Press **`Ctrl + A`**, release both keys, then press **`X`**.


### Step 5: Copy & Execute Your Binary Inside QNX (Second Terminal)
Open a second terminal at the `QNX-Box` project root and run:
```bat
scp -o MACs=hmac-sha2-512 -P 2222 hello_qnx qnxuser@localhost:/tmp/
ssh -m hmac-sha2-512 -p 2222 qnxuser@localhost "chmod +x /tmp/hello_qnx && /tmp/hello_qnx"
```
* **Default QNX credentials:** Username `qnxuser`, Password `qnxuser` (or `root` / `root`).

---

## 3. Managing a QNX-Box VM from the CLI

Install QNX-Box in the active Python environment (`python -m pip install -e .`
from the repository root). Run project commands from a directory containing
`qnx.yaml`:

```powershell
qnx-box run       # Build, deploy, and run; the VM stays running afterward
qnx-box status    # Show VM status, PID, SSH port, architecture, uptime, and idle time
qnx-box shell     # Open an interactive SSH shell for QNX diagnostics
qnx-box stop      # Stop the tracked VM and clear its saved state
qnx-box test      # Run test_cmd, then stop the VM
```

`qnx-box status` and `qnx-box stop` also work outside the project directory.
`qnx-box shell` requires an interactive terminal. Use `exit` or Ctrl+C to leave
the shell; Ctrl+C closes the SSH session without stopping QEMU. Interactive
`qnx-box run` forwards terminal input and leaves QEMU running after the
application exits.

The idle watchdog warns and stops a background VM after 20 minutes without
activity by default. Configure `target.idle_timeout_min` in `qnx.yaml`, or set
it to `0` to disable the watchdog. Interactive runs and tests have no
wall-clock timeout by default. `run.test_timeout_sec` can set an optional hard
test limit; `run.timeout_sec` applies to non-interactive `run`.

---

## 4. Troubleshooting & Known Windows/QEMU Quirks

| Issue | Root Cause | Solution |
| :--- | :--- | :--- |
| **`qemu-system-x86_64: command not found` in VS Code** | VS Code caches the system `PATH` captured when it first opened. | Completely close all VS Code windows (or run **Developer: Reload Window**) and open a new terminal. |
| **`Networking not supported` when running `mkqnximage --run`** | QNX's `runimage` wrapper script does not configure user-mode port forwarding on Windows. | Build with `mkqnximage --build` once, then run `qemu-system-x86_64` directly with `-netdev user,id=net0,hostfwd=tcp::2222-:22 -device virtio-net-pci,netdev=net0`. |
| **`Corrupted MAC on input` during `scp` / `ssh`** | Windows OpenSSH's default `umac-128-etm` MAC algorithm conflicts with QNX 8.0 `sshd`. | Pass `-o MACs=hmac-sha2-512` to `scp` and `-m hmac-sha2-512` to `ssh` (Python `paramiko` uses `hmac-sha2` automatically). |
| **`cannot execute - Permission denied` inside QNX** | Binaries compiled on Windows lack Unix executable (`+x`) permissions when uploaded via `scp`. | Run `chmod +x /tmp/<binary>` (or `sftp.chmod(..., 0o755)` in Python) before executing, and prefer `~/qnx-box/` if `/tmp` is mounted `noexec`. |
| **`sudo: cannot execute - No such file or directory`** | QNX Neutrino does not include `sudo`. | Use `su` to switch to `root` (password `root`) or log in as `root@localhost`. |
