"""The catalogue of actions an input can be bound to (R6)."""

# Analogue actions: bound to a stick or trigger.
AXIS_ACTIONS = ("surge", "sway", "heave", "yaw", "tilt_up", "tilt_down")

# Digital versions of the motion axes, so keyboard keys can drive the vehicle (see vehicle/motion.py).
MOTION_KEYS = (
    "surge_forward", "surge_backward", "sway_right", "sway_left",
    "heave_up", "heave_down", "yaw_right", "yaw_left",
)

# Vehicle commands handled by the MAVLink link.
VEHICLE_ACTIONS = ("arm", "disarm", "mode_manual", "mode_stabilize", "mode_depth_hold")


def button_actions(payload_actions=()):
    """All on/off actions. Payload actions come from the config (payloads.buttons)."""
    return MOTION_KEYS + VEHICLE_ACTIONS + tuple(payload_actions)


def kind_of(action):
    """'axis' for analogue actions, 'button' for everything else."""
    return "axis" if action in AXIS_ACTIONS else "button"