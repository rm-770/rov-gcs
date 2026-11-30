"""Failsafe timing (R24). The clock is injectable so tests need no real waiting."""

import time


class FailsafeMonitor:
    """Decides whether control is safe, from how recently we heard from input and vehicle."""

    def __init__(self, input_timeout, link_timeout, clock=time.monotonic):
        self._clock = clock
        self._input_timeout = input_timeout    # seconds without InputState before failsafe
        self._link_timeout = link_timeout      # seconds without HEARTBEAT before failsafe
        # Start the input timer now, so there is a grace period while threads start up.
        self._last_input = clock()
        # No heartbeat yet means no link, which is true until the vehicle first speaks.
        self._last_heartbeat = None

    def note_input(self):
        """Call whenever a fresh InputState arrives."""
        self._last_input = self._clock()

    def note_heartbeat(self):
        """Call whenever the vehicle's heartbeat arrives."""
        self._last_heartbeat = self._clock()

    def link_ok(self):
        if self._last_heartbeat is None:
            return False
        return self._clock() - self._last_heartbeat <= self._link_timeout

    def input_ok(self):
        return self._clock() - self._last_input <= self._input_timeout

    def reason(self):
        """None if everything is fine, otherwise a short text saying what is wrong."""
        if not self.link_ok():
            return "no heartbeat from vehicle"
        if not self.input_ok():
            return "operator input lost"
        return None