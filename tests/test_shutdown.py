import socket
import threading
import time

from gcs.admin.client import AdminClient
from gcs.admin.health import HealthMonitor
from gcs.admin.service import AdminService
from gcs.core.eventbus import EventBus
from gcs.core.eventlog import EventLogger
from gcs.core.lifecycle import shutdown
from gcs.input.mapping import Mapping
from gcs.input.profiles import ProfileManager, ProfileStore
from gcs.input.sampler import InputSampler
from gcs.payloads.client import MnfltyClient
from gcs.vehicle.link import MavlinkLink
from gcs.video.receiver import VideoViewer


def free_port(kind):
    """A port nobody is using right now."""
    sock = socket.socket(socket.AF_INET, kind)
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    return port


class FakeDevice:
    def __init__(self):
        self.closed = False

    def read(self):
        return {"axes": {"axis_0": 0.0}, "buttons": {}, "hat": (0, 0)}

    def close(self):
        self.closed = True


def test_every_module_stops_and_leaves_no_threads_behind(tmp_path):
    before = {t.ident for t in threading.enumerate()}
    bus = EventBus()
    store = ProfileStore(tmp_path)
    store.save(Mapping(name="default"))
    device = FakeDevice()
    tcp_port = free_port(socket.SOCK_STREAM)     # nothing listens here: connections are refused

    threads = [
        EventLogger(bus),
        ProfileManager(bus, store, "default"),
        InputSampler(bus, 50, devices=[device]),
        MavlinkLink(bus, {
            "connection": f"udpin:127.0.0.1:{free_port(socket.SOCK_DGRAM)}",
            "control_rate_hz": 20, "gain": 0.5, "mode_buttons": {},
            "input_timeout_s": 0.5, "heartbeat_timeout_s": 3.0, "command_timeout_s": 3.0,
        }),
        AdminService(bus, AdminClient("127.0.0.1", tcp_port, "t", 2.0)),
        HealthMonitor(bus, "127.0.0.1", tcp_port, probe_s=0.2, status_every_s=0.2),
        MnfltyClient(bus, {
            "host": "127.0.0.1", "port": tcp_port, "connect_timeout_s": 0.5,
            "reply_timeout_s": 1.0, "heartbeat_s": 0.2, "heartbeat_timeout_s": 2.0,
            "backoff_min_s": 0.1, "backoff_max_s": 0.4, "buttons": {},
        }),
        VideoViewer(bus, {"port": free_port(socket.SOCK_DGRAM), "cameras": [0, 1],
                          "offline_after_s": 2.0}),
    ]
    for thread in threads:
        thread.start()
    time.sleep(1.0)                              # let everything run and fail to connect

    stragglers = shutdown(threads, [device], timeout=5.0)

    assert stragglers == []
    assert device.closed
    leftover = [t.name for t in threading.enumerate() if t.ident not in before and t.is_alive()]
    assert leftover == []