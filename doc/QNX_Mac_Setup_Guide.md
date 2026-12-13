# QNX SDP 8.0 on macOS (Docker + QEMU) — Command Reference

A concise workflow for compiling QNX 8.0 binaries inside a Linux Docker container, booting QNX natively on macOS with QEMU, and deploying over SSH.

---

## 1. Build Code & Image (Inside Docker Container)

Run in your mounted project workspace (`/workspace`).

### Compile a C/C++ Binary
```bash
qcc -Vgcc_ntox86_64 main.c -o app
```
* **`-Vgcc_ntox86_64`**: Targets 64-bit x86 QNX (`ntox86_64`). Use `-Vgcc_ntoaarch64le` for 64-bit ARM.
* **`-o app`**: Output binary name.

### Generate a Bootable QEMU Image
```bash
mkqnximage --type=qemu --arch=x86_64 --build
```
* **`--type=qemu`**: Configures bootloader, drivers, and networking for QEMU.
* **`--arch=x86_64`**: Sets target architecture (`aarch64le` for ARM64).
* **`--build`**: Outputs `ifs.bin` and `disk-qemu` into `output/` without launching QEMU inside Docker.

---

## 2. Boot QNX VM (Host macOS Terminal #1)

Run from the generated `output/` directory on macOS:

```bash
qemu-system-x86_64 \
  -smp 2 \
  -cpu max \
  -m 1G \
  -drive file=disk-qemu,format=raw,if=ide,id=drv0 \
  -kernel ifs.bin \
  -nographic \
  -serial mon:stdio \
  -netdev user,id=net0,hostfwd=tcp::2222-:22 \
  -device virtio-net-pci,netdev=net0
```
* **`-smp 2` / `-m 1G`**: Allocates 2 virtual CPU cores and 1 GB RAM.
* **`-cpu max`**: Enables modern x86_64 CPU instructions required by QNX 8.0 (`procnto-smp-instr`) to avoid hanging at boot.
* **`-drive file=disk-qemu,format=raw,if=ide,id=drv0`**: Attaches the raw disk image as an IDE drive.
* **`-kernel ifs.bin`**: Boots the QNX Image File System directly.
* **`-nographic` / `-serial mon:stdio`**: Routes serial console and QEMU monitor to your terminal (`Ctrl + A` then `X` to exit).
* **`-netdev user,id=net0,hostfwd=tcp::2222-:22`**: Forwards host port `2222` to guest SSH port `22`.
* **`-device virtio-net-pci,netdev=net0`**: Attaches a VirtIO network adapter recognized by QNX.

---

## 3. Deploy & Run Binary (Host macOS Terminal #2)

Run while the QNX VM is active:

```bash
# Copy binary to QNX target (uppercase -P for scp)
scp -P 2222 ./app root@localhost:/tmp/

# Execute binary on QNX target (lowercase -p for ssh)
ssh -p 2222 root@localhost "/tmp/app"
```

---

## 4. Docker Image Maintenance (Host macOS)

```bash
# Build or update base container image (only when Dockerfile changes)
docker build -t qnx800-dev:latest /path/to/dockerfile-dir
```