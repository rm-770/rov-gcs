"""'Press the input you want to bind' detection (R7). Pure logic, fed by RawInput events."""

from dataclasses import dataclass

AXIS_THRESHOLD = 0.6      # how far an axis must move from where it started to count


@dataclass(frozen=True)
class LearnResult:
    raw: str              # e.g. "axis_3", "button_0", "key_w"
    kind: str             # "axis" or "button"
    rest_value: float     # an axis's value before it moved (-1.0 means a trigger)


class LearnDetector:
    """Watches raw input until the operator moves or presses something of the wanted kind."""

    def __init__(self, want, axis_threshold=AXIS_THRESHOLD):
        if want not in ("axis", "button"):
            raise ValueError("want must be 'axis' or 'button'")
        self._want = want
        self._threshold = axis_threshold
        self._baseline = None     # axis values when learning started (set on the first feed)
        self._ignore = set()      # buttons already held at the start: ignored until released

    def feed(self, raw_axes, raw_buttons):
        """Give it one RawInput's contents. Returns a LearnResult once, else None."""
        down = {name for name, pressed in raw_buttons.items() if pressed}
        if self._baseline is None:
            self._baseline = dict(raw_axes)     # the first reading is the "at rest" picture
            self._ignore = down
            return None
        self._ignore &= down                    # a released button becomes bindable again

        if self._want == "button":
            for name in sorted(down - self._ignore):
                return LearnResult(name, "button", 0.0)
            return None

        for name, value in sorted(raw_axes.items()):
            # setdefault: an axis that appears later (pad plugged in) starts from its first value
            rest = self._baseline.setdefault(name, value)
            if abs(value - rest) >= self._threshold:
                return LearnResult(name, "axis", rest)
        return None