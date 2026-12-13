/*
 * 03-makefile-ipc -- QNX microkernel message passing (classic Makefile).
 *
 * One process, two threads, real QNX IPC:
 *   server thread : MsgReceive() on a ChannelCreate() channel, verifies
 *                   each request's checksum, MsgReply()s with the sum.
 *   client (main) : ConnectAttach() + MsgSend(), verifies every reply
 *                   (sequence, echoed checksum, exact sum).
 *
 * Normal mode : 5 demonstration round-trips, printed one per line.
 * Test mode   : "./03-makefile-ipc --test" runs 64 round-trips with
 *               deterministic pseudo-random payloads and exits 0 only if
 *               every reply is bit-exact. This is the integrity check
 *               "qnx-box test --ci" relies on.
 */
#include <errno.h>
#include <pthread.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/neutrino.h>
#include <unistd.h>

#define KIND_REQUEST 1u
#define KIND_STOP    2u
#define DATA_COUNT   4

struct ipc_request {
    uint32_t kind;
    uint32_t seq;
    int32_t  data[DATA_COUNT];
    uint32_t check;
};

struct ipc_reply {
    uint32_t seq;
    int32_t  sum;
    uint32_t check;
};

/* Order-sensitive mix so a corrupted or reordered payload is detected. */
static uint32_t payload_check(uint32_t seq, const int32_t data[DATA_COUNT])
{
    uint32_t c = seq + 0x9E3779B9u;
    int i;

    for (i = 0; i < DATA_COUNT; i++) {
        c ^= (uint32_t)data[i] + (c << 6) + (c >> 2);
    }
    return c;
}

struct server_ctx {
    int chid;
    int handled;
    int rejected;
};

static void *server_main(void *arg)
{
    struct server_ctx *ctx = (struct server_ctx *)arg;

    for (;;) {
        struct ipc_request req;
        struct ipc_reply rep;
        int rcvid = MsgReceive(ctx->chid, &req, sizeof(req), NULL);

        if (rcvid == -1) {
            if (errno == EINTR) {
                continue;
            }
            break;
        }
        if (rcvid == 0) {
            continue; /* a pulse, none are expected here */
        }
        if (req.kind == KIND_STOP) {
            MsgReply(rcvid, 0, NULL, 0);
            break;
        }
        memset(&rep, 0, sizeof(rep));
        rep.seq = req.seq;
        if (req.kind != KIND_REQUEST ||
            req.check != payload_check(req.seq, req.data)) {
            ctx->rejected++;
            MsgReply(rcvid, 1, &rep, sizeof(rep));
            continue;
        }
        rep.sum = req.data[0] + req.data[1] + req.data[2] + req.data[3];
        rep.check = req.check;
        ctx->handled++;
        MsgReply(rcvid, 0, &rep, sizeof(rep));
    }
    return NULL;
}

/* One verified round-trip. Returns 0 on success, negative on mismatch. */
static int round_trip(int coid, uint32_t seq, const int32_t data[DATA_COUNT])
{
    struct ipc_request req;
    struct ipc_reply rep;
    int32_t expected;
    int status;

    memset(&req, 0, sizeof(req));
    memset(&rep, 0, sizeof(rep));
    req.kind = KIND_REQUEST;
    req.seq = seq;
    memcpy(req.data, data, sizeof(req.data));
    req.check = payload_check(seq, data);

    status = MsgSend(coid, &req, sizeof(req), &rep, sizeof(rep));
    if (status != 0) {
        return -1; /* transport error or server rejected the request */
    }
    if (rep.seq != seq) {
        return -2;
    }
    if (rep.check != req.check) {
        return -3;
    }
    expected = data[0] + data[1] + data[2] + data[3];
    if (rep.sum != expected) {
        return -4;
    }
    return 0;
}

static void send_stop(int coid)
{
    struct ipc_request req;

    memset(&req, 0, sizeof(req));
    req.kind = KIND_STOP;
    MsgSend(coid, &req, sizeof(req), NULL, 0);
}

/* Deterministic pseudo-random source so --test is reproducible. */
static uint32_t rng_state = 0x12345678u;

static int32_t next_value(void)
{
    rng_state = rng_state * 1664525u + 1013904223u;
    return (int32_t)(rng_state >> 8) - 0x800000;
}

int main(int argc, char **argv)
{
    const int test_mode = (argc > 1 && strcmp(argv[1], "--test") == 0);
    const int rounds = test_mode ? 64 : 5;
    struct server_ctx ctx;
    pthread_t server;
    int chid, coid, i, failures = 0;

    chid = ChannelCreate(0);
    if (chid == -1) {
        perror("ChannelCreate");
        return 1;
    }
    ctx.chid = chid;
    ctx.handled = 0;
    ctx.rejected = 0;
    /* Attach before spawning the server so every error path can clean up
     * through the normal stop message. */
    coid = ConnectAttach(0, getpid(), chid, _NTO_SIDE_CHANNEL, 0);
    if (coid == -1) {
        perror("ConnectAttach");
        ChannelDestroy(chid);
        return 1;
    }
    if (pthread_create(&server, NULL, server_main, &ctx) != 0) {
        fprintf(stderr, "pthread_create failed\n");
        ConnectDetach(coid);
        ChannelDestroy(chid);
        return 1;
    }

    printf("ipc-demo: %s, %d round-trips\n",
           test_mode ? "self-test" : "demo", rounds);
    for (i = 0; i < rounds; i++) {
        int32_t data[DATA_COUNT];
        int j, rc;

        for (j = 0; j < DATA_COUNT; j++) {
            data[j] = test_mode ? next_value() : (int32_t)(i * 10 + j);
        }
        rc = round_trip(coid, (uint32_t)i, data);
        if (rc != 0) {
            printf("  [FAIL] round-trip %d returned %d\n", i, rc);
            failures++;
        } else if (!test_mode) {
            printf("  seq %d: %d + %d + %d + %d = %d (check ok)\n", i,
                   data[0], data[1], data[2], data[3],
                   data[0] + data[1] + data[2] + data[3]);
        }
    }

    send_stop(coid);
    pthread_join(server, NULL);
    ConnectDetach(coid);
    ChannelDestroy(chid);

    if (ctx.rejected != 0) {
        printf("  [FAIL] server rejected %d request(s)\n", ctx.rejected);
        failures++;
    }
    if (test_mode) {
        printf("%s (%d round-trips verified)\n",
               failures == 0 ? "SELF-TEST OK" : "SELF-TEST FAILED", rounds);
    }
    return failures == 0 ? 0 : 1;
}
