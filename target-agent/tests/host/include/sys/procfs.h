/* Host-test stub for <sys/procfs.h> (Linux only, never on QNX).
 * Only the fields and commands main.c actually uses are declared;
 * the values of the DCMD_* constants are arbitrary but distinct. */
#ifndef QNX_AGENT_HOST_SYS_PROCFS_H
#define QNX_AGENT_HOST_SYS_PROCFS_H

#include <stdint.h>
#include <sys/types.h>

#define DCMD_PROC_INFO 1
#define DCMD_PROC_MAPDEBUG_BASE 2
#define DCMD_PROC_TIDSTATUS 3

typedef struct {
    pid_t pid;
    pid_t num_threads;
} procfs_info;

typedef struct {
    char path[4096];
} procfs_debuginfo;

typedef struct {
    pid_t tid;
    uint8_t priority;
} procfs_status;

#endif
