"""Turns events into status rows with colour levels. Pure logic: the widgets only render it."""

import time
from collections import namedtuple

from gcs.admin.client import CONNECTION_FAILED

OK, WARN, BAD, UNKNOWN = "ok", "warn", "bad", "unknown"
COLORS = {OK: "#2e9e44", WARN: "#d99a00", BAD: "#d13b3b", UNKNOWN: "#888888"}

Row = namedtuple("Row", "name level text")


class StatusBoard:
    TELEMETRY_STALE_S = 5.0     # no telemetry for this long = the numbers cannot be trusted
    ALERT_SHOWN_S = 15.0        # how long the red banner stays up

    def __init__(self, camera_ids, clock=time.monotonic):
        self._clock = clock
        self._links = {
            "Tether": Row("Tether", UNKNOWN, "waiting"),
            "MAVLink": Row("MAVLink", UNKNOWN, "waiting"),
            "MNFLTY": Row("MNFLTY", UNKNOWN, "waiting"),
            "Admin": Row("Admin", UNKNOWN, "waiting"),
            "Controller": Row("Controller", UNKNOWN, "waiting"),
            "Profile": Row("Profile", UNKNOWN, "-"),
        }
        self._cameras = {cid: Row(f"Camera {cid}", UNKNOWN, "waiting") for cid in camera_ids}
        self._telemetry = None
        self._telemetry_at = 0.0
        self._alert = None
        self._alert_at = 0.0

    # ------------------------------------------------------------------ event handlers

    def on_tether(self, event):
        self._links["Tether"] = Row("Tether", OK if event.reachable else BAD, event.detail)

    def on_vehicle(self, event):
        text = event.detail or ("connected" if event.connected else "heartbeat lost")
        self._links["MAVLink"] = Row("MAVLink", OK if event.connected else BAD, text)

    def on_payload(self, event):
        text = event.detail or ("online" if event.connected else "down")
        self._links["MNFLTY"] = Row("MNFLTY", OK if event.connected else BAD, text)

    def on_admin(self, event):
        # A refusal ("authentication failed") still proves the link works; only a failure to
        # REACH the server marks the admin link as down.
        if event.output.startswith(CONNECTION_FAILED):
            self._links["Admin"] = Row("Admin", BAD, "unreachable")
        else:
            self._links["Admin"] = Row("Admin", OK, "responding")

    def on_camera(self, event):
        level, text = (OK, "online") if event.online else (BAD, "OFFLINE")
        self._cameras[event.camera_id] = Row(f"Camera {event.camera_id}", level, text)

    def on_controller(self, name, connected):
        self._links["Controller"] = Row(
            "Controller", OK if connected else WARN, name if connected else "disconnected"
        )

    def on_profile(self, name):
        self._links["Profile"] = Row("Profile", OK, name)

    def on_telemetry(self, telemetry):
        self._telemetry = telemetry
        self._telemetry_at = self._clock()

    def on_alert(self, alert):
        self._alert = alert
        self._alert_at = self._clock()

    # ------------------------------------------------------------------ views

    def link_rows(self):
        return list(self._links.values()) + list(self._cameras.values())

    def vehicle_rows(self, now=None):
        now = self._clock() if now is None else now
        t = self._telemetry
        if t is None or now - self._telemetry_at > self.TELEMETRY_STALE_S:
            return [Row("Telemetry", BAD if t is not None else UNKNOWN, "no data")]
        armed = "?" if t.armed is None else ("ARMED" if t.armed else "disarmed")
        rows = [
            Row("Armed", WARN if t.armed else OK, armed),
            Row("Mode", OK, t.mode),
            Row("Depth", OK, "?" if t.depth_m is None else f"{t.depth_m:.2f} m"),
        ]
        if t.battery_pct is None and t.battery_v is None:
            rows.append(Row("Battery", UNKNOWN, "?"))
        else:
            level = OK
            if t.battery_pct is not None:
                level = BAD if t.battery_pct < 20 else WARN if t.battery_pct < 40 else OK
            volts = "" if t.battery_v is None else f"{t.battery_v:.1f} V"
            pct = "" if t.battery_pct is None else f"({t.battery_pct} %)"
            rows.append(Row("Battery", level, f"{volts} {pct}".strip()))
        if t.roll_deg is None:
            rows.append(Row("Attitude", UNKNOWN, "?"))
        else:
            rows.append(Row("Attitude", OK,
                            f"R {t.roll_deg:.0f}  P {t.pitch_deg:.0f}  Y {t.yaw_deg:.0f}"))
        return rows

    def active_alert(self, now=None):
        """The most recent alert if it is still fresh, else None."""
        now = self._clock() if now is None else now
        if self._alert is not None and now - self._alert_at <= self.ALERT_SHOWN_S:
            return self._alert
        return None