/*
 * qnx-agent -- native QNX 8.0 telemetry companion for QNX-Box.
 *
 * Modes:
 *   qnx-agent --exec <binary> [args...]
 *       Run <binary> under the cycle counter: record ClockCycles()
 *       before and after, capture the exit status via waitpid(), and
 *       write telemetry.json (execution time in microseconds, exit
 *       code, command line, child pid, /proc process snapshot) into
 *       the current directory, where the QNX-Box core retrieves it.
 *       The agent exits with the wrapped program's exit code and the
 *       program's stdout/stderr flow through untouched.
 *   qnx-agent --stats
 *       Print a JSON process snapshot ({"processes":[...]}) to stdout
 *       by scanning /proc and querying each process through
 *       devctl(DCMD_PROC_INFO) on its /proc/<pid>/as node.
 *
 * The QNX-specific calls (ClockCycles, SYSPAGE_ENTRY, devctl and the
 * procfs structures) are isolated in the small helpers below; the
 * rest is plain POSIX C11, libc only (no libm).
 */

#include <ctype.h>
#include <dirent.h>
#include <errno.h>
#include <fcntl.h>
#include <inttypes.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>

#include <sys/types.h>
#include <sys/wait.h>

#include <devctl.h>
#include <sys/neutrino.h>
#include <sys/procfs.h>
#include <sys/syspage.h>

/* Root of the procfs tree scanned by --stats and the telemetry
 * snapshot. Overridable at build time for off-target testing. */
#ifndef QNX_AGENT_PROC_ROOT
#define QNX_AGENT_PROC_ROOT "/proc"
#endif

#define TELEMETRY_FILE "telemetry.json"

/* ------------------------------------------------------------------ */
/* QNX cycle counter (isolated)                                        */
/* ------------------------------------------------------------------ */

static uint64_t cycles_now(void)
{
    return ClockCycles();
}

static uint64_t cycles_per_second(void)
{
    return SYSPAGE_ENTRY(qtime)->cycles_per_sec;
}

/* Convert a cycle delta to microseconds with integer math only:
 * exact, and no intermediate overflow for realistic cycle rates. */
static uint64_t cycles_to_us(uint64_t delta, uint64_t cps)
{
    if (cps == 0) {
        return 0;
    }
    return (delta / cps) * UINT64_C(1000000)
         + ((delta % cps) * UINT64_C(1000000)) / cps;
}

/* ------------------------------------------------------------------ */
/* /proc process snapshot (isolated QNX devctl access)                 */
/* ------------------------------------------------------------------ */

typedef struct {
    pid_t pid;
    char name[128];
    int threads;  /* -1 when unknown */
    int priority; /* scheduling priority of thread 1, -1 when unknown */
} proc_entry_t;

/* Query one process through its /proc/<pid>/as node. Returns 0 on
 * success, -1 when the process vanished or cannot be queried. */
static int proc_info_for(pid_t pid, proc_entry_t *entry)
{
    char path[64];
    procfs_info info;
    procfs_status status;
    size_t name_len;
    int fd;

    snprintf(path, sizeof path, "%s/%d/as", QNX_AGENT_PROC_ROOT, (int)pid);
    fd = open(path, O_RDONLY);
    if (fd < 0) {
        return -1;
    }
    memset(&info, 0, sizeof info);
    if (devctl(fd, DCMD_PROC_INFO, &info, sizeof info, NULL) != 0) {
        close(fd);
        return -1;
    }
    entry->pid = pid;
    name_len = strnlen(info.name, sizeof info.name);
    if (name_len >= sizeof entry->name) {
        name_len = sizeof entry->name - 1;
    }
    memcpy(entry->name, info.name, name_len);
    entry->name[name_len] = '\0';
    entry->threads = (int)info.num_threads;
    entry->priority = -1;
    memset(&status, 0, sizeof status);
    status.tid = 1;
    if (devctl(fd, DCMD_PROC_STATUS, &status, sizeof status, NULL) == 0) {
        entry->priority = (int)status.priority;
    }
    close(fd);
    return 0;
}

static int cmp_pid(const void *a, const void *b)
{
    pid_t pa = ((const proc_entry_t *)a)->pid;
    pid_t pb = ((const proc_entry_t *)b)->pid;

    return (pa > pb) - (pa < pb);
}

/* Collect one entry per live process, sorted by pid. Returns 0 on
 * success (the count may be 0), -1 when the procfs root cannot be
 * opened. Processes that disappear mid-scan are skipped. */
static int collect_processes(proc_entry_t **out, size_t *out_count)
{
    DIR *dir;
    struct dirent *de;
    proc_entry_t *list = NULL;
    size_t count = 0;
    size_t cap = 0;

    *out = NULL;
    *out_count = 0;
    dir = opendir(QNX_AGENT_PROC_ROOT);
    if (dir == NULL) {
        return -1;
    }
    while ((de = readdir(dir)) != NULL) {
        proc_entry_t entry;
        char *end = NULL;
        long pid;

        if (!isdigit((unsigned char)de->d_name[0])) {
            continue;
        }
        errno = 0;
        pid = strtol(de->d_name, &end, 10);
        if (errno != 0 || end == de->d_name || *end != '\0' || pid <= 0) {
            continue;
        }
        if (proc_info_for((pid_t)pid, &entry) != 0) {
            continue; /* process exited mid-scan */
        }
        if (count == cap) {
            size_t new_cap = (cap == 0) ? 32 : cap * 2;
            proc_entry_t *grown = realloc(list, new_cap * sizeof *grown);

            if (grown == NULL) {
                free(list);
                closedir(dir);
                return -1;
            }
            list = grown;
            cap = new_cap;
        }
        list[count++] = entry;
    }
    closedir(dir);
    if (count > 1) {
        qsort(list, count, sizeof *list, cmp_pid);
    }
    *out = list;
    *out_count = count;
    return 0;
}

/* ------------------------------------------------------------------ */
/* Minimal JSON writing (libc only)                                    */
/* ------------------------------------------------------------------ */

static void json_write_string(FILE *f, const char *s)
{
    const unsigned char *p = (const unsigned char *)s;

    fputc('"', f);
    for (; *p != '\0'; p++) {
        switch (*p) {
        case '"':
            fputs("\\\"", f);
            break;
        case '\\':
            fputs("\\\\", f);
            break;
        case '\n':
            fputs("\\n", f);
            break;
        case '\r':
            fputs("\\r", f);
            break;
        case '\t':
            fputs("\\t", f);
            break;
        default:
            if (*p < 0x20) {
                fprintf(f, "\\u%04x", *p);
            } else {
                fputc(*p, f);
            }
            break;
        }
    }
    fputc('"', f);
}

/* Writes the "processes":[...] fragment shared by both modes. */
static void json_write_processes(FILE *f, const proc_entry_t *list,
                                 size_t count)
{
    size_t i;

    fputs("\"processes\":[", f);
    for (i = 0; i < count; i++) {
        if (i > 0) {
            fputc(',', f);
        }
        fprintf(f, "{\"pid\":%d,\"name\":", (int)list[i].pid);
        json_write_string(f, list[i].name);
        fprintf(f, ",\"threads\":%d,\"priority\":%d}",
                list[i].threads, list[i].priority);
    }
    fputc(']', f);
}

/* ------------------------------------------------------------------ */
/* --stats                                                             */
/* ------------------------------------------------------------------ */

static int run_stats(void)
{
    proc_entry_t *list = NULL;
    size_t count = 0;

    if (collect_processes(&list, &count) != 0) {
        fprintf(stderr, "qnx-agent: cannot scan %s: %s\n",
                QNX_AGENT_PROC_ROOT, strerror(errno));
        return 2;
    }
    fputc('{', stdout);
    json_write_processes(stdout, list, count);
    fputs("}\n", stdout);
    free(list);
    return 0;
}

/* ------------------------------------------------------------------ */
/* --exec                                                              */
/* ------------------------------------------------------------------ */

static char *join_command(char *const args[])
{
    size_t len = 0;
    size_t i;
    char *buf;
    char *p;

    for (i = 0; args[i] != NULL; i++) {
        len += strlen(args[i]) + 1;
    }
    buf = malloc(len + 1);
    if (buf == NULL) {
        return NULL;
    }
    p = buf;
    for (i = 0; args[i] != NULL; i++) {
        size_t n = strlen(args[i]);

        if (i > 0) {
            *p++ = ' ';
        }
        memcpy(p, args[i], n);
        p += n;
    }
    *p = '\0';
    return buf;
}

static int run_exec(char *const target_argv[])
{
    const char *target = target_argv[0];
    uint64_t cps = cycles_per_second();
    uint64_t start;
    uint64_t end;
    pid_t child;
    int status = 0;
    int exit_code;
    char *command;
    FILE *f;

    start = cycles_now();
    child = fork();
    if (child < 0) {
        fprintf(stderr, "qnx-agent: fork failed: %s\n", strerror(errno));
        return 2;
    }
    if (child == 0) {
        execvp(target, target_argv);
        fprintf(stderr, "qnx-agent: cannot exec %s: %s\n",
                target, strerror(errno));
        _exit(127);
    }
    while (waitpid(child, &status, 0) < 0) {
        if (errno != EINTR) {
            fprintf(stderr, "qnx-agent: waitpid failed: %s\n",
                    strerror(errno));
            return 2;
        }
    }
    end = cycles_now();

    if (WIFEXITED(status)) {
        exit_code = WEXITSTATUS(status);
    } else if (WIFSIGNALED(status)) {
        exit_code = 128 + WTERMSIG(status);
    } else {
        exit_code = 255;
    }

    command = join_command(target_argv);
    f = fopen(TELEMETRY_FILE, "w");
    if (f == NULL) {
        /* Telemetry is best-effort: never mask the wrapped exit code. */
        fprintf(stderr, "qnx-agent: cannot write %s: %s\n",
                TELEMETRY_FILE, strerror(errno));
    } else {
        proc_entry_t *list = NULL;
        size_t count = 0;
        int have_procs = (collect_processes(&list, &count) == 0);

        fprintf(f, "{\"exec_time_us\":%" PRIu64
                   ",\"exit_code\":%d"
                   ",\"command\":",
                cycles_to_us(end - start, cps), exit_code);
        json_write_string(f, (command != NULL) ? command : target);
        fprintf(f, ",\"pid\":%d"
                   ",\"cycles_per_sec\":%" PRIu64
                   ",\"timestamp\":%lld",
                (int)child, cps, (long long)time(NULL));
        if (have_procs) {
            fprintf(f, ",\"process_count\":%zu,", count);
            json_write_processes(f, list, count);
        }
        fputs("}\n", f);
        fclose(f);
        free(list);
    }
    free(command);
    return exit_code;
}

/* ------------------------------------------------------------------ */

int main(int argc, char **argv)
{
    if (argc >= 2 && strcmp(argv[1], "--stats") == 0) {
        return run_stats();
    }

    if (argc >= 3 && strcmp(argv[1], "--exec") == 0) {
        return run_exec(&argv[2]);
    }

    fprintf(stderr, "usage: qnx-agent --exec <binary> [args...] | --stats\n");
    return 2;
}
