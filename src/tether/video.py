"""Video wire format (R31): JPEG frames split into UDP chunks. Shared by streamer and viewer."""

import struct
import time
from dataclasses import dataclass

MAGIC = 0xC7
_HEADER = struct.Struct("!BBIQHH")     # magic, camera, frame id, capture time, index, count
HEADER_SIZE = _HEADER.size             # 18 bytes
DEFAULT_CHUNK = 1200                   # payload bytes per datagram
MAX_CHUNKS = 400                       # refuse absurdly large frames (~480 KB)


@dataclass(frozen=True)
class Packet:
    camera_id: int
    frame_id: int
    timestamp_us: int
    index: int
    count: int
    payload: bytes


@dataclass(frozen=True)
class CompletedFrame:
    frame_id: int
    timestamp_us: int
    jpeg: bytes


def packetize(camera_id, frame_id, timestamp_us, jpeg, chunk_size=DEFAULT_CHUNK):
    """Split one JPEG into ready-to-send datagrams."""
    count = max(1, -(-len(jpeg) // chunk_size))        # ceiling division
    if count > MAX_CHUNKS:
        raise ValueError("frame too large to send")
    packets = []
    for index in range(count):
        chunk = jpeg[index * chunk_size : (index + 1) * chunk_size]
        header = _HEADER.pack(
            MAGIC, camera_id, frame_id & 0xFFFFFFFF, timestamp_us, index, count
        )
        packets.append(header + chunk)
    return packets


def parse_packet(data):
    """Datagram -> Packet, or None if it is not one of ours or is malformed."""
    if len(data) < HEADER_SIZE:
        return None
    magic, camera, frame_id, timestamp, index, count = _HEADER.unpack_from(data)
    if magic != MAGIC or count < 1 or count > MAX_CHUNKS or index >= count:
        return None
    return Packet(camera, frame_id, timestamp, index, count, data[HEADER_SIZE:])


def _is_newer(a, b):
    """True if frame id a is later than b, allowing for the 32-bit counter wrapping round."""
    return 0 < ((a - b) & 0xFFFFFFFF) < 0x80000000


class FrameReassembler:
    """Rebuilds frames for ONE camera. Newest wins: a newer frame abandons an unfinished one."""

    def __init__(self, clock=time.monotonic, restart_after=1.0):
        self._clock = clock
        self._restart_after = restart_after   # silence this long = the streamer restarted
        self._last_packet = 0.0
        self._current = None         # id of the frame being built (or last finished)
        self._chunks = {}
        self._count = 0
        self._timestamp = 0
        self._done = True
        self.incomplete = 0          # frames abandoned unfinished (lost chunks), for statistics

    def add(self, packet):
        """Feed one packet. Returns a CompletedFrame when a frame becomes whole, else None."""
        now = self._clock()
        if self._current is not None and now - self._last_packet > self._restart_after:
            self._current = None     # frame ids may have restarted from 0: accept anything
        self._last_packet = now

        if self._current is None or _is_newer(packet.frame_id, self._current):
            if self._current is not None and not self._done:
                self.incomplete += 1             # the previous frame never finished
            self._current = packet.frame_id
            self._chunks = {}
            self._count = packet.count
            self._timestamp = packet.timestamp_us
            self._done = False
        elif packet.frame_id != self._current or self._done:
            return None              # a late packet of an older frame, or a duplicate

        if packet.count != self._count:
            return None              # inconsistent chunk count: ignore
        self._chunks[packet.index] = packet.payload
        if len(self._chunks) < self._count:
            return None
        self._done = True
        jpeg = b"".join(self._chunks[i] for i in range(self._count))
        self._chunks = {}
        return CompletedFrame(self._current, self._timestamp, jpeg)