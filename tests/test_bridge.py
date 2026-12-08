import queue
import threading
import time

from bottomside.mnflty_bridge import Bridge, BridgeServer, SerialLink
from bottomside.simulated_device import SimulatedDevice
from gcs.core.eventbus import EventBus
from gcs.core.events import PayloadLinkStatus, PayloadRequest, PayloadResult
from gcs.payloads.client import MnfltyClient
from tether import mnflty as proto


class FakeSerial:
    def __init__(self, connected=True):
        self.connected = connected
        self.sent = []

    def send(self, data):
        if not self.connected:
            return False
        self.sent.append(data)
        return True


class FakeClient:
    def __init__(self, name):
        self.name = name
        self.received = []

    def send(self, data):
        self.received.append(data)
        return True


def decode(data):
    return proto.FrameParser().feed(data)


def test_replies_go_to_the_right_client_with_the_original_sequence_number():
    bridge = Bridge()
    bridge.serial = FakeSerial()
    a, b = FakeClient("a"), FakeClient("b")
    bridge.add_client(a)
    bridge.add_client(b)
    bridge.from_client(a, proto.make_command(1, 1, 1, 0))     # both clients use seq 1
    bridge.from_client(b, proto.make_command(1, 3, 4, 0))
    seq_a = decode(bridge.serial.sent[0])[0].seq
    seq_b = decode(bridge.serial.sent[1])[0].seq
    assert seq_a != seq_b
    bridge.from_serial(proto.make_ack(seq_b, 3, 4))
    assert decode(b.received[0]) == [proto.make_ack(1, 3, 4)]
    assert a.received == []


def test_client_gets_a_nack_when_the_microcontroller_is_unreachable():
    bridge = Bridge()
    bridge.serial = FakeSerial(connected=False)
    client = FakeClient("a")
    bridge.add_client(client)
    bridge.from_client(client, proto.make_command(6, 1, 1, 0))
    assert decode(client.received[0]) == [proto.make_nack(6, proto.E_NO_DEVICE)]


def test_unmatched_reply_is_ignored():
    bridge = Bridge()
    bridge.serial = FakeSerial()
    bridge.from_serial(proto.make_pong(99))       # nobody asked: must not raise


def test_client_bridge_and_simulated_device_end_to_end():
    bridge = Bridge()
    link = SerialLink(SimulatedDevice, bridge.from_serial, reconnect_s=0.2, settle_s=0.0)
    bridge.serial = link
    server = BridgeServer(("127.0.0.1", 0), bridge, idle_timeout=5.0)   # port 0 = any free port
    threading.Thread(target=server.serve_forever, daemon=True).start()
    link.start()

    bus = EventBus()
    results = bus.subscribe(PayloadResult)
    statuses = bus.subscribe(PayloadLinkStatus)
    settings = {
        "host": "127.0.0.1", "port": server.server_address[1], "connect_timeout_s": 1.0,
        "reply_timeout_s": 1.0, "heartbeat_s": 0.2, "heartbeat_timeout_s": 2.0,
        "backoff_min_s": 0.1, "backoff_max_s": 0.5, "buttons": {},
    }
    client = MnfltyClient(bus, settings)
    client.start()
    try:
        online = False
        end = time.monotonic() + 5
        while not online and time.monotonic() < end:
            try:
                online = statuses.get(timeout=0.2).connected
            except queue.Empty:
                continue
        assert online, "the client never reached the simulated microcontroller"

        bus.publish(PayloadRequest("gripper_a", "open"))
        result = results.get(timeout=3)
        assert result.success and result.label == "gripper_a open"
    finally:
        client.stop()
        link.stop()
        server.shutdown()
        server.server_close()
        client.join(timeout=2)