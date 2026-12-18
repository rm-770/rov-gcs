"""Logs the important events to the console and file. A stand-in for the Phase 4 GUI."""

import logging
import threading
import time

from gcs.admin.health import HEALTH_TAG
from gcs.core.eventbus import drain
from gcs.core.events import (
    AdminResponse,
    Alert,
    CameraFrame,
    CameraStatus,
    CommandResult,
    LinkStatus,
    PayloadLinkStatus,
    PayloadResult,
    Telemetry,
)

log = logging.getLogger(__name__)


class EventLogger(threading.Thread):
    TELEMETRY_EVERY = 2.0   # seconds between telemetry lines (it arrives much faster)
    VIDEO_EVERY = 5.0       # seconds between FPS summary lines

    def __init__(self, bus):
        super().__init__(name="EventLogger", daemon=True)
        self._stop_event = threading.Event()
        # Subscribe in the constructor (main thread) so nothing published early is lost.
        self._alerts = bus.subscribe(Alert, maxsize=50)
        self._links = bus.subscribe(LinkStatus, maxsize=50)
        self._results = bus.subscribe(CommandResult, maxsize=50)
        self._admin = bus.subscribe(AdminResponse, maxsize=50)
        self._telemetry = bus.subscribe(Telemetry, maxsize=50)
        self._payload_results = bus.subscribe(PayloadResult, maxsize=50)
        self._payload_status = bus.subscribe(PayloadLinkStatus, maxsize=50)
        self._camera_status = bus.subscribe(CameraStatus, maxsize=50)
        self._frames = bus.subscribe(CameraFrame, maxsize=50)

    def stop(self):
        self._stop_event.set()

    def run(self):
        latest = None
        frames = {}
        next_report = time.monotonic() + self.TELEMETRY_EVERY
        next_video = time.monotonic() + self.VIDEO_EVERY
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
                # Periodic health checks are tagged; keep them out of the normal log.
                level = logging.DEBUG if reply.service == HEALTH_TAG else logging.INFO
                log.log(level, "ADMIN %s %s: ok=%s %s", reply.command, reply.service or "",
                        reply.ok, reply.output)
            for result in drain(self._payload_results):
                log.info("PAYLOAD: %s -> %s (%s)", result.label, result.success, result.detail)
            for status in drain(self._payload_status):
                log.info("PAYLOAD LINK: %s (%s)",
                         "ONLINE" if status.connected else "DOWN", status.detail)
            for seen in drain(self._telemetry):
                latest = seen      # keep only the newest

            for frame in drain(self._frames):
                frames[frame.camera_id] = frame
            for cam in drain(self._camera_status):
                log.info("CAMERA %d: %s (%s)", cam.camera_id,
                         "ONLINE" if cam.online else "OFFLINE", cam.detail)
                if not cam.online:
                    frames.pop(cam.camera_id, None)    # do not report a dead camera's old FPS

            now = time.monotonic()
            if latest is not None and now >= next_report:
                next_report = now + self.TELEMETRY_EVERY
                depth = "?" if latest.depth_m is None else f"{latest.depth_m:.2f} m"
                log.info("TELEMETRY: armed=%s mode=%s depth=%s", latest.armed, latest.mode, depth)
            if frames and now >= next_video:
                next_video = now + self.VIDEO_EVERY
                parts = []
                for cid, frame in sorted(frames.items()):
                    delay = "" if frame.latency_ms is None else f" +{frame.latency_ms:.0f} ms"
                    parts.append(f"cam{cid} {frame.fps:.0f} fps{delay} dropped={frame.dropped}")
                log.info("VIDEO: %s", ", ".join(parts))