"""Turn operator actions into MANUAL_CONTROL values (R22). Pure functions, no I/O."""

# What to send when we want the vehicle to hold still: x, y, z, r.
# z (heave) is 0..1000 on ArduSub with 500 as neutral; the others are -1000..1000.
NEUTRAL = (0, 0, 500, 0)

# For each motion axis: (button action that pushes it positive, button action that pushes it
# negative). This is how keyboard keys drive the vehicle: profile maps key_w -> surge_forward.
_DIGITAL = {
    "surge": ("surge_forward", "surge_backward"),
    "sway": ("sway_right", "sway_left"),
    "heave": ("heave_up", "heave_down"),
    "yaw": ("yaw_right", "yaw_left"),
}


def _clamp(value, low=-1.0, high=1.0):
    """Limit value to the range [low, high]."""
    return max(low, min(high, value))


def _axis(axes, buttons, name):
    """Combine a stick value and a pair of keys into one number in [-1, 1]."""
    positive, negative = _DIGITAL[name]
    value = axes.get(name, 0.0)       # a missing axis counts as 0, the safe value
    if buttons.get(positive):
        value += 1.0
    if buttons.get(negative):
        value -= 1.0
    return _clamp(value)


def to_manual_control(axes, buttons, gain=1.0):
    """Return integer (x, y, z, r) for MANUAL_CONTROL.

    gain (0..1) limits the maximum thrust, handy while learning to drive.
    """
    gain = _clamp(gain, 0.0, 1.0)
    surge = _axis(axes, buttons, "surge") * gain
    sway = _axis(axes, buttons, "sway") * gain
    heave = _axis(axes, buttons, "heave") * gain
    yaw = _axis(axes, buttons, "yaw") * gain
    # Heave is shifted by 500 because its neutral is the middle of 0..1000.
    return round(surge * 1000), round(sway * 1000), round(500 + heave * 500), round(yaw * 1000)


class EdgeDetector:
    """Reports buttons that were JUST pressed, so holding a button acts only once."""

    def __init__(self):
        self._previous = set()   # names that were down at the last update

    def update(self, buttons):
        """Return the set of action names that went from released to pressed."""
        now = {name for name, pressed in buttons.items() if pressed}
        fresh = now - self._previous
        self._previous = now
        return fresh