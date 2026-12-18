"""How the GUI thread receives events: it POLLS queues. No other thread touches the GUI."""

from itertools import islice

from gcs.core.eventbus import drain


class Inbox:
    def __init__(self, bus):
        self._bus = bus
        self._listeners = []      # (queue, handler) pairs, in registration order

    def listen(self, event_type, handler, maxsize=200):
        """Subscribe now (on the main thread, so nothing is missed) and call handler on poll()."""
        self._listeners.append((self._bus.subscribe(event_type, maxsize), handler))

    def poll(self, limit=200):
        """Deliver waiting events. At most `limit` per queue per call, so a flood of events can
        never freeze the window: the rest simply waits for the next tick."""
        for q, handler in self._listeners:
            for event in islice(drain(q), limit):
                handler(event)