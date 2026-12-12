#!/bin/sh
# Host smoke test for qnx-agent (Linux only, never on a QNX target).
# Builds src/main.c against the stub QNX headers in tests/host/include
# and exercises --exec / --stats against the real Linux /proc, through
# a fake proc tree (/tmp/fakeproc/<pid>/ctl, one file per live pid).
# Usage: sh tests/host/run-tests.sh   (or: make host-test)
set -eu

cd "$(dirname "$0")/../.."

BUILD_DIR=$(mktemp -d)
SLEEP_PID=""
cleanup() {
    if [ -n "$SLEEP_PID" ]; then
        kill "$SLEEP_PID" 2>/dev/null || true
    fi
    rm -rf "$BUILD_DIR" /tmp/fakeproc /tmp/qnx-box
}
trap cleanup EXIT INT TERM

CC=${CC:-gcc}
"$CC" -std=c11 -Wall -Wextra -Werror -D_POSIX_C_SOURCE=200809L \
    -DQNX_AGENT_PROC_ROOT='"/tmp/fakeproc"' \
    -Itests/host/include src/main.c tests/host/stub_qnx.c \
    -o "$BUILD_DIR/qnx-agent"
echo "build OK: $BUILD_DIR/qnx-agent"

# Fake proc tree: pid 1, this script, and a live sleep process.
rm -rf /tmp/fakeproc /tmp/qnx-box
for pid in 1 $$; do
    mkdir -p "/tmp/fakeproc/$pid"
    : > "/tmp/fakeproc/$pid/ctl"
done
sleep 30 &
SLEEP_PID=$!
trap cleanup EXIT INT TERM
mkdir -p "/tmp/fakeproc/$SLEEP_PID"
: > "/tmp/fakeproc/$SLEEP_PID/ctl"

AGENT="$BUILD_DIR/qnx-agent"
fail() { echo "FAIL: $1"; exit 1; }

# --help / --version / invalid usage
"$AGENT" --help >/dev/null || fail "--help"
"$AGENT" --version >/dev/null || fail "--version"
if "$AGENT" 2>/dev/null; then fail "bare invocation should exit 2"; fi
if "$AGENT" --exec 2>/dev/null; then fail "--exec without binary should exit 2"; fi
if "$AGENT" --bogus 2>/dev/null; then fail "unknown mode should exit 2"; fi
echo "usage OK"

# --exec /bin/true: exit 0, telemetry next to the agent binary + /tmp copy
"$AGENT" --exec /bin/true || fail "--exec true"
test -f "$BUILD_DIR/telemetry.json" || fail "telemetry.json missing next to the agent binary"
test -f /tmp/qnx-box/telemetry.json || fail "telemetry.json missing at /tmp/qnx-box"
python3 - "$BUILD_DIR/telemetry.json" <<'EOF' || fail "telemetry.json (true) invalid"
import json, sys
d = json.load(open(sys.argv[1]))
assert d["exit_code"] == 0, d
assert d["exec_time_us"] >= 0, d
assert d["cycles_per_sec"] == 1000000000, d
assert d["command"] == "/bin/true", d
assert d["process_count"] >= 3, d
names = {p["name"] for p in d["processes"]}
assert "sleep" in names, d
for p in d["processes"]:
    assert isinstance(p["pid"], int) and p["threads"] >= 1, p
    assert isinstance(p["priority"], int), p
EOF
echo "--exec true OK"

# --exec /bin/false: exit code 1 propagates, telemetry says so
if "$AGENT" --exec /bin/false; then fail "--exec false should exit 1"; fi
python3 - "$BUILD_DIR/telemetry.json" <<'EOF' || fail "telemetry.json (false) invalid"
import json, sys
d = json.load(open(sys.argv[1]))
assert d["exit_code"] == 1, d
EOF
echo "--exec false OK"

# --exec sleep 0.25: timing is real (200ms..1s), stdout flows through
OUT=$("$AGENT" --exec /bin/echo hello-agent)
test "$OUT" = "hello-agent" || fail "child stdout did not flow through: $OUT"
"$AGENT" --exec /bin/sleep 0.25 || fail "--exec sleep"
python3 - "$BUILD_DIR/telemetry.json" <<'EOF' || fail "telemetry.json (sleep) timing wrong"
import json, sys
d = json.load(open(sys.argv[1]))
assert 200000 <= d["exec_time_us"] <= 1000000, d
EOF
echo "--exec timing + stdout OK"

# --exec a missing binary: exit 127
if "$AGENT" --exec /does/not/exist 2>/dev/null; then fail "missing binary should exit 127"; fi
echo "--exec missing binary OK"

# --exec a program killed by a signal: 128+signal, signal recorded
if "$AGENT" --exec /bin/sh -c 'kill -TERM $$' 2>/dev/null; then fail "signalled child should exit non-zero"; fi
python3 - "$BUILD_DIR/telemetry.json" <<'EOF' || fail "telemetry.json (signal) invalid"
import json, sys
d = json.load(open(sys.argv[1]))
assert d["exit_code"] == 143, d
assert d.get("signal") == 15, d
EOF
echo "--exec signal OK"

# --stats: valid JSON, the live sleep process is listed by name
"$AGENT" --stats > "$BUILD_DIR/stats.json" || fail "--stats"
python3 - "$BUILD_DIR/stats.json" "$SLEEP_PID" <<'EOF' || fail "stats JSON invalid"
import json, sys
d = json.load(open(sys.argv[1]))
want = int(sys.argv[2])
assert d["process_count"] >= 3, d
by_pid = {p["pid"]: p for p in d["processes"]}
assert want in by_pid, d
assert by_pid[want]["name"] == "sleep", d
assert by_pid[want]["threads"] >= 1, d
EOF
echo "--stats OK"

echo "ALL HOST TESTS PASSED"
