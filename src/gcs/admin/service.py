"""A thread that turns AdminRequest events into admin-server calls (R33)."""

import queue
import threading

from gcs.core.events import AdminRequest, AdminResponse


class AdminService(threading.Thread):
    def __init__(self, bus, client):
        super().__init__(name="AdminService", daemon=True)
        self._bus = bus
        self._client = client
        self._stop_event = threading.Event()
        self._requests = bus.subscribe(AdminRequest, maxsize=10)


    def run(self):
        while not self._stop_event.is_set():
            try:
                # Wait up to 0.2 s, so stop() is noticed quickly.
                event = self._requests.get(timeout=0.2)
            except queue.Empty:
                continue
            # This call blocks while the server works. That is why it lives on its own
            # thread: the sampler, the link and the GUI are never held up by it.
            reply = self._client.request(event.command, event.service)
            self._bus.publish(
                AdminResponse(
                    command=event.command,
                    service=event.service,
                    ok=bool(reply.get("ok")),
                    output=str(reply.get("output", "")),
                )
            )
    def stop(self):
        self._stop_event.set()
        self._client.abort()   # a request blocked on the network ends at once