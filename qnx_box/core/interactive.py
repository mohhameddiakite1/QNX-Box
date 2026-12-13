"""Interactive terminal forwarding for Paramiko SSH channels."""

import os
import select
import sys
import time
from typing import Any, Callable


def pump_interactive_channel(
    channel: Any,
    on_activity: Callable[[], None] | None = None,
    timeout_sec: float | None = None,
) -> int:
    """Forward terminal input/output until an interactive SSH command exits."""
    channel.settimeout(0.1)
    terminal_state = None
    stdin_is_tty = sys.stdin.isatty()
    if os.name != "nt" and stdin_is_tty:
        import termios
        import tty

        terminal_state = termios.tcgetattr(sys.stdin.fileno())
        tty.setraw(sys.stdin.fileno())

    started = time.monotonic()
    last_heartbeat = started
    try:
        while True:
            received = False
            while channel.recv_ready():
                data = channel.recv(4096)
                if not data:
                    break
                sys.stdout.write(data.decode("utf-8", errors="replace"))
                sys.stdout.flush()
                received = True
            while channel.recv_stderr_ready():
                data = channel.recv_stderr(4096)
                if not data:
                    break
                destination = sys.stdout if stdin_is_tty else sys.stderr
                destination.write(data.decode("utf-8", errors="replace"))
                destination.flush()
                received = True

            if stdin_is_tty:
                if os.name == "nt":
                    import msvcrt

                    while msvcrt.kbhit():
                        try:
                            value = msvcrt.getwch()
                        except KeyboardInterrupt:
                            channel.send(b"\x03")
                            received = True
                            continue
                        if value in ("\x00", "\xe0"):
                            key = msvcrt.getwch()
                            arrows = {
                                "H": b"\x1b[A",
                                "P": b"\x1b[B",
                                "M": b"\x1b[C",
                                "K": b"\x1b[D",
                            }
                            channel.send(arrows.get(key, b""))
                        elif value == "\r":
                            channel.send("\r")
                        else:
                            channel.send(
                                value.encode(
                                    sys.stdin.encoding or "utf-8",
                                    errors="replace",
                                )
                            )
                        received = True
                else:
                    ready, _, _ = select.select([sys.stdin], [], [], 0)
                    if ready:
                        value = sys.stdin.read(1)
                        if value:
                            channel.send(
                                value.encode(
                                    sys.stdin.encoding or "utf-8",
                                    errors="replace",
                                )
                            )
                            received = True

            if received and on_activity is not None:
                on_activity()

            if channel.exit_status_ready():
                while channel.recv_ready():
                    data = channel.recv(4096)
                    if data:
                        sys.stdout.write(data.decode("utf-8", errors="replace"))
                        sys.stdout.flush()
                return int(channel.recv_exit_status())

            now = time.monotonic()
            if timeout_sec is not None and now - started >= timeout_sec:
                channel.close()
                raise TimeoutError(
                    f"Remote command timed out after {timeout_sec:g} seconds"
                )
            if on_activity is not None and now - last_heartbeat >= 10:
                on_activity()
                last_heartbeat = now
            if channel.closed:
                return int(channel.recv_exit_status())
            time.sleep(0.02)
    except KeyboardInterrupt:
        channel.close()
        return 130
    finally:
        if terminal_state is not None:
            import termios

            termios.tcsetattr(sys.stdin.fileno(), termios.TCSADRAIN, terminal_state)
