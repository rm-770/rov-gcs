"""Turns button presses into payload requests. Pure logic, easy to test."""

from gcs.core.events import PayloadRequest
from tether import mnflty as proto


def parse_binding(text):
    """'pump_a on 50' -> PayloadRequest. Raises ValueError at startup, not mid-dive."""
    parts = text.split()
    if len(parts) not in (2, 3):
        raise ValueError(f"binding {text!r} must be '<payload> <action> [arg]'")
    arg = int(parts[2]) if len(parts) == 3 else 0
    if not 0 <= arg <= 255:
        raise ValueError(f"binding {text!r}: arg must be 0..255")
    proto.lookup(parts[0], parts[1])        # validates the payload/action pair
    return PayloadRequest(parts[0], parts[1], arg)


class ButtonControls:
    """Fires a request once per press of a bound button (not repeatedly while held)."""

    def __init__(self, bindings):
        # bindings: {"gripper_open": "gripper_a open", ...} from the config file
        self._requests = {name: parse_binding(text) for name, text in bindings.items()}
        self._previous = set()      # buttons that were down at the last update

    def update(self, buttons):
        """Return the PayloadRequests for buttons that were JUST pressed."""
        now = {name for name, pressed in buttons.items() if pressed}
        fresh = now - self._previous
        self._previous = now
        return [self._requests[name] for name in sorted(fresh) if name in self._requests]