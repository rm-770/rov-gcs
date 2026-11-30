import logging
import queue
import threading

log = logging.getLogger(__name__)


class EventBus:
    def __init__(self):
        self._subscribers = {}          # event type -> list of queues
        self._lock = threading.Lock()   # protects _subscribers
        self._drops = {}                # queue id -> how many events it has dropped

    def subscribe(self, event_type, maxsize=100):
        """Return a new Queue that will receive every event of event_type."""
        
        q = queue.Queue(maxsize=maxsize)
        with self._lock:
            self._subscribers.setdefault(event_type, []).append(q)
        return q

    def publish(self, event):
        """Put the event into the queue of every subscriber of its type."""

        with self._lock:
            queues = list(self._subscribers.get(type(event), []))
  
        for q in queues:
            try:
                q.put_nowait(event)
            except queue.Full:
                self._report_drop(q, event)

    def _report_drop(self, q, event):
        """Log the first drop on a queue, then only every 500th, so logs stay readable."""
        with self._lock:
            count = self._drops.get(id(q), 0) + 1
            self._drops[id(q)] = count
        if count == 1 or count % 500 == 0:
            log.warning(
                "Event queue for %s is full; %d event(s) dropped so far",
                type(event).__name__,
                count,
            )

def drain(q):
    """Yield everything currently waiting in a queue, without ever blocking."""
    while True:
        try:
            yield q.get_nowait()
        except queue.Empty:
            return