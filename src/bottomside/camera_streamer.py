"""Camera streamer (R29): up to four cameras -> JPEG -> UDP chunks over the tether."""

import argparse
import logging
import os
import socket
import threading
import time

import cv2
import numpy as np
import yaml

from tether import video

log = logging.getLogger("camera_streamer")

# One BGR colour per camera so the test patterns are easy to tell apart.
_COLOURS = [(130, 60, 60), (60, 130, 60), (60, 60, 130), (120, 120, 40)]


class TestPatternSource:
    """A fake camera: a coloured background with a moving box and a frame counter."""

    def __init__(self, camera_id, width, height):
        self._id = camera_id
        self._width = width
        self._height = height
        self._count = 0

    def read(self):
        frame = np.zeros((self._height, self._width, 3), np.uint8)
        frame[:] = _COLOURS[self._id % len(_COLOURS)]
        x = (self._count * 8) % max(1, self._width - 80)
        cv2.rectangle(frame, (x, 100), (x + 80, 180), (255, 255, 255), -1)
        cv2.putText(frame, f"CAM {self._id}  #{self._count}", (20, 50),
                    cv2.FONT_HERSHEY_SIMPLEX, 1.0, (255, 255, 255), 2, cv2.LINE_AA)
        self._count += 1
        return frame

    def close(self):
        pass


class OpenCvSource:
    """A real camera. Opening is retried by the caller whenever read() returns None."""

    def __init__(self, device, width, height):
        self._device = device
        self._width = width
        self._height = height
        self._cap = None

    def read(self):
        if self._cap is None:
            backend = cv2.CAP_DSHOW if os.name == "nt" else cv2.CAP_ANY
            cap = cv2.VideoCapture(self._device, backend)
            if not cap.isOpened():
                cap.release()
                return None
            cap.set(cv2.CAP_PROP_FRAME_WIDTH, self._width)
            cap.set(cv2.CAP_PROP_FRAME_HEIGHT, self._height)
            cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)     # keep the driver from queueing old frames
            self._cap = cap
        ok, frame = self._cap.read()
        if not ok:
            self.close()                            # unplugged or failed: reopen next time
            return None
        return frame

    def close(self):
        if self._cap is not None:
            self._cap.release()
            self._cap = None


class CameraStreamer(threading.Thread):
    """Captures, encodes and sends one camera at a fixed frame rate."""

    def __init__(self, cfg, destination, chunk_bytes):
        super().__init__(name=f"Camera{cfg['id']}", daemon=True)
        self._id = cfg["id"]
        self._period = 1.0 / cfg["fps"]
        self._quality = cfg["quality"]
        self._destination = destination
        self._chunk = chunk_bytes
        if cfg["device"] == "test":
            self._source = TestPatternSource(self._id, cfg["width"], cfg["height"])
        else:
            self._source = OpenCvSource(cfg["device"], cfg["width"], cfg["height"])
        self._stop_event = threading.Event()
        self._frame_id = 0

    def stop(self):
        self._stop_event.set()

    def run(self):
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        log.info("Camera %d streaming to %s:%d at %.0f fps",
                 self._id, *self._destination, 1.0 / self._period)
        offline_logged = False
        next_tick = time.monotonic()
        try:
            while not self._stop_event.is_set():
                frame = self._source.read()
                if frame is None:
                    if not offline_logged:
                        log.warning("Camera %d unavailable; retrying every 2 s", self._id)
                        offline_logged = True
                    self._stop_event.wait(2.0)
                    next_tick = time.monotonic()
                    continue
                if offline_logged:
                    log.info("Camera %d is back", self._id)
                    offline_logged = False

                ok, jpeg = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, self._quality])
                if ok:
                    self._send(sock, jpeg.tobytes())

                # Same deadline-based timing as the input sampler: steady rate, no drift.
                next_tick += self._period
                delay = next_tick - time.monotonic()
                if delay > 0:
                    self._stop_event.wait(delay)
                else:
                    next_tick = time.monotonic()
        finally:
            sock.close()
            self._source.close()

    def _send(self, sock, jpeg):
        timestamp_us = int(time.time() * 1_000_000)     # wall clock, for the latency estimate
        packets = video.packetize(self._id, self._frame_id, timestamp_us, jpeg, self._chunk)
        self._frame_id = (self._frame_id + 1) & 0xFFFFFFFF
        try:
            for packet in packets:
                sock.sendto(packet, self._destination)
        except OSError:
            pass     # UDP is fire-and-forget: a missing receiver is not an error here


def main():
    parser = argparse.ArgumentParser(description="Bottomside camera streamer")
    parser.add_argument("--config", default="config/bottomside.yaml")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO,
                        format="%(asctime)s %(levelname)-7s %(threadName)s %(message)s")
    with open(args.config, encoding="utf-8") as f:
        config = yaml.safe_load(f)

    cameras = config["cameras"]
    if not 1 <= len(cameras) <= 4:
        raise SystemExit("config: 'cameras' must list between 1 and 4 cameras")
    destination = (config["video"]["dest_host"], config["video"]["dest_port"])
    streamers = [
        CameraStreamer(cfg, destination, config["video"]["chunk_bytes"]) for cfg in cameras
    ]
    for streamer in streamers:
        streamer.start()
    try:
        while True:
            time.sleep(0.5)
    except KeyboardInterrupt:
        log.info("Streamer stopping")
    finally:
        for streamer in streamers:
            streamer.stop()
        for streamer in streamers:
            streamer.join(timeout=2.0)


if __name__ == "__main__":
    main()