/* Host-test stub for <sys/neutrino.h> (Linux only, never on QNX).
 * ClockCycles() is backed by CLOCK_MONOTONIC_RAW in nanoseconds, so
 * cycles_per_sec is 1e9 (see sys/syspage.h). */
#ifndef QNX_AGENT_HOST_SYS_NEUTRINO_H
#define QNX_AGENT_HOST_SYS_NEUTRINO_H

#include <stdint.h>
#include <time.h>

static inline uint64_t ClockCycles(void)
{
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC_RAW, &ts);
    return (uint64_t)ts.tv_sec * 1000000000ULL + (uint64_t)ts.tv_nsec;
}

#endif
