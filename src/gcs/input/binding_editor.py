"""Edits a mapping profile's bindings (R6) and finds conflicts (R9). No GUI code."""

import copy
from dataclasses import dataclass

from gcs.input.actions import AXIS_ACTIONS, button_actions, kind_of
from gcs.input.mapping import Mapping


@dataclass
class Entry:
    """One binding: a raw input feeding an action."""

    raw: str
    action: str
    kind: str                       # "axis" or "button"
    invert: bool = False
    trigger: bool = False
    deadzone: float | None = None
    scale: float = 1.0


class BindingEditor:
    def __init__(self, data, payload_actions=()):
        self._base = copy.deepcopy(data)          # keeps name, controllers, dead-zone, ...
        self._payload_actions = tuple(payload_actions)
        self._entries = self._read(data)
        self._saved = self._fingerprint()

    @staticmethod
    def _read(data):
        entries = []
        try:
            for raw, b in data.get("axes", {}).items():
                entries.append(Entry(
                    raw, b["action"], "axis", b.get("invert", False), b.get("trigger", False),
                    b.get("deadzone"), b.get("scale", 1.0),
                ))
            for raw, action in data.get("buttons", {}).items():
                entries.append(Entry(raw, action, "button"))
        except (KeyError, TypeError, AttributeError) as exc:
            raise ValueError(f"invalid profile: {exc!r}") from exc
        return entries

    def _fingerprint(self):
        return sorted(repr(entry) for entry in self._entries)

    @property
    def dirty(self):
        """True if there are unsaved changes."""
        return self._fingerprint() != self._saved

    def mark_saved(self):
        self._saved = self._fingerprint()

    # ------------------------------------------------------------------ queries

    def actions(self):
        """Every action to show: the catalogue first, then any extra ones found in the profile."""
        ordered = list(AXIS_ACTIONS) + list(button_actions(self._payload_actions))
        extras = sorted({e.action for e in self._entries} - set(ordered))
        return ordered + extras

    def kind_for(self, action):
        for entry in self._entries:
            if entry.action == action:
                return entry.kind
        return kind_of(action)

    def inputs_for(self, action):
        return [e for e in self._entries if e.action == action]

    def conflicts(self):
        """{raw input: (actions...)} for every input bound to more than one action (R9)."""
        by_raw = {}
        for entry in self._entries:
            by_raw.setdefault(entry.raw, set()).add(entry.action)
        return {raw: tuple(sorted(a)) for raw, a in sorted(by_raw.items()) if len(a) > 1}

    def warnings(self):
        return [
            f"{raw} is bound to {len(actions)} actions: {', '.join(actions)}"
            for raw, actions in self.conflicts().items()
        ]

    # ------------------------------------------------------------------ edits

    def bind(self, action, raw, kind, rest_value=0.0):
        """Bind `raw` to `action`. An axis action has one input (rebinding replaces it and keeps
        its invert/scale/dead-zone); a button action may have several (pad button OR key)."""
        if kind != self.kind_for(action):
            raise ValueError(f"'{action}' needs a {self.kind_for(action)} input, not a {kind}")
        existing = self.inputs_for(action)
        if kind == "axis":
            entry = Entry(raw, action, "axis", trigger=rest_value < -0.9)   # rests at -1: trigger
            if existing:
                old = existing[0]
                entry.invert, entry.deadzone, entry.scale = old.invert, old.deadzone, old.scale
            self._entries = [e for e in self._entries if e.action != action]
            self._entries.append(entry)
        elif not any(e.raw == raw for e in existing):
            self._entries.append(Entry(raw, action, "button"))

    def unbind(self, action):
        self._entries = [e for e in self._entries if e.action != action]

    def set_invert(self, action, value):
        for entry in self.inputs_for(action):
            entry.invert = value

    # ------------------------------------------------------------------ output

    def to_dict(self):
        """The profile as plain data. Raises ValueError if conflicts exist or it is invalid."""
        if self.conflicts():
            raise ValueError("fix the conflicting bindings before saving")
        data = copy.deepcopy(self._base)
        axes = {}
        for entry in self._entries:
            if entry.kind != "axis":
                continue
            binding = {"action": entry.action, "invert": entry.invert}
            if entry.scale != 1.0:
                binding["scale"] = entry.scale
            if entry.deadzone is not None:
                binding["deadzone"] = entry.deadzone
            if entry.trigger:
                binding["trigger"] = True
            axes[entry.raw] = binding
        data["axes"] = axes
        data["buttons"] = {e.raw: e.action for e in self._entries if e.kind == "button"}
        Mapping.from_dict(data)      # raises ValueError if the result would not load
        return data