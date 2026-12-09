/*
 * 01-hello-qnx -- QNX 8.0 system information sample (CMake).
 *
 * Normal mode : print the target's uname(2) information. This is the
 *               smoke test that proves QNX itself boots and runs a
 *               freshly cross-compiled binary.
 * Test mode   : "qnx-box test" runs "./hello-qnx --test" on the target;
 *               the program validates its own uname data and exits 0 on
 *               success, 1 on failure. The CLI propagates that code.
 */
#include <stdio.h>
#include <string.h>
#include <sys/utsname.h>

static int check(const char *label, int ok)
{
    printf("  [%s] %s\n", ok ? "PASS" : "FAIL", label);
    return ok ? 0 : 1;
}

static int run_tests(void)
{
    struct utsname uts;
    int failures = 0;

    printf("hello-qnx self-test\n");
    if (uname(&uts) != 0) {
        printf("  [FAIL] uname() returned an error\n");
        return 1;
    }
    failures += check("sysname is non-empty", uts.sysname[0] != '\0');
    failures += check("release is non-empty", uts.release[0] != '\0');
    failures += check("version is non-empty", uts.version[0] != '\0');
    failures += check("machine is non-empty", uts.machine[0] != '\0');
    failures += check("nodename is non-empty", uts.nodename[0] != '\0');
#ifdef __QNXNTO__
    /* Only meaningful on the real target: the host build skips this. */
    failures += check("sysname is \"QNX\"", strcmp(uts.sysname, "QNX") == 0);
#endif
    printf("%s\n", failures == 0 ? "SELF-TEST OK" : "SELF-TEST FAILED");
    return failures == 0 ? 0 : 1;
}

int main(int argc, char **argv)
{
    struct utsname uts;

    if (argc > 1 && strcmp(argv[1], "--test") == 0) {
        return run_tests();
    }

    if (uname(&uts) != 0) {
        perror("uname");
        return 1;
    }
    printf("Hello from QNX 8.0\n");
    printf("  sysname : %s\n", uts.sysname);
    printf("  nodename: %s\n", uts.nodename);
    printf("  release : %s\n", uts.release);
    printf("  version : %s\n", uts.version);
    printf("  machine : %s\n", uts.machine);
    return 0;
}
