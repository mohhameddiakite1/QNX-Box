/*
 * qnx-agent -- native QNX 8.0 telemetry companion for QNX-Box.
 *
 * Modes:
 *   qnx-agent --exec <binary> [args...]
 *       Run <binary> under the cycle counter: record ClockCycles()
 *       before and after, capture the exit status via waitpid(), and
 *       write telemetry.json (execution time in microseconds, exit
 *       code, command line, child pid, /proc process snapshot) next
 *       to the agent binary itself -- the directory the deployer
 *       uploads it to, where the QNX-Box core retrieves it from --
 *       plus a second copy at /tmp/qnx-box/telemetry.json.
 *       The agent exits with the wrapped program's exit code and the
 *       program's stdout/stderr flow through untouched.
 *   qnx-agent --stats
 *       Print a JSON process snapshot ({"processes":[...]}) to stdout
 *       by scanning /proc and querying each process through devctl()
 *       on its /proc/<pid>/ctl node, following the QNX cookbook
 *       pattern (DCMD_PROC_INFO, DCMD_PROC_MAPDEBUG_BASE,
 *       DCMD_PROC_TIDSTATUS).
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
#include <limits.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>

#include <sys/stat.h>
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

#define QNX_AGENT_VERSION "1.0.0"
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

/* Query one process through its /proc/<pid>/ctl node, following the
 * QNX cookbook pattern verbatim: DCMD_PROC_INFO gives the thread
 * count, DCMD_PROC_MAPDEBUG_BASE gives the executable path, and
 * DCMD_PROC_TIDSTATUS (thread 1) gives the scheduling priority.
 * (DCMD_PROC_INFO does NOT return a process name, and the devctl
 * commands are issued on the ctl node, not the as node.)
 * Returns 0 on success, -1 when the process vanished or cannot be
 * queried. */
/* Number of /proc/<pid> opens refused with EPERM/EACCES during the
 * last scan. Some images lock the per-process files down entirely
 * (procnto /proc umask); the outputs say so instead of looking like
 * an empty system. */
static int proc_open_denied;

static int proc_info_for(pid_t pid, proc_entry_t *entry)
{
    char path[64];
    procfs_info info;
    procfs_status status;
    struct {
        procfs_debuginfo info;
        char buff[PATH_MAX];
    } name;
    const char *base;
    size_t name_len;
    int fd;

    snprintf(path, sizeof path, "%s/%d/ctl", QNX_AGENT_PROC_ROOT, (int)pid);
    fd = open(path, O_RDWR);
    if (fd < 0) {
        if (errno == EPERM || errno == EACCES) {
            proc_open_denied++;
        }
        return -1;
    }
    memset(&info, 0, sizeof info);
    if (devctl(fd, DCMD_PROC_INFO, &info, sizeof info, NULL) != 0) {
        close(fd);
        return -1;
    }
    memset(&name, 0, sizeof name);
    if (devctl(fd, DCMD_PROC_MAPDEBUG_BASE, &name, sizeof name, NULL) != 0) {
        if (pid == 1) {
            strcpy(name.info.path, "(procnto)");
        } else {
            strcpy(name.info.path, "(n/a)");
        }
    }
    entry->pid = pid;
    base = strrchr(name.info.path, '/');
    base = (base != NULL) ? base + 1 : name.info.path;
    name_len = strlen(base);
    if (name_len >= sizeof entry->name) {
        name_len = sizeof entry->name - 1;
    }
    memcpy(entry->name, base, name_len);
    entry->name[name_len] = '\0';
    entry->threads = (int)info.num_threads;
    entry->priority = -1;
    memset(&status, 0, sizeof status);
    status.tid = 1;
    if (devctl(fd, DCMD_PROC_TIDSTATUS, &status, sizeof status, NULL) == 0) {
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
    fprintf(stdout, "{\"process_count\":%zu,", count);
    json_write_processes(stdout, list, count);
    if (count == 0 && proc_open_denied > 0) {
        fputs(",\"proc_access\":\"denied\"", stdout);
        fprintf(stderr,
                "qnx-agent: %d process entries exist but could not be "
                "opened (EPERM). This image locks the /proc/<pid> files "
                "for this user (procnto /proc umask); even pidin lists "
                "nothing as this user. Run as root or relax the image "
                "policy for full stats.\n",
                proc_open_denied);
    }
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

/* Write one telemetry.json document. Telemetry is best-effort: a
 * write failure is reported on stderr and never masks the wrapped
 * program's exit code. Returns 0 on success, -1 on failure. */
static int write_telemetry_json(FILE *f, const char *command,
                                const char *target, uint64_t exec_time_us,
                                int exit_code, int signal_no, uint64_t cps,
                                pid_t child,
                                const proc_entry_t *list, size_t count,
                                int have_procs)
{
    fprintf(f, "{\"exec_time_us\":%" PRIu64
               ",\"exit_code\":%d",
            exec_time_us, exit_code);
    if (signal_no > 0)
        fprintf(f, ",\"signal\":%d", signal_no);
    fputs(",\"command\":", f);
    json_write_string(f, (command != NULL) ? command : target);
    fprintf(f, ",\"pid\":%d"
               ",\"cycles_per_sec\":%" PRIu64
               ",\"timestamp\":%lld",
            (int)child, cps, (long long)time(NULL));
    if (have_procs) {
        fprintf(f, ",\"process_count\":%zu,", count);
        json_write_processes(f, list, count);
        if (count == 0 && proc_open_denied > 0) {
            fputs(",\"proc_access\":\"denied\"", f);
        }
    }
    fputs("}\n", f);
    if (fclose(f) != 0) {
        return -1;
    }
    return 0;
}

static int write_telemetry_copy(const char *path, const char *command,
                                const char *target, uint64_t exec_time_us,
                                int exit_code, int signal_no, uint64_t cps,
                                pid_t child,
                                const proc_entry_t *list, size_t count,
                                int have_procs)
{
    FILE *f = fopen(path, "w");

    if (f == NULL) {
        fprintf(stderr, "qnx-agent: cannot write %s: %s\n",
                path, strerror(errno));
        return -1;
    }
    if (write_telemetry_json(f, command, target, exec_time_us, exit_code,
                             signal_no, cps, child, list, count,
                             have_procs) != 0) {
        fprintf(stderr, "qnx-agent: cannot finish %s: %s\n",
                path, strerror(errno));
        return -1;
    }
    return 0;
}

static int run_exec(const char *agent_argv0, char *const target_argv[])
{
    const char *target = target_argv[0];
    uint64_t cps = cycles_per_second();
    uint64_t start;
    uint64_t end;
    pid_t child;
    int status = 0;
    int exit_code;
    int signal_no = 0;
    char *command;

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
        signal_no = WTERMSIG(status);
        exit_code = 128 + signal_no;
    } else {
        exit_code = 255;
    }

    command = join_command(target_argv);
    {
        proc_entry_t *list = NULL;
        size_t count = 0;
        int have_procs = (collect_processes(&list, &count) == 0);
        uint64_t exec_time_us = cycles_to_us(end - start, cps);
        int written = 0;
        char primary[PATH_MAX];
        const char *slash = strrchr(agent_argv0, '/');

        /* Primary copy: next to the agent binary itself, i.e. the
         * directory the deployer uploads it to ({remote_dir} on the
         * target), which is exactly where the core retrieves
         * telemetry.json from. The SSH session's working directory
         * is NOT that directory, so a current-directory copy alone
         * would be missed by the core. */
        if (slash != NULL) {
            size_t len = (size_t)(slash - agent_argv0);
            if (len >= sizeof primary) {
                len = sizeof primary - 1;
            }
            memcpy(primary, agent_argv0, len);
            primary[len] = '\0';
            strncat(primary, "/" TELEMETRY_FILE,
                    sizeof primary - strlen(primary) - 1);
            written += (write_telemetry_copy(primary, command, target,
                                             exec_time_us, exit_code,
                                             signal_no, cps,
                                             child, list, count,
                                             have_procs) == 0);
        } else {
            written += (write_telemetry_copy(TELEMETRY_FILE, command, target,
                                             exec_time_us, exit_code,
                                             signal_no, cps,
                                             child, list, count,
                                             have_procs) == 0);
        }
        /* Secondary copy: the design-doc path. */
        mkdir("/tmp/qnx-box", 0755);
        written += (write_telemetry_copy("/tmp/qnx-box/" TELEMETRY_FILE,
                                         command, target, exec_time_us,
                                         exit_code, signal_no, cps, child,
                                         list, count,
                                         have_procs) == 0);
        if (written == 0) {
            fprintf(stderr, "qnx-agent: warning: telemetry.json could not "
                            "be written anywhere; the wrapped program still "
                            "ran normally\n");
        }
        free(list);
    }
    free(command);
    return exit_code;
}

/* ------------------------------------------------------------------ */
/* --probe: diagnostic for the /proc scan. For the agent's own pid and */
/* for pid 1, try each candidate route (ctl O_RDONLY, ctl O_RDWR, as   */
/* O_RDONLY) and print the errno of every open() and devctl() so the  */
/* failing call is identified instead of guessed.                     */
/* ------------------------------------------------------------------ */

static void probe_try(pid_t pid, const char *leaf, int mode,
                      const char *mode_name)
{
    char path[64];
    procfs_info info;
    struct {
        procfs_debuginfo info;
        char buff[PATH_MAX];
    } name;
    int fd;
    int rc;

    snprintf(path, sizeof path, "%s/%d/%s", QNX_AGENT_PROC_ROOT,
             (int)pid, leaf);
    errno = 0;
    fd = open(path, mode);
    if (fd < 0) {
        printf("probe: open %s %s -> FAIL errno=%d (%s)\n", path,
               mode_name, errno, strerror(errno));
        return;
    }
    printf("probe: open %s %s -> OK\n", path, mode_name);
    memset(&info, 0, sizeof info);
    rc = devctl(fd, DCMD_PROC_INFO, &info, sizeof info, NULL);
    printf("probe:   DCMD_PROC_INFO -> rc=%d (%s) num_threads=%d\n", rc,
           strerror(rc), (rc == 0) ? (int)info.num_threads : -1);
    memset(&name, 0, sizeof name);
    rc = devctl(fd, DCMD_PROC_MAPDEBUG_BASE, &name, sizeof name, NULL);
    printf("probe:   DCMD_PROC_MAPDEBUG_BASE -> rc=%d (%s) path=%s\n",
           rc, strerror(rc), (rc == 0) ? name.info.path : "(none)");
    close(fd);
}

static int run_probe(void)
{
    DIR *dir;
    struct dirent *de;
    int numeric = 0;

    dir = opendir(QNX_AGENT_PROC_ROOT);
    if (dir == NULL) {
        printf("probe: opendir %s -> FAIL errno=%d (%s)\n",
               QNX_AGENT_PROC_ROOT, errno, strerror(errno));
        return 1;
    }
    while ((de = readdir(dir)) != NULL) {
        if (isdigit((unsigned char)de->d_name[0])) {
            numeric++;
        }
    }
    closedir(dir);
    printf("probe: readdir %s -> %d numeric entries\n",
           QNX_AGENT_PROC_ROOT, numeric);
    printf("probe: own pid=%d uid=%d euid=%d\n", (int)getpid(),
           (int)getuid(), (int)geteuid());
    probe_try(getpid(), "ctl", O_RDONLY, "O_RDONLY");
    probe_try(getpid(), "ctl", O_RDWR, "O_RDWR");
    probe_try(getpid(), "as", O_RDONLY, "O_RDONLY");
    probe_try(1, "ctl", O_RDONLY, "O_RDONLY");
    probe_try(1, "ctl", O_RDWR, "O_RDWR");
    probe_try(1, "as", O_RDONLY, "O_RDONLY");
    return 0;
}

/* ------------------------------------------------------------------ */

int main(int argc, char **argv)
{
    if (argc >= 2 && strcmp(argv[1], "--stats") == 0) {
        return run_stats();
    }

    if (argc >= 2 && strcmp(argv[1], "--probe") == 0) {
        return run_probe();
    }

    if (argc >= 3 && strcmp(argv[1], "--exec") == 0) {
        return run_exec(argv[0], &argv[2]);
    }

    if (argc >= 2 &&
        (strcmp(argv[1], "--help") == 0 || strcmp(argv[1], "-h") == 0)) {
        printf("qnx-agent %s -- QNX-Box telemetry companion\n",
               QNX_AGENT_VERSION);
        fprintf(stdout, "usage: qnx-agent --exec <binary> [args...] | --stats\n");
        return 0;
    }
    if (argc >= 2 && strcmp(argv[1], "--version") == 0) {
        printf("qnx-agent %s\n", QNX_AGENT_VERSION);
        return 0;
    }
    fprintf(stderr, "usage: qnx-agent --exec <binary> [args...] | --stats\n");
    return 2;
}
