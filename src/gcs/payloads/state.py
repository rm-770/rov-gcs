"""What the GUI shows for each payload. Pure logic with an injectable clock."""

import time
from dataclasses import dataclass
from typing import ClassVar

from tether import mnflty as proto


@dataclass(frozen=True)
class PayloadState:
    text: str
    running: bool = False
    failed: bool = False


class PayloadTracker:
    """Turns PayloadResults into a display state. Shows ACKNOWLEDGED state: the protocol has no
    sensor feedback, so 'open' means the Arduino accepted and ran an open command."""

    VERBS: ClassVar[dict] = {"open": "OPENING", "close": "CLOSING", "on": "ON"}

    def __init__(self, arg_for=None, clock=time.monotonic):
        self._arg_for = dict(arg_for or {})      # (payload, action) -> run time in 0.1 s
        self._clock = clock
        self._info = {name: {"action": None, "until": None, "error": None}
                      for name in proto.PAYLOAD_IDS}

    def arg_for(self, payload, action):
        """The run time the GUI and the button bindings use for this payload action."""
        return self._arg_for.get((payload, action), 0)

    def on_result(self, label, success, detail=""):
        parts = label.split(" ", 1)             # labels look like "pump_a on"
        if len(parts) != 2 or parts[0] not in self._info:
            return                              # e.g. "heartbeat": not ours
        payload, action = parts
        info = self._info[payload]
        if not success:
            info["error"] = detail or "failed"
            return
        info["error"], info["action"] = None, action
        if proto.ACTION_IDS.get(action) in proto.STOP_ACTIONS:
            info["until"] = None
        else:
            run = proto.run_time_s(proto.PAYLOAD_IDS[payload], self.arg_for(payload, action))
            info["until"] = self._clock() + run   # the Arduino stops it by itself after this

    def snapshot(self, now=None):
        now = self._clock() if now is None else now
        states = {}
        for payload, info in self._info.items():
            running = info["until"] is not None and now < info["until"]
            if info["error"]:
                states[payload] = PayloadState(f"FAILED ({info['error']})", failed=True)
            elif running:
                left = info["until"] - now
                verb = self.VERBS.get(info["action"], info["action"].upper())
                states[payload] = PayloadState(f"{verb} ({left:.0f} s left)", running=True)
            elif info["action"] is None:
                states[payload] = PayloadState("idle")
            elif payload.startswith("pump"):
                states[payload] = PayloadState("OFF")
            else:
                states[payload] = PayloadState(f"idle (last: {info['action']})")
        return states