/*
 * 02-single-file-interactive -- interactive QNX command-line calculator.
 *
 * Single translation unit ON PURPOSE: with no CMakeLists.txt and no
 * Makefile in the folder, "qnx-box init" detects a "single-file" project
 * and generates a direct qcc build command for main.c.
 *
 * Normal mode : read-eval-print loop on stdin via fgets(). Type an
 *               expression such as "2 + 3", "help", or "quit".
 * Test mode   : "./app --test" feeds a fixed table of expressions to the
 *               same evaluator used by the interactive loop and exits 0
 *               only if every case behaves as expected. This is the
 *               non-interactive CI path: "qnx-box run" deploys over SSH
 *               without stdin, so the interactive loop would block on
 *               fgets(); CI verification goes through "qnx-box test".
 *
 * Libc only ON PURPOSE: the generated single-file build links no libm,
 * and QNX's libc does not provide fmod()/fabs() (link error verified on
 * QNX 8.0, 2026-12-09). The modulo and the absolute value below are
 * therefore computed by hand.
 */
#include <ctype.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

typedef enum {
    EVAL_OK,
    EVAL_QUIT,
    EVAL_EMPTY,
    EVAL_ERROR
} eval_status;

static const char *skip_space(const char *p)
{
    while (isspace((unsigned char)*p)) {
        p++;
    }
    return p;
}

/*
 * Evaluate one input line: "<number> <op> <number>" with op in + - * / %.
 * On EVAL_OK, *result holds the value. On EVAL_ERROR, err describes why.
 */
static eval_status eval_line(const char *line, double *result,
                             char *err, size_t err_len)
{
    const char *p = skip_space(line);
    char *end = NULL;
    double lhs, rhs;
    char op;

    if (*p == '\0') {
        return EVAL_EMPTY;
    }
    if (strncmp(p, "quit", 4) == 0 && skip_space(p + 4)[0] == '\0') {
        return EVAL_QUIT;
    }
    if (strncmp(p, "exit", 4) == 0 && skip_space(p + 4)[0] == '\0') {
        return EVAL_QUIT;
    }

    lhs = strtod(p, &end);
    if (end == p) {
        snprintf(err, err_len, "expected a number");
        return EVAL_ERROR;
    }
    p = skip_space(end);
    op = *p;
    if (op != '+' && op != '-' && op != '*' && op != '/' && op != '%') {
        snprintf(err, err_len, "expected one of + - * / %%");
        return EVAL_ERROR;
    }
    p = skip_space(p + 1);
    rhs = strtod(p, &end);
    if (end == p) {
        snprintf(err, err_len, "expected a second number");
        return EVAL_ERROR;
    }
    if (skip_space(end)[0] != '\0') {
        snprintf(err, err_len, "unexpected trailing characters");
        return EVAL_ERROR;
    }

    switch (op) {
    case '+':
        *result = lhs + rhs;
        break;
    case '-':
        *result = lhs - rhs;
        break;
    case '*':
        *result = lhs * rhs;
        break;
    case '/':
        if (rhs == 0.0) {
            snprintf(err, err_len, "division by zero");
            return EVAL_ERROR;
        }
        *result = lhs / rhs;
        break;
    default: /* '%' */
        if (rhs == 0.0) {
            snprintf(err, err_len, "modulo by zero");
            return EVAL_ERROR;
        }
        /* fmod() without libm: truncate the quotient toward zero. */
        *result = lhs - rhs * (double)(long long)(lhs / rhs);
        break;
    }
    return EVAL_OK;
}

struct test_case {
    const char *input;
    eval_status want_status;
    double want_value; /* only checked when want_status == EVAL_OK */
};

static int run_tests(void)
{
    static const struct test_case cases[] = {
        { "2 + 3",        EVAL_OK,    5.0  },
        { "10 - 4",       EVAL_OK,    6.0  },
        { "6 * 7",        EVAL_OK,    42.0 },
        { "20 / 4",       EVAL_OK,    5.0  },
        { "7 % 3",        EVAL_OK,    1.0  },
        { "-5 + 5",       EVAL_OK,    0.0  },
        { "3.5 * 2",      EVAL_OK,    7.0  },
        { "  8   /   2  ", EVAL_OK,   4.0  },
        { "1 / 0",        EVAL_ERROR, 0.0  },
        { "5 % 0",        EVAL_ERROR, 0.0  },
        { "hello",        EVAL_ERROR, 0.0  },
        { "2 +",          EVAL_ERROR, 0.0  },
        { "2 + 3 junk",   EVAL_ERROR, 0.0  },
        { "",             EVAL_EMPTY, 0.0  },
        { "quit",         EVAL_QUIT,  0.0  },
        { "exit",         EVAL_QUIT,  0.0  },
    };
    const size_t count = sizeof(cases) / sizeof(cases[0]);
    size_t i;
    int failures = 0;

    printf("calculator self-test (%zu cases)\n", count);
    for (i = 0; i < count; i++) {
        double value = 0.0;
        char err[64] = "";
        eval_status got = eval_line(cases[i].input, &value, err, sizeof(err));
        int ok = (got == cases[i].want_status);
        if (ok && got == EVAL_OK) {
            double diff = value - cases[i].want_value;
            if (diff < 0.0) {
                diff = -diff;
            }
            ok = diff < 1e-9;
        }
        printf("  [%s] \"%s\"\n", ok ? "PASS" : "FAIL", cases[i].input);
        if (!ok) {
            failures++;
        }
    }
    printf("%s\n", failures == 0 ? "SELF-TEST OK" : "SELF-TEST FAILED");
    return failures == 0 ? 0 : 1;
}

static void print_help(void)
{
    printf("Type an expression: <number> <op> <number>, op is + - * / %%\n");
    printf("Commands: help, quit\n");
}

int main(int argc, char **argv)
{
    char line[256];

    if (argc > 1 && strcmp(argv[1], "--test") == 0) {
        return run_tests();
    }

    printf("QNX calculator. Type 'help' or 'quit'.\n");
    for (;;) {
        double value = 0.0;
        char err[64] = "";
        eval_status status;

        printf("calc> ");
        fflush(stdout);
        if (fgets(line, sizeof(line), stdin) == NULL) {
            /* EOF (stdin closed): leave cleanly instead of spinning. */
            printf("\n");
            break;
        }
        if (strcmp(line, "help\n") == 0 || strcmp(line, "help") == 0) {
            print_help();
            continue;
        }
        status = eval_line(line, &value, err, sizeof(err));
        if (status == EVAL_QUIT) {
            break;
        }
        if (status == EVAL_EMPTY) {
            continue;
        }
        if (status == EVAL_ERROR) {
            printf("error: %s\n", err);
            continue;
        }
        printf("= %g\n", value);
    }
    return 0;
}
