"""MNFLTY client (R27): connection state, timeouts, back-off reconnect, heartbeat."""

import logging
import select
import socket
import threading
import time

from gcs.core.eventbus import drain
from gcs.core.events import InputState, PayloadLinkStatus, PayloadRequest, PayloadResult
from gcs.payloads.controls import ButtonControls
from tether import mnflty as proto

log = logging.getLogger(__name__)


class MnfltyClient(threading.Thread):
    def __init__(self, bus, settings):
        super().__init__(name="MnfltyClient", daemon=True)
        self._bus = bus
        self._address = (settings["host"], settings["port"])
        self._connect_timeout = settings["connect_timeout_s"]
        self._reply_timeout = settings["reply_timeout_s"]
        self._hb_period = settings["heartbeat_s"]
        self._hb_timeout = settings["heartbeat_timeout_s"]
        self._backoff_min = settings["backoff_min_s"]
        self._backoff_max = settings["backoff_max_s"]
        self._controls = ButtonControls(settings["buttons"])
        # Subscribe here, in the main thread, so no early event is missed.
        self._request_q = bus.subscribe(PayloadRequest, maxsize=20)
        self._input_q = bus.subscribe(InputState, maxsize=200)
        self._stop_event = threading.Event()

        self._sock = None
        self._parser = proto.FrameParser()
        self._seq = 0
        self._pending = {}            # seq -> (label, deadline, is_heartbeat)
        self._next_heartbeat = 0.0
        self._last_reply = 0.0        # when the bridge last said anything at all
        self._status = None           # last (connected, detail) published

    def stop(self):
        self._stop_event.set()

    # ------------------------------------------------------------------ main loop

    def run(self):
        backoff = self._backoff_min
        while not self._stop_event.is_set():
            if self._sock is None:
                if self._connect():
                    backoff = self._backoff_min
                else:
                    self._wait(backoff)                       # reject commands while waiting
                    backoff = min(backoff * 2, self._backoff_max)   # exponential back-off
                    continue
            try:
                self._cycle()
            except OSError as exc:        # includes ConnectionError and timeouts
                self._disconnect(f"connection lost: {exc}")
        self._disconnect("client stopped")

    def _wait(self, seconds):
        """Sleep, but keep answering requests with 'not connected' (never act on stale ones)."""
        end = time.monotonic() + seconds
        while not self._stop_event.is_set() and time.monotonic() < end:
            for request in self._collect_requests():
                self._result(self._label(request), False, "not connected")
            self._stop_event.wait(0.1)

    def _connect(self):
        try:
            sock = socket.create_connection(self._address, timeout=self._connect_timeout)
        except OSError as exc:
            self._set_status(False, f"cannot reach bridge {self._address[0]}:{self._address[1]}"
                                    f" ({exc}); retrying")
            return False
        sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        sock.settimeout(2.0)               # bounds sendall(); reads use select() instead
        self._sock = sock
        self._parser = proto.FrameParser()
        self._pending.clear()
        self._last_reply = time.monotonic()
        self._next_heartbeat = 0.0         # send a heartbeat immediately
        log.info("Connected to MNFLTY bridge %s:%s", *self._address)
        self._set_status(False, "bridge connected; waiting for microcontroller")
        return True

    def _disconnect(self, reason):
        sock, self._sock = self._sock, None
        if sock is None:
            return
        try:
            sock.close()
        except OSError:
            pass
        for label, _, is_heartbeat in self._pending.values():
            if not is_heartbeat:
                self._result(label, False, "connection lost")    # do not leave them hanging
        self._pending.clear()
        log.warning("MNFLTY link down: %s", reason)
        self._set_status(False, reason)

    def _cycle(self):
        """One pass: send what the operator asked, heartbeat, read replies, check timeouts."""
        for request in self._collect_requests():
            self._send_command(request)
        now = time.monotonic()
        if now >= self._next_heartbeat:
            self._send_heartbeat(now)
        readable, _, _ = select.select([self._sock], [], [], 0.05)   # waits at most 50 ms
        if readable:
            data = self._sock.recv(256)
            if not data:
                raise ConnectionError("bridge closed the connection")
            for frame in self._parser.feed(data):
                self._on_frame(frame)
        now = time.monotonic()
        self._expire(now)
        if now - self._last_reply > self._hb_timeout:
            raise ConnectionError(f"bridge silent for {self._hb_timeout:.0f} s")

    # ------------------------------------------------------------------ sending

    def _collect_requests(self):
        """Requests from buttons (via InputState) and from other modules (via PayloadRequest)."""
        requests = []
        for state in drain(self._input_q):
            requests.extend(self._controls.update(state.buttons))
        requests.extend(drain(self._request_q))
        return requests

    def _new_seq(self):
        self._seq = self._seq % 255 + 1     # 1..255, never 0
        return self._seq

    @staticmethod
    def _label(request):
        return f"{request.payload} {request.action}"

    def _send_command(self, request):
        label = self._label(request)
        try:
            payload_id, action_id = proto.lookup(request.payload, request.action)
            seq = self._new_seq()
            data = proto.encode(proto.make_command(seq, payload_id, action_id, request.arg))
        except ValueError as exc:           # bad names or an arg outside 0..255
            self._result(label, False, str(exc))
            return
        self._sock.sendall(data)
        self._pending[seq] = (label, time.monotonic() + self._reply_timeout, False)
        log.info("Sent payload command: %s", label)

    def _send_heartbeat(self, now):
        seq = self._new_seq()
        self._sock.sendall(proto.encode(proto.make_heartbeat(seq)))
        self._pending[seq] = ("heartbeat", now + self._reply_timeout, True)
        self._next_heartbeat = now + self._hb_period

    # ------------------------------------------------------------------ receiving

    def _on_frame(self, frame):
        self._last_reply = time.monotonic()     # the bridge is alive, whatever it said
        entry = self._pending.pop(frame.seq, None)
        if entry is None:
            log.debug("Unexpected reply: %s", proto.describe(frame))
            return
        label, _, is_heartbeat = entry
        if is_heartbeat:
            if frame.type == proto.T_PONG:
                self._set_status(True, "online")
            elif frame.type == proto.T_NACK:
                self._set_status(False, f"microcontroller offline ({proto.error_text(frame)})")
        elif frame.type == proto.T_ACK:
            self._result(label, True, "acknowledged")
        elif frame.type == proto.T_NACK:
            self._result(label, False, proto.error_text(frame))
        else:
            self._result(label, False, f"unexpected reply: {proto.describe(frame)}")

    def _expire(self, now):
        """Give up on requests that were never answered."""
        for seq, (label, deadline, is_heartbeat) in list(self._pending.items()):
            if now > deadline:
                del self._pending[seq]
                if is_heartbeat:
                    self._set_status(False, "no heartbeat reply")
                else:
                    self._result(label, False, "no reply")

    # ------------------------------------------------------------------ publishing

    def _result(self, label, success, detail):
        if success:
            log.info("Payload %s: OK (%s)", label, detail)
        else:
            log.warning("Payload %s FAILED (%s)", label, detail)
        self._bus.publish(PayloadResult(label, success, detail))

    def _set_status(self, connected, detail):
        """Publish only when something changed, so a steady state does not spam."""
        if (connected, detail) == self._status:
            return
        self._status = (connected, detail)
        self._bus.publish(PayloadLinkStatus(connected, detail))