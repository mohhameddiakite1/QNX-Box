.PHONY: all clean

CC=qcc
CFLAGS=-O2 -Wall -Wextra
TARGET=x86_64
OUT=bin/qnx-agent

all:
	mkdir -p bin
	$(CC) -Vgcc_nto$(TARGET) $(CFLAGS) src/main.c -o $(OUT)

clean:
	rm -rf bin
