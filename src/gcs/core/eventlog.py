"""Logs the important events to the console and file. A stand-in for the Phase 4 GUI."""

import logging
import threading
import time

from gcs.core.eventbus import drain
from gcs.core.events import AdminResponse, Alert, CommandResult, LinkStatus, Telemetry

log = logging.getLogger(__name__)


class EventLogger(threading.Thread):
    TELEMETRY_EVERY = 2.0   # seconds between telemetry lines (it arrives much faster)

    def __init__(self, bus):
        super().__init__(name="EventLogger", daemon=True)
        self._stop_event = threading.Event()
        # Subscribe in the constructor (main thread) so nothing published early is lost.
        self._alerts = bus.subscribe(Alert, maxsize=50)
        self._links = bus.subscribe(LinkStatus, maxsize=50)
        self._results = bus.subscribe(CommandResult, maxsize=50)
        self._admin = bus.subscribe(AdminResponse, maxsize=50)
        self._telemetry = bus.subscribe(Telemetry, maxsize=50)

    def stop(self):
        self._stop_event.set()

    def run(self):
        latest = None
        next_report = time.monotonic() + self.TELEMETRY_EVERY
        # wait() returns True as soon as stop() is called, so shutdown is immediate.
        while not self._stop_event.wait(0.1):
            for alert in drain(self._alerts):
                if alert.level == "critical":
                    log.error("ALERT: %s", alert.message)
                else:
                    log.info("ALERT: %s", alert.message)
            for link in drain(self._links):
                log.info("LINK: %s (%s)", "CONNECTED" if link.connected else "LOST", link.detail)
            for result in drain(self._results):
                log.info("RESULT: %s -> %s (%s)", result.label, result.success, result.detail)
            for reply in drain(self._admin):
                log.info("ADMIN %s %s: ok=%s %s", reply.command, reply.service or "",
                         reply.ok, reply.output)
            for latest_seen in drain(self._telemetry):
                latest = latest_seen      # keep only the newest
            if latest is not None and time.monotonic() >= next_report:
                next_report = time.monotonic() + self.TELEMETRY_EVERY
                depth = "?" if latest.depth_m is None else f"{latest.depth_m:.2f} m"
                log.info("TELEMETRY: armed=%s mode=%s depth=%s", latest.armed, latest.mode, depth)