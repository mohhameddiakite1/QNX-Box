/* Host-test stub for the QNX devctl() calls (Linux only, never on QNX).
 *
 * main.c opens <QNX_AGENT_PROC_ROOT>/<pid>/ctl; the test script
 * creates that fake tree with one empty "ctl" file per live pid.
 * devctl() resolves the pid from the open file's path
 * (/proc/self/fd/<fd>) and answers from the real Linux /proc:
 *   DCMD_PROC_INFO          -> num_threads from /proc/<pid>/stat
 *   DCMD_PROC_MAPDEBUG_BASE -> exe path from /proc/<pid>/exe
 *   DCMD_PROC_TIDSTATUS     -> priority from /proc/<pid>/stat
 */

#define _POSIX_C_SOURCE 200809L

#include <errno.h>
#include <limits.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

#include <devctl.h>
#include <sys/procfs.h>

static int fake_pid_from_fd(int fd, pid_t *pid_out)
{
    char link_path[64];
    char target[PATH_MAX];
    ssize_t n;
    char *slash;
    char *end;

    snprintf(link_path, sizeof link_path, "/proc/self/fd/%d", fd);
    n = readlink(link_path, target, sizeof target - 1);
    if (n < 0)
        return -1;
    target[n] = '\0';
    /* target is "<root>/<pid>/ctl" */
    slash = strrchr(target, '/');
    if (slash == NULL)
        return -1;
    *slash = '\0';
    slash = strrchr(target, '/');
    if (slash == NULL)
        return -1;
    *pid_out = (pid_t)strtol(slash + 1, &end, 10);
    if (end == slash + 1 || *end != '\0' || *pid_out <= 0)
        return -1;
    return 0;
}

/* Read /proc/<pid>/stat, return priority (field 18) and num_threads
 * (field 20). The comm field may contain spaces and parens, so the
 * fields after it are counted from the LAST ')'. */
static int linux_stat_fields(pid_t pid, long *priority_out,
                             long *num_threads_out)
{
    char path[64];
    char buf[1024];
    FILE *f;
    char *after_comm;
    char *save = NULL;
    char *tok;
    int index = 0;

    snprintf(path, sizeof path, "/proc/%d/stat", (int)pid);
    f = fopen(path, "r");
    if (f == NULL)
        return -1;
    if (fgets(buf, (int)sizeof buf, f) == NULL) {
        fclose(f);
        return -1;
    }
    fclose(f);
    after_comm = strrchr(buf, ')');
    if (after_comm == NULL)
        return -1;
    after_comm += 2; /* skip ") " */
    /* Token 1 here is field 3 (state); priority is field 18 -> token
     * 16, num_threads is field 20 -> token 18. */
    while ((tok = strtok_r(index == 0 ? after_comm : NULL, " ", &save)) != NULL) {
        index++;
        if (index == 16)
            *priority_out = strtol(tok, NULL, 10);
        if (index == 18) {
            *num_threads_out = strtol(tok, NULL, 10);
            return 0;
        }
    }
    return -1;
}

int devctl(int fd, int dcmd, void *dev_data_ptr, size_t n_bytes,
           void *dev_info_ptr)
{
    pid_t pid;
    (void)n_bytes;
    (void)dev_info_ptr;

    if (fake_pid_from_fd(fd, &pid) != 0) {
        errno = ENOENT;
        return -1;
    }

    if (dcmd == DCMD_PROC_INFO) {
        procfs_info *info = (procfs_info *)dev_data_ptr;
        long priority = 0;
        long num_threads = 0;

        if (linux_stat_fields(pid, &priority, &num_threads) != 0) {
            errno = ESRCH;
            return -1;
        }
        info->pid = pid;
        info->num_threads = (pid_t)num_threads;
        return EOK;
    }

    if (dcmd == DCMD_PROC_MAPDEBUG_BASE) {
        procfs_debuginfo *info = (procfs_debuginfo *)dev_data_ptr;
        char path[64];
        ssize_t n;

        snprintf(path, sizeof path, "/proc/%d/exe", (int)pid);
        n = readlink(path, info->path, sizeof info->path - 1);
        if (n < 0) {
            snprintf(info->path, sizeof info->path, "(n/a)");
            return EOK;
        }
        info->path[n] = '\0';
        return EOK;
    }

    if (dcmd == DCMD_PROC_TIDSTATUS) {
        procfs_status *status = (procfs_status *)dev_data_ptr;
        long priority = 0;
        long num_threads = 0;

        if (status->tid != 1) {
            errno = EINVAL;
            return -1;
        }
        if (linux_stat_fields(pid, &priority, &num_threads) != 0) {
            errno = ESRCH;
            return -1;
        }
        status->priority = (uint8_t)priority;
        return EOK;
    }

    errno = EINVAL;
    return -1;
}
