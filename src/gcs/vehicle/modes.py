"""ArduSub flight-mode numbers (R21)."""

# ArduSub identifies each flight mode by a "custom mode" number inside the HEARTBEAT.
# Note: QGroundControl's "Depth Hold" is called ALT_HOLD in the firmware.
MODE_IDS = {
    "STABILIZE": 0,
    "ACRO": 1,
    "ALT_HOLD": 2,
    "AUTO": 3,
    "GUIDED": 4,
    "CIRCLE": 7,
    "SURFACE": 9,
    "POSHOLD": 16,
    "MANUAL": 19,
}

# The reverse lookup, built once: number -> name.
_MODE_NAMES = {number: name for name, number in MODE_IDS.items()}


def mode_name(custom_mode):
    """Turn a heartbeat's custom-mode number into a readable name."""
    # A mode we do not know still gets a printable name instead of crashing.
    return _MODE_NAMES.get(custom_mode, f"MODE_{custom_mode}")