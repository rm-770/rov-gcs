import logging
import socket

import pytest

from gcs.admin.health import probe
from gcs.core.eventbus import EventBus
from gcs.core.events import Alert
from gcs.gui.inbox import Inbox
from gcs.gui.layout import grid_position
from gcs.gui.logbuffer import QueueLogHandler


def test_inbox_delivers_events_to_handlers():
    bus, got = EventBus(), []
    inbox = Inbox(bus)
    inbox.listen(Alert, got.append)
    bus.publish(Alert("info", "hello"))
    inbox.poll()
    assert got == [Alert("info", "hello")]


def test_inbox_poll_is_bounded_so_a_flood_cannot_freeze_the_gui():
    bus, got = EventBus(), []
    inbox = Inbox(bus)
    inbox.listen(Alert, got.append, maxsize=100)
    for i in range(50):
        bus.publish(Alert("info", str(i)))
    inbox.poll(limit=10)
    assert len(got) == 10
    inbox.poll(limit=10)
    assert len(got) == 20


def test_grid_positions_for_a_2x2_grid():
    assert [grid_position(i, 2) for i in range(4)] == [(0, 0), (0, 1), (1, 0), (1, 1)]
    with pytest.raises(ValueError):
        grid_position(0, 0)


def test_log_handler_queues_records_and_never_blocks_when_full():
    handler = QueueLogHandler(maxsize=1)
    log = logging.getLogger("test.gui.handler")
    log.propagate = False
    log.addHandler(handler)
    log.setLevel(logging.DEBUG)
    log.warning("first")
    log.warning("second")                              # queue is full: dropped, no exception
    level, text = handler.records.get_nowait()
    assert level == logging.WARNING and "first" in text
    log.removeHandler(handler)


def test_probe_reaches_a_listening_server():
    server = socket.socket()
    server.bind(("127.0.0.1", 0))
    server.listen(1)
    try:
        reachable, _ = probe("127.0.0.1", server.getsockname()[1], timeout=3.0)
    finally:
        server.close()
    assert reachable


def test_a_refused_connection_still_means_the_host_is_up():
    probe_socket = socket.socket()
    probe_socket.bind(("127.0.0.1", 0))
    port = probe_socket.getsockname()[1]
    probe_socket.close()                               # nothing listens on this port now
    reachable, detail = probe("127.0.0.1", port, timeout=3.0)
    assert reachable and "not running" in detail