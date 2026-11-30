"""Track commands until the vehicle confirms them (R21)."""

import time
from collections.abc import Callable
from dataclasses import dataclass

from gcs.core.events import CommandResult

# Values of MAV_RESULT, the "result" field of a COMMAND_ACK.
RESULT_ACCEPTED = 0
RESULT_IN_PROGRESS = 5
RESULT_NAMES = {
    0: "accepted",
    1: "temporarily rejected",
    2: "denied",
    3: "unsupported",
    4: "failed",
    5: "in progress",
}


@dataclass
class _Pending:
    """One command we sent and have not yet seen confirmed."""

    label: str
    command_id: int
    deadline: float
    state_check: Callable   # state_check(armed, mode) -> True if the heartbeat proves success


class CommandTracker:
    """Matches COMMAND_ACKs and heartbeat state to the commands we sent."""

    def __init__(self, timeout, clock=time.monotonic):
        self._timeout = timeout
        self._clock = clock
        self._pending = []

    def add(self, label, command_id, state_check):
        """Remember a command that was just sent."""
        self._pending.append(
            _Pending(label, command_id, self._clock() + self._timeout, state_check)
        )

    def on_ack(self, command_id, result):
        """Handle a COMMAND_ACK. Returns a list of CommandResult (usually 0 or 1)."""
        finished = []
        for item in list(self._pending):   # list() copy: we remove from the original
            if item.command_id != command_id:
                continue
            if result == RESULT_IN_PROGRESS:
                continue                    # the vehicle is working on it, keep waiting
            self._pending.remove(item)
            detail = RESULT_NAMES.get(result, f"result {result}")
            finished.append(CommandResult(item.label, result == RESULT_ACCEPTED, detail))
        return finished

    def on_state(self, armed, mode):
        """Handle a heartbeat: the vehicle's actual state can confirm a command too."""
        finished = []
        for item in list(self._pending):
            if item.state_check(armed, mode):
                self._pending.remove(item)
                finished.append(CommandResult(item.label, True, "confirmed by heartbeat"))
        return finished

    def expire(self):
        """Give up on commands the vehicle never answered. Returns failure results."""
        now = self._clock()
        finished = []
        for item in list(self._pending):
            if now > item.deadline:
                self._pending.remove(item)
                finished.append(CommandResult(item.label, False, "no response from vehicle"))
        return finished