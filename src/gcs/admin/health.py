"""Tether and admin health checks (R12). Publishes TetherStatus and requests periodic status."""

import socket
import threading
import time

from gcs.core.events import AdminRequest, TetherStatus

# Marks the periodic status request so the GUI and log can tell it from one the operator sent.
HEALTH_TAG = "health-check"


def probe(host, port, timeout=2.0):
    """Is the host reachable? Returns (reachable, detail).

    A refused connection still PROVES the host is up (it answered "nobody listens here"),
    so only timeouts and routing errors count as the tether being down.
    """
    try:
        with socket.create_connection((host, port), timeout):
            return True, "reachable"
    except ConnectionRefusedError:      # must come before OSError: it is a subclass of it
        return True, "host reachable (admin server not running)"
    except OSError as exc:
        return False, f"no answer from {host}: {exc}"


class HealthMonitor(threading.Thread):
    def __init__(self, bus, host, port, probe_s=2.0, status_every_s=10.0):
        super().__init__(name="HealthMonitor", daemon=True)
        self._bus = bus
        self._host = host
        self._port = port
        self._probe_s = probe_s
        self._status_every = status_every_s
        self._stop_event = threading.Event()
        self._last = None

    def stop(self):
        self._stop_event.set()

    def run(self):
        next_status = 0.0
        while True:
            reachable, detail = probe(self._host, self._port)
            if (reachable, detail) != self._last:       # publish changes only
                self._last = (reachable, detail)
                self._bus.publish(TetherStatus(reachable, detail))
            now = time.monotonic()
            if reachable and now >= next_status:
                next_status = now + self._status_every
                self._bus.publish(AdminRequest("status", HEALTH_TAG))
            if self._stop_event.wait(self._probe_s):    # True means stop() was called
                return