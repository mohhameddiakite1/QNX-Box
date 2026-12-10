.PHONY: all clean aarch64 host-test

CC=qcc
CFLAGS=-O2 -Wall -Wextra
TARGET=x86_64
OUT=bin/qnx-agent

all:
	mkdir -p bin
	$(CC) -Vgcc_nto$(TARGET) $(CFLAGS) src/main.c -o $(OUT)

# ARM64 binary (compile-only on our x86_64 QEMU; the orchestrator
# only looks for bin/qnx-agent, so this file is opt-in).
aarch64:
	mkdir -p bin
	$(CC) -Vgcc_ntoaarch64le $(CFLAGS) src/main.c -o bin/qnx-agent-aarch64le

# Linux logic test with stub QNX headers (never on a QNX target).
host-test:
	sh tests/host/run-tests.sh

clean:
	rm -rf bin
