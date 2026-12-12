# 03-makefile-ipc -- classic Makefile build.
#
# QNX-Box contract (from qnx_box/core/config.py init_project): for a
# Makefile project, "qnx-box build" runs plain `make` (after the SDP
# environment is loaded) and expects the artifact at
# .qnx-box/build/<project-directory-name>. TARGET therefore follows the
# folder name, and qnx-box itself creates .qnx-box/build/ before running
# make, so no mkdir is needed (or wanted: the build runs under cmd.exe).

TARGET  := $(notdir $(CURDIR))
OUTDIR  := .qnx-box/build
CC      := qcc
CFLAGS  := -Vgcc_ntox86_64 -Wall -O2

all: $(OUTDIR)/$(TARGET)

$(OUTDIR)/$(TARGET): main.c
	$(CC) $(CFLAGS) -o $@ main.c

clean:
	-$(RM) $(OUTDIR)/$(TARGET)

.PHONY: all clean
