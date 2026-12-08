"""A pretend MNFLTY microcontroller, with the same interface as a pyserial port."""

import logging
import queue
import time

from tether import mnflty as proto

log = logging.getLogger("mnflty.sim")


class SimulatedDevice:
    """write() receives bytes from the bridge; read() hands back the replies."""

    def __init__(self, clock=time.monotonic):
        self._clock = clock
        self._parser = proto.FrameParser()
        self._replies = queue.Queue()      # encoded reply frames waiting to be read
        self._until = {}                   # payload id -> time its current run ends

    @property
    def in_waiting(self):
        return 0       # the bridge then falls back to read(1), which is fine here

    def write(self, data):
        for frame in self._parser.feed(data):
            reply = self._handle(frame)
            if reply is not None:
                self._replies.put(proto.encode(reply))

    def read(self, size=1):
        try:
            return self._replies.get(timeout=0.05)   # mimics a serial read timeout
        except queue.Empty:
            return b""

    def close(self):
        pass

    def _busy(self):
        """True while any started action is still within its run time."""
        now = self._clock()
        self._until = {p: end for p, end in self._until.items() if end > now}
        return bool(self._until)

    def _handle(self, frame):
        if frame.type == proto.T_HEARTBEAT:
            return proto.make_pong(frame.seq, proto.FLAG_BUSY if self._busy() else 0)
        if frame.type != proto.T_COMMAND:
            return proto.make_nack(frame.seq, proto.E_UNKNOWN_TYPE)
        if len(frame.data) != 3:
            return proto.make_nack(frame.seq, proto.E_BAD_LENGTH)
        payload, action, arg = frame.data
        if payload not in proto.ALLOWED_ACTIONS:
            return proto.make_nack(frame.seq, proto.E_UNKNOWN_PAYLOAD)
        if action not in proto.ALLOWED_ACTIONS[payload]:
            return proto.make_nack(frame.seq, proto.E_BAD_ACTION)

        name = proto.PAYLOAD_NAMES[payload]
        if action in proto.STOP_ACTIONS:
            self._until.pop(payload, None)
            log.info("SIM: %s stopped", name)
        else:
            run = proto.run_time_s(payload, arg)
            self._until[payload] = self._clock() + run
            log.info("SIM: %s %s for %.1f s", name, proto.ACTION_NAMES[action], run)
        return proto.make_ack(frame.seq, payload, action)