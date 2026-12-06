#include <stdio.h>
#include <string.h>

int main(int argc, char **argv)
{
    if (argc >= 2 && strcmp(argv[1], "--stats") == 0) {
        printf("{\"processes\":[]}\n");
        return 0;
    }

    if (argc >= 3 && strcmp(argv[1], "--exec") == 0) {
        fprintf(stderr, "qnx-agent --exec is not implemented\n");
        return 2;
    }

    fprintf(stderr, "usage: qnx-agent --exec <binary> [args...] | --stats\n");
    return 2;
}
