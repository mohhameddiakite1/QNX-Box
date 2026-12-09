/*
 * 04-realtime-timer -- QNX periodic timer jitter measurement (CMake).
 *
 * A CLOCK_REALTIME timer delivers a pulse every PERIOD_MS through a QNX
 * channel (SIGEV_PULSE_INIT / timer_create / MsgReceivePulse). Each wake
 * is timestamped with the hardware counter ClockCycles() and compared
 * against the ideal period read from the syspage (cycles_per_sec), which
 * gives the scheduling jitter in microseconds.
 *
 * Normal mode : 300 periods (about 3 s), prints average and worst jitter.
 * Test mode   : "./realtime-timer --test" takes 200 samples and exits 0
 *               only if the worst-case jitter stays within BUDGET_US.
 *               The budget is an EMULATION budget, measured on the real
 *               setup (QNX 8.0 under QEMU on a Windows host, 2026-12-09):
 *               worst jitter observed there was 23 to 79 ms, because the
 *               host scheduler, not QNX, dominates. BUDGET_US is set to
 *               100 ms so the smoke test gates on the measurement pipeline
 *               working, not on the host. On real QNX hardware, tighten it
 *               (100 us is a sane starting point) and the same test
 *               becomes a genuine regression gate.
 */
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <sys/neutrino.h>
#include <sys/syspage.h>
#include <time.h>

#define PERIOD_NS    10000000L /* 10 ms */
#define RUN_SAMPLES  300
#define TEST_SAMPLES 200
#define BUDGET_US    100000.0 /* emulation budget, see header comment */

static int run_timer(int samples, int test_mode)
{
    uint64_t cycles_per_sec = SYSPAGE_ENTRY(qtime)->cycles_per_sec;
    uint64_t period_cycles;
    uint64_t prev = 0;
    double worst_us = 0.0;
    double total_us = 0.0;
    int chid, coid, i, counted = 0;
    struct sigevent event;
    struct itimerspec timer_spec;
    timer_t timer_id;
    struct _pulse pulse;

    if (cycles_per_sec == 0) {
        fprintf(stderr, "syspage cycles_per_sec is 0\n");
        return 1;
    }
    period_cycles = (uint64_t)PERIOD_NS * cycles_per_sec / 1000000000ULL;

    chid = ChannelCreate(0);
    if (chid == -1) {
        perror("ChannelCreate");
        return 1;
    }
    coid = ConnectAttach(0, 0, chid, _NTO_SIDE_CHANNEL, 0);
    if (coid == -1) {
        perror("ConnectAttach");
        ChannelDestroy(chid);
        return 1;
    }

    SIGEV_PULSE_INIT(&event, coid, SIGEV_PULSE_PRIO_INHERIT,
                     _PULSE_CODE_MINAVAIL, 0);
    if (timer_create(CLOCK_REALTIME, &event, &timer_id) == -1) {
        perror("timer_create");
        ConnectDetach(coid);
        ChannelDestroy(chid);
        return 1;
    }
    memset(&timer_spec, 0, sizeof(timer_spec));
    timer_spec.it_value.tv_nsec = PERIOD_NS;
    timer_spec.it_interval.tv_nsec = PERIOD_NS;
    if (timer_settime(timer_id, 0, &timer_spec, NULL) == -1) {
        perror("timer_settime");
        timer_delete(timer_id);
        ConnectDetach(coid);
        ChannelDestroy(chid);
        return 1;
    }

    /* samples + 1 pulses: the first wake only arms the reference point,
     * so the start-up transient is never counted as jitter. */
    for (i = 0; i < samples + 1; i++) {
        uint64_t now, delta;

        if (MsgReceivePulse(chid, &pulse, sizeof(pulse), NULL) == -1) {
            perror("MsgReceivePulse");
            timer_delete(timer_id);
            ConnectDetach(coid);
            ChannelDestroy(chid);
            return 1;
        }
        now = ClockCycles();
        if (prev != 0) {
            double jitter_us;

            delta = now - prev;
            if (delta >= period_cycles) {
                jitter_us = (double)(delta - period_cycles) * 1e6 /
                            (double)cycles_per_sec;
            } else {
                jitter_us = (double)(period_cycles - delta) * 1e6 /
                            (double)cycles_per_sec;
            }
            if (jitter_us > worst_us) {
                worst_us = jitter_us;
            }
            total_us += jitter_us;
            counted++;
        }
        prev = now;
    }

    timer_delete(timer_id);
    ConnectDetach(coid);
    ChannelDestroy(chid);

    printf("realtime-timer: period %.1f ms, %d samples, "
           "avg jitter %.1f us, worst jitter %.1f us\n",
           PERIOD_NS / 1e6, counted,
           counted ? total_us / counted : 0.0, worst_us);
    if (test_mode) {
        int ok = worst_us <= BUDGET_US;

        printf("  [%s] worst jitter within %.0f us budget\n",
               ok ? "PASS" : "FAIL", BUDGET_US);
        printf("%s\n", ok ? "SELF-TEST OK" : "SELF-TEST FAILED");
        return ok ? 0 : 1;
    }
    return 0;
}

int main(int argc, char **argv)
{
    if (argc > 1 && strcmp(argv[1], "--test") == 0) {
        return run_timer(TEST_SAMPLES, 1);
    }
    return run_timer(RUN_SAMPLES, 0);
}
