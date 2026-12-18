"""Video viewer (R30, R32): receive, reassemble, decode, publish. Never blocks the GUI."""

import logging
import socket
import threading
import time
from collections import deque

import cv2
import numpy as np

from gcs.core.events import Alert, CameraFrame, CameraStatus
from tether import video

log = logging.getLogger(__name__)


class LatestSlot:
    """Holds only the NEWEST item. Replacing an unread one is how old frames are dropped."""

    def __init__(self):
        self._cond = threading.Condition()
        self._item = None
        self.dropped = 0           # items replaced before anyone took them

    def put(self, item):
        with self._cond:
            if self._item is not None:
                self.dropped += 1
            self._item = item
            self._cond.notify()

    def get(self, timeout):
        """Take the newest item, waiting up to `timeout` s. Returns None if nothing arrived."""
        with self._cond:
            if self._item is None:
                self._cond.wait(timeout)
            item, self._item = self._item, None
            return item


class LatencyEstimator:
    """Extra delay above the best case recently seen. Works without synchronised clocks."""

    def __init__(self, window=300):
        self._offsets = deque(maxlen=window)    # the last `window` (arrival - capture) values

    def update(self, capture_time_s, arrival_time_s):
        offset = arrival_time_s - capture_time_s   # includes an unknown, constant clock error
        self._offsets.append(offset)
        # The smallest offset is "no queueing"; anything above it is delay we can see.
        return (offset - min(self._offsets)) * 1000.0


class VideoReceiver(threading.Thread):
    """Reads UDP packets, rebuilds frames and hands each to its camera's slot."""

    def __init__(self, bus, port, camera_ids, slots):
        super().__init__(name="VideoReceiver", daemon=True)
        self._bus = bus
        self._port = port
        self._slots = slots
        self._reassemblers = {cid: video.FrameReassembler() for cid in camera_ids}
        self._stop_event = threading.Event()

    def stop(self):
        self._stop_event.set()

    def run(self):
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        # A frame arrives as a burst of ~30 packets: a big buffer stops the OS dropping them.
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 4 * 1024 * 1024)
        try:
            sock.bind(("0.0.0.0", self._port))
        except OSError as exc:
            log.error("Cannot listen for video on UDP %d: %s", self._port, exc)
            self._bus.publish(Alert("critical", f"Video receiver failed: {exc}"))
            sock.close()
            return
        sock.settimeout(0.2)       # so stop() is noticed quickly
        log.info("Video receiver listening on UDP %d", self._port)
        try:
            while not self._stop_event.is_set():
                try:
                    data, _ = sock.recvfrom(2048)
                except TimeoutError:
                    continue
                except OSError:
                    self._stop_event.wait(0.05)   # e.g. a Windows "connection reset" on UDP
                    continue
                packet = video.parse_packet(data)
                if packet is None:
                    continue
                reassembler = self._reassemblers.get(packet.camera_id)
                if reassembler is None:
                    continue       # a camera we were not configured for
                done = reassembler.add(packet)
                if done is not None:
                    self._slots[packet.camera_id].put(done)
        finally:
            sock.close()


class CameraDecoder(threading.Thread):
    """Decodes one camera's frames, measures FPS, and reports online/offline."""

    def __init__(self, bus, camera_id, slot, offline_after_s):
        super().__init__(name=f"Decoder{camera_id}", daemon=True)
        self._bus = bus
        self._id = camera_id
        self._slot = slot
        self._offline_after = offline_after_s
        self._stop_event = threading.Event()
        self._arrivals = deque()            # arrival times within the last second
        self._latency = LatencyEstimator()
        self._online = False
        self._last_frame_at = 0.0

    def stop(self):
        self._stop_event.set()

    def run(self):
        self._bus.publish(CameraStatus(self._id, False, "no frames yet"))
        while not self._stop_event.is_set():
            item = self._slot.get(0.25)             # wakes at least 4 times a second
            now = time.monotonic()
            self._check_offline(now)
            if item is None:
                continue
            # imdecode releases the GIL, so the four decoders genuinely run in parallel.
            image = cv2.imdecode(np.frombuffer(item.jpeg, np.uint8), cv2.IMREAD_COLOR)
            if image is None:
                log.debug("Camera %d: corrupt JPEG skipped", self._id)
                continue
            self._last_frame_at = now
            if not self._online:
                self._online = True
                log.info("Camera %d online", self._id)
                self._bus.publish(CameraStatus(self._id, True, "receiving"))

            self._arrivals.append(now)
            while self._arrivals and now - self._arrivals[0] > 1.0:
                self._arrivals.popleft()
            latency = self._latency.update(item.timestamp_us / 1_000_000, time.time())
            self._bus.publish(
                CameraFrame(
                    camera_id=self._id,
                    image=image,
                    fps=float(len(self._arrivals)),
                    latency_ms=latency,
                    dropped=self._slot.dropped,
                    frame_id=item.frame_id,
                )
            )

    def _check_offline(self, now):
        if self._online and now - self._last_frame_at > self._offline_after:
            self._online = False
            self._arrivals.clear()
            log.warning("Camera %d offline (no frames for %.1f s)", self._id, self._offline_after)
            self._bus.publish(CameraStatus(self._id, False, "no frames"))


class VideoViewer:
    """Owns the receiver and decoders, so __main__ has a single object to start and stop."""

    def __init__(self, bus, settings):
        ids = settings["cameras"]
        slots = {cid: LatestSlot() for cid in ids}
        self._threads = [VideoReceiver(bus, settings["port"], ids, slots)]
        self._threads += [
            CameraDecoder(bus, cid, slots[cid], settings["offline_after_s"]) for cid in ids
        ]

    def start(self):
        for thread in self._threads:
            thread.start()

    def stop(self):
        for thread in self._threads:
            thread.stop()

    def join(self, timeout=None):
        for thread in self._threads:
            thread.join(timeout)

    def is_alive(self):
        return any(thread.is_alive() for thread in self._threads)