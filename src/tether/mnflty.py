"""MNFLTY wire protocol (R25), shared by the GCS client, the bridge and the simulator.

Frame layout:

    START(0xA5) | LEN | SEQ | TYPE | DATA (0..8 bytes) | CRC8

LEN counts SEQ + TYPE + DATA. CRC8 (polynomial 0x07) covers LEN, SEQ, TYPE and DATA.
The Arduino firmware implements the same layout in C++.
"""

from dataclasses import dataclass

START = 0xA5
MAX_DATA = 8

# Frame types
T_COMMAND = 1
T_ACK = 2
T_NACK = 3
T_HEARTBEAT = 4
T_PONG = 5
TYPE_NAMES = {
    T_COMMAND: "COMMAND",
    T_ACK: "ACK",
    T_NACK: "NACK",
    T_HEARTBEAT: "HEARTBEAT",
    T_PONG: "PONG",
}

# Payload and action ids. Names are what config files and the GUI use.
PAYLOAD_IDS = {"gripper_a": 1, "gripper_b": 2, "pump_a": 3, "pump_b": 4}
ACTION_IDS = {"open": 1, "close": 2, "stop": 3, "on": 4, "off": 5}
PAYLOAD_NAMES = {number: name for name, number in PAYLOAD_IDS.items()}
ACTION_NAMES = {number: name for name, number in ACTION_IDS.items()}

# Which actions each payload accepts (grippers: open/close/stop, pumps: on/off).
ALLOWED_ACTIONS = {
    1: {1, 2, 3},
    2: {1, 2, 3},
    3: {4, 5},
    4: {4, 5},
}
# Actions that end a run instead of starting one.
STOP_ACTIONS = {ACTION_IDS["stop"], ACTION_IDS["off"]}

# Default run time per payload, used when a command's arg is 0.
RUN_DEFAULT_S = {1: 2.0, 2: 2.0, 3: 10.0, 4: 10.0}

# Error codes carried by a NACK.
E_UNKNOWN_PAYLOAD = 1
E_BAD_ACTION = 2
E_BAD_LENGTH = 3
E_UNKNOWN_TYPE = 4
E_NO_DEVICE = 0x80      # raised by the bridge, never by the microcontroller
ERROR_NAMES = {
    E_UNKNOWN_PAYLOAD: "unknown payload",
    E_BAD_ACTION: "action not valid for this payload",
    E_BAD_LENGTH: "bad frame length",
    E_UNKNOWN_TYPE: "unknown frame type",
    E_NO_DEVICE: "bridge cannot reach the microcontroller",
}

FLAG_BUSY = 0x01        # PONG flag: at least one payload is running


@dataclass(frozen=True)
class Frame:
    seq: int
    type: int
    data: bytes = b""


def crc8(data):
    """CRC-8, polynomial 0x07, initial value 0 (crc8(b'123456789') == 0xF4)."""
    crc = 0
    for byte in data:
        crc ^= byte
        for _ in range(8):
            # Shift left; whenever a 1 falls off the top, fold in the polynomial.
            crc = ((crc << 1) ^ 0x07) & 0xFF if crc & 0x80 else (crc << 1) & 0xFF
    return crc


def encode(frame):
    """Turn a Frame into the bytes that go on the wire."""
    if len(frame.data) > MAX_DATA:
        raise ValueError("frame data too long")
    body = bytes([2 + len(frame.data), frame.seq & 0xFF, frame.type]) + frame.data
    return bytes([START]) + body + bytes([crc8(body)])


def make_command(seq, payload_id, action_id, arg=0):
    return Frame(seq, T_COMMAND, bytes([payload_id, action_id, arg]))   # arg > 255 raises


def make_ack(seq, payload_id, action_id):
    return Frame(seq, T_ACK, bytes([payload_id, action_id]))


def make_nack(seq, code):
    return Frame(seq, T_NACK, bytes([code]))


def make_heartbeat(seq):
    return Frame(seq, T_HEARTBEAT)


def make_pong(seq, flags=0):
    return Frame(seq, T_PONG, bytes([flags]))


def lookup(payload, action):
    """Names -> (payload_id, action_id). Raises ValueError for unknown or invalid pairs."""
    if payload not in PAYLOAD_IDS:
        raise ValueError(f"unknown payload {payload!r}; known: {', '.join(PAYLOAD_IDS)}")
    if action not in ACTION_IDS:
        raise ValueError(f"unknown action {action!r}; known: {', '.join(ACTION_IDS)}")
    payload_id, action_id = PAYLOAD_IDS[payload], ACTION_IDS[action]
    if action_id not in ALLOWED_ACTIONS[payload_id]:
        raise ValueError(f"{payload} cannot {action}")
    return payload_id, action_id


def run_time_s(payload_id, arg):
    """How long a started action runs before it stops by itself."""
    return arg * 0.1 if arg else RUN_DEFAULT_S[payload_id]


def error_text(frame):
    """Readable reason from a NACK frame."""
    if not frame.data:
        return "unknown error"
    return ERROR_NAMES.get(frame.data[0], f"error {frame.data[0]}")


def describe(frame):
    """One-line human-readable form of a frame, for logs."""
    kind = TYPE_NAMES.get(frame.type, f"TYPE_{frame.type}")
    text = f"{kind} seq={frame.seq}"
    if frame.type == T_COMMAND and len(frame.data) == 3:
        payload, action, arg = frame.data
        text += f" {PAYLOAD_NAMES.get(payload, payload)} {ACTION_NAMES.get(action, action)}"
        text += f" arg={arg}"
    elif frame.type == T_ACK and len(frame.data) == 2:
        payload, action = frame.data
        text += f" {PAYLOAD_NAMES.get(payload, payload)} {ACTION_NAMES.get(action, action)}"
    elif frame.type == T_NACK:
        text += f" error={error_text(frame)}"
    elif frame.type == T_PONG and frame.data:
        text += f" busy={bool(frame.data[0] & FLAG_BUSY)}"
    return text


class FrameParser:
    """Turns a stream of bytes (TCP or serial, in any sized pieces) into whole frames."""

    def __init__(self):
        self._buf = bytearray()
        self.bad_frames = 0      # frames thrown away (bad length or bad CRC), for diagnostics

    def feed(self, data):
        """Add received bytes. Returns the list of complete, valid frames found so far."""
        self._buf += data
        frames = []
        while True:
            start = self._buf.find(START)
            if start < 0:
                self._buf.clear()          # no start byte anywhere: all garbage
                break
            if start > 0:
                del self._buf[:start]      # throw away noise before the start byte
            if len(self._buf) < 2:
                break                      # need the LEN byte
            length = self._buf[1]
            if length < 2 or length > 2 + MAX_DATA:
                del self._buf[0]           # that START was not a real frame start
                self.bad_frames += 1
                continue
            total = length + 3             # START + LEN + (SEQ, TYPE, DATA) + CRC
            if len(self._buf) < total:
                break                      # the rest has not arrived yet
            body = bytes(self._buf[1 : total - 1])
            if crc8(body) != self._buf[total - 1]:
                del self._buf[0]           # corrupted: skip this START and look for the next
                self.bad_frames += 1
                continue
            frames.append(Frame(body[1], body[2], body[3:]))
            del self._buf[:total]
        return frames