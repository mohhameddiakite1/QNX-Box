/* Host-test stub for <sys/syspage.h> (Linux only, never on QNX). */
#ifndef QNX_AGENT_HOST_SYS_SYSPAGE_H
#define QNX_AGENT_HOST_SYS_SYSPAGE_H

#include <stdint.h>

typedef struct {
    uint64_t cycles_per_sec;
} qtime_entry;

static qtime_entry qnx_agent_host_qtime = { 1000000000ULL };

#define SYSPAGE_ENTRY(entry) (&qnx_agent_host_qtime)

#endif
