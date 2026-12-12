/* Host-test stub for <devctl.h> (Linux only, never on QNX). */
#ifndef QNX_AGENT_HOST_DEVCTL_H
#define QNX_AGENT_HOST_DEVCTL_H

#include <stddef.h>

#ifndef EOK
#define EOK 0
#endif

int devctl(int fd, int dcmd, void *dev_data_ptr, size_t n_bytes,
           void *dev_info_ptr);

#endif
