"""MNFLTY bridge (R26): TCP clients <-> serial microcontroller. Runs on the bottomside computer.

TCP was chosen because commands are infrequent, must arrive in order and must not be lost;
and a TCP connection reports its own state, which the GCS client uses for reconnecting.
"""

import argparse
import logging
import os
import socket
import socketserver
import threading
import time
from logging.handlers import RotatingFileHandler
from pathlib import Path

import serial
import yaml

from bottomside.simulated_device import SimulatedDevice
from tether import mnflty as proto

log = logging.getLogger("mnflty.bridge")
traffic = logging.getLogger("mnflty.traffic")   # every frame in and out goes to its own file


class SerialLink(threading.Thread):
    """Owns the serial port: opens it, reconnects when it disappears, reads frames."""

    def __init__(self, opener, on_frame, reconnect_s=2.0, settle_s=2.0):
        super().__init__(name="SerialLink", daemon=True)
        self._opener = opener              # callable returning a port-like object
        self._on_frame = on_frame          # called with every valid frame received
        self._reconnect_s = reconnect_s
        self._settle_s = settle_s          # Arduinos reset when the port opens; let them boot
        self._port = None
        self._lock = threading.Lock()      # protects _port between this thread and senders
        self._stop_event = threading.Event()
        self._open_failed = False          # so a missing port is logged once, not every 2 s

    @property
    def connected(self):
        return self._port is not None

    def stop(self):
        self._stop_event.set()

    def send(self, data):
        """Write bytes to the microcontroller. Returns False if the port is not usable."""
        with self._lock:
            port = self._port
            if port is None:
                return False
            try:
                port.write(data)
                return True
            except OSError as exc:         # pyserial's SerialException is an OSError
                log.warning("Serial write failed: %s", exc)
                self._drop_port_locked()
                return False

    def _drop_port_locked(self):
        """Forget the port (caller holds the lock). The run loop will reopen it."""
        port, self._port = self._port, None
        if port is not None:
            try:
                port.close()
            except OSError:
                pass

    def _open(self):
        try:
            port = self._opener()
        except OSError as exc:
            if not self._open_failed:
                log.warning("Cannot open serial port: %s (retrying every %.0f s)",
                            exc, self._reconnect_s)
                self._open_failed = True
            return False
        self._open_failed = False
        log.info("Serial port opened")
        if self._stop_event.wait(self._settle_s):    # True means we were asked to stop
            port.close()
            return False
        with self._lock:
            self._port = port
        return True

    def run(self):
        parser = proto.FrameParser()
        while not self._stop_event.is_set():
            port = self._port
            if port is None:
                if self._open():
                    parser = proto.FrameParser()     # start clean: old bytes are meaningless
                else:
                    self._stop_event.wait(self._reconnect_s)
                continue
            try:
                # Wait for one byte (up to the port timeout), then take everything pending.
                data = port.read(port.in_waiting or 1)
            except OSError as exc:
                log.warning("Serial read failed: %s; will reconnect", exc)
                with self._lock:
                    if self._port is port:
                        self._drop_port_locked()
                continue
            for frame in parser.feed(data):
                self._on_frame(frame)
        with self._lock:
            self._drop_port_locked()


class ClientConnection:
    """One TCP client. send() may be called from several threads, so it has a lock."""

    def __init__(self, sock, name):
        self.name = name
        self._sock = sock
        self._lock = threading.Lock()

    def send(self, data):
        with self._lock:
            try:
                self._sock.sendall(data)
                return True
            except OSError:
                return False       # the handler thread will notice and clean up


class Bridge:
    """Routes frames between clients and the serial link. No sockets or ports of its own."""

    PENDING_TTL = 2.0              # forget unanswered requests after this many seconds

    def __init__(self):
        self.serial = None         # set after construction: the SerialLink (or a test fake)
        self._lock = threading.Lock()
        self._clients = {}         # client name -> ClientConnection
        self._pending = {}         # bridge seq -> (client name, client's seq, expiry time)
        self._seq = 0

    def add_client(self, client):
        with self._lock:
            self._clients[client.name] = client
        log.info("Client connected: %s (%d total)", client.name, len(self._clients))

    def remove_client(self, name):
        with self._lock:
            self._clients.pop(name, None)
            self._pending = {s: e for s, e in self._pending.items() if e[0] != name}
        log.info("Client disconnected: %s", name)

    def from_client(self, client, frame):
        """A frame arrived from a TCP client: forward it, or refuse it with a NACK."""
        traffic.info("%s -> bridge: %s", client.name, proto.describe(frame))
        if frame.type not in (proto.T_COMMAND, proto.T_HEARTBEAT):
            self._reply(client, proto.make_nack(frame.seq, proto.E_UNKNOWN_TYPE))
            return
        now = time.monotonic()
        with self._lock:
            self._expire(now)
            seq = self._allocate_seq()
            self._pending[seq] = (client.name, frame.seq, now + self.PENDING_TTL)
        forwarded = proto.Frame(seq, frame.type, frame.data)
        if self.serial is not None and self.serial.send(proto.encode(forwarded)):
            traffic.info("bridge -> serial: %s", proto.describe(forwarded))
            return
        # The microcontroller is unreachable: tell the client at once instead of timing out.
        with self._lock:
            self._pending.pop(seq, None)
        self._reply(client, proto.make_nack(frame.seq, proto.E_NO_DEVICE))

    def from_serial(self, frame):
        """A frame arrived from the microcontroller: route it to whoever asked."""
        traffic.info("serial -> bridge: %s", proto.describe(frame))
        with self._lock:
            entry = self._pending.pop(frame.seq, None)
            client = self._clients.get(entry[0]) if entry else None
        if entry is None or client is None:
            traffic.info("bridge: no waiting client for seq=%d; dropped", frame.seq)
            return
        # Put the client's own sequence number back before replying.
        self._reply(client, proto.Frame(entry[1], frame.type, frame.data))

    def _reply(self, client, frame):
        traffic.info("bridge -> %s: %s", client.name, proto.describe(frame))
        client.send(proto.encode(frame))

    def _allocate_seq(self):
        """Next bridge-wide sequence number (1..255) not currently waiting. Lock is held."""
        for _ in range(255):
            self._seq = self._seq % 255 + 1
            if self._seq not in self._pending:
                break
        return self._seq

    def _expire(self, now):
        """Forget requests whose reply never came. Lock is held."""
        for seq in [s for s, e in self._pending.items() if e[2] < now]:
            del self._pending[seq]


class _Handler(socketserver.BaseRequestHandler):
    """One thread per TCP client."""

    def handle(self):
        bridge = self.server.bridge
        sock = self.request
        sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)   # send small frames at once
        sock.settimeout(self.server.idle_timeout)    # a client that goes quiet is dropped
        name = "{}:{}".format(*self.client_address[:2])
        client = ClientConnection(sock, name)
        bridge.add_client(client)
        parser = proto.FrameParser()
        try:
            while True:
                data = sock.recv(256)
                if not data:
                    break                            # the client closed the connection
                for frame in parser.feed(data):
                    bridge.from_client(client, frame)
        except TimeoutError:
            log.warning("%s sent nothing for %.0f s; closing", name, self.server.idle_timeout)
        except OSError as exc:
            log.info("%s: connection error: %s", name, exc)
        finally:
            bridge.remove_client(name)


class BridgeServer(socketserver.ThreadingTCPServer):
    daemon_threads = True
    allow_reuse_address = os.name != "nt"   # on Windows this option would allow port stealing

    def __init__(self, address, bridge, idle_timeout):
        self.bridge = bridge
        self.idle_timeout = idle_timeout
        super().__init__(address, _Handler)


def _setup_logging(traffic_file):
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)-7s %(threadName)s %(name)s: %(message)s",
    )
    Path(traffic_file).parent.mkdir(parents=True, exist_ok=True)
    handler = RotatingFileHandler(traffic_file, maxBytes=1_000_000, backupCount=5,
                                  encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(message)s"))
    traffic.addHandler(handler)
    traffic.setLevel(logging.INFO)
    traffic.propagate = False      # traffic goes to its file only, not the console


def main():
    parser = argparse.ArgumentParser(description="MNFLTY bridge")
    parser.add_argument("--config", default="config/bottomside.yaml")
    parser.add_argument("--simulate", action="store_true",
                        help="use a built-in fake microcontroller instead of a serial port")
    args = parser.parse_args()
    with open(args.config, encoding="utf-8") as f:
        cfg = yaml.safe_load(f)["mnflty"]
    _setup_logging(cfg["traffic_log"])

    if args.simulate:
        opener, settle = SimulatedDevice, 0.0

        def description():
            return "simulated microcontroller"
    else:
        def opener():
            return serial.Serial(cfg["serial_port"], cfg["baud"], timeout=0.05)

        settle = 2.0

        def description():
            return f"{cfg['serial_port']} at {cfg['baud']} baud"

    bridge = Bridge()
    link = SerialLink(opener, bridge.from_serial, settle_s=settle)
    bridge.serial = link
    link.start()
    address = (cfg["listen_host"], cfg["listen_port"])
    with BridgeServer(address, bridge, cfg["client_idle_s"]) as server:
        log.info("MNFLTY bridge on %s:%s, device: %s", *address, description())
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            log.info("Bridge stopping")
    link.stop()
    link.join(timeout=3.0)


if __name__ == "__main__":
    main()