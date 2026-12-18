import time
from dataclasses import dataclass, field


@dataclass(frozen=True)
class ControllerConnected:
    name: str


@dataclass(frozen=True)
class ControllerDisconnected:
    name: str


@dataclass(frozen=True)
class InputState:
    """One snapshot of all input, produced at every sampling tick."""
    axes: dict          # e.g. {"left_x": 0.0, "left_y": -0.4}
    buttons: dict       # e.g. {"a": True}
    hat: tuple = (0, 0)
    timestamp: float = field(default_factory=time.monotonic)

@dataclass(frozen=True)
class LoadProfileRequest:
    """Ask the profile manager to switch to the named profile (from the GUI, a script, ...)."""

    name: str


@dataclass(frozen=True)
class ProfileChanged:
    """A profile became active. `data` is the profile as a plain dict (JSON-compatible)."""

    name: str
    data: dict

@dataclass(frozen=True)
class ArmRequest:
    """Ask the vehicle link to arm (True) or disarm (False)."""

    arm: bool


@dataclass(frozen=True)
class ModeRequest:
    """Ask the vehicle link to switch flight mode, e.g. "MANUAL" or "ALT_HOLD"."""

    mode: str


@dataclass(frozen=True)
class CommandResult:
    """The outcome of an arm/disarm/mode command, confirmed (or not) by the vehicle (R21)."""

    label: str            # human-readable, e.g. "arm" or "mode MANUAL"
    success: bool
    detail: str = ""


@dataclass(frozen=True)
class LinkStatus:
    """Heartbeat status (R20): did the vehicle link come up or go down?"""

    connected: bool
    detail: str = ""


@dataclass(frozen=True)
class Telemetry:
    """A snapshot of vehicle state (R23). None means 'not known yet'."""

    armed: bool | None = None
    mode: str = "UNKNOWN"
    depth_m: float | None = None    # metres below the surface (positive = deeper)
    battery_v: float | None = None
    battery_pct: int | None = None
    roll_deg: float | None = None
    pitch_deg: float | None = None
    yaw_deg: float | None = None
    timestamp: float = field(default_factory=time.monotonic)

@dataclass(frozen=True)
class Alert:
    """Something the operator must see (R24). The GUI will display these in Phase 4."""

    level: str      # "info" or "critical"
    message: str


@dataclass(frozen=True)
class AdminRequest:
    """Ask the bottomside admin server to do something (R33, R34)."""

    command: str                  # status, reboot, poweroff, restart_service
    service: str | None = None    # only used by restart_service


@dataclass(frozen=True)
class AdminResponse:
    """The admin server's reply to an AdminRequest."""

    command: str
    service: str | None
    ok: bool
    output: str

@dataclass(frozen=True)
class PayloadRequest:
    """Ask the MNFLTY client to run an action on a payload, e.g. gripper_a / open."""

    payload: str          # gripper_a, gripper_b, pump_a or pump_b
    action: str           # open, close, stop, on or off
    arg: int = 0          # run time in 0.1 s units; 0 means "use the payload's default"


@dataclass(frozen=True)
class PayloadResult:
    """The outcome of a payload command (acknowledged, refused, or no reply)."""

    label: str
    success: bool
    detail: str = ""


@dataclass(frozen=True)
class PayloadLinkStatus:
    """connected is True only when the WHOLE chain works: GCS -> bridge -> microcontroller."""

    connected: bool
    detail: str = ""


# eq=False: comparing two events would compare numpy arrays, which is ambiguous and slow.
@dataclass(frozen=True, eq=False)
class CameraFrame:
    """One decoded camera image (R30). Treat `image` as READ-ONLY: many modules share it."""

    camera_id: int
    image: object         # a numpy array, BGR, shape (height, width, 3)
    fps: float            # frames received during the last second
    latency_ms: float | None   # delay above the best case recently seen (see LatencyEstimator)
    dropped: int          # frames replaced before they could be decoded (R32)
    frame_id: int
    timestamp: float = field(default_factory=time.monotonic)


@dataclass(frozen=True)
class CameraStatus:
    """A camera came online or went offline (R32)."""

    camera_id: int
    online: bool
    detail: str = ""

@dataclass(frozen=True)
class RawInput:
    """Merged device readings BEFORE the mapping is applied. Used by the GUI's learn mode (R7)."""

    axes: dict
    buttons: dict


@dataclass(frozen=True)
class TetherStatus:
    """Is the bottomside computer reachable over the tether? (R12)"""

    reachable: bool
    detail: str = ""