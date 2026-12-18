"""The MAVLink link thread (R20 to R24): heartbeat, control, commands, telemetry, failsafe.

This thread is the ONLY code that touches the pymavlink connection, because pymavlink
connections are not thread-safe (R15). Everything else talks to it through the event bus.
"""

import logging
import math
import threading
import time

from pymavlink import mavutil

from gcs.core.eventbus import drain
from gcs.core.events import (
    Alert,
    ArmRequest,
    CommandResult,
    InputState,
    LinkStatus,
    ModeRequest,
    Telemetry,
)
from gcs.vehicle.commands import CommandTracker
from gcs.vehicle.failsafe import FailsafeMonitor
from gcs.vehicle.modes import MODE_IDS, mode_name
from gcs.vehicle.motion import NEUTRAL, EdgeDetector, to_manual_control

log = logging.getLogger(__name__)
mavlink = mavutil.mavlink   # the constants (MAV_CMD_..., MAV_TYPE_...) live here


class MavlinkLink(threading.Thread):
    def __init__(self, bus, settings):
        super().__init__(name="MavlinkLink", daemon=True)
        self._bus = bus
        self._url = settings["connection"]               # e.g. "udpin:0.0.0.0:14550"
        self._period = 1.0 / settings["control_rate_hz"]  # seconds between MANUAL_CONTROLs
        self._gain = settings["gain"]
        # Which button action selects which flight mode, e.g. {"mode_manual": "MANUAL"}.
        self._mode_buttons = dict(settings["mode_buttons"])
        self._failing = set()          # steps currently failing, so each error is logged once

        # Subscribe here, in the main thread, so no early event is missed.
        self._input_q = bus.subscribe(InputState, maxsize=200)
        self._arm_q = bus.subscribe(ArmRequest, maxsize=10)
        self._mode_q = bus.subscribe(ModeRequest, maxsize=10)

        self._stop_event = threading.Event()
        self._failsafe = FailsafeMonitor(settings["input_timeout_s"], settings["heartbeat_timeout_s"])
        self._tracker = CommandTracker(settings["command_timeout_s"])
        self._edges = EdgeDetector()

        self._conn = None            # the pymavlink connection, created inside run()
        self._vehicle_sys = None     # system id of the flight controller, learned from heartbeat
        self._link_up = False
        self._latest_state = None    # the newest InputState
        self._armed = None           # last known vehicle state, for Telemetry
        self._mode = "UNKNOWN"
        self._depth = None
        self._battery_v = None
        self._battery_pct = None
        self._attitude = (None, None, None)    # roll, pitch, yaw in degrees
        self._failsafe_reason = None   # what the failsafe is currently complaining about
        self._next_gcs_heartbeat = 0.0
        self._io_failing = False       # so a dead socket is logged once, not 20 times a second

    def stop(self):
        self._stop_event.set()

    # ----------------------------------------------------------------- main loop

    def run(self):
        # Opening here (not in __init__) keeps the connection on THIS thread.
        self._conn = self._open_connection()
        if self._conn is None:
            return   # stop() was called before the connection ever opened
        log.info("MAVLink link listening on %s at %.0f Hz", self._url, 1.0 / self._period)

        next_tick = time.monotonic()
        try:
            while not self._stop_event.is_set():
                self._tick()
                # Same deadline-based timing as the input sampler: no drift.
                next_tick += self._period
                delay = next_tick - time.monotonic()
                if delay > 0:
                    self._stop_event.wait(delay)
                else:
                    next_tick = time.monotonic()
        finally:
            self._shutdown()

    def _open_connection(self):
        """Open the connection, retrying every 2 s (for example while the port is busy)."""
        while not self._stop_event.is_set():
            try:
                return mavutil.mavlink_connection(self._url, source_system=255)
            except Exception as exc: # noqa: BLE001  (any open failure should just retry)
                log.error("Could not open MAVLink connection %r: %s; retrying", self._url, exc)
                self._bus.publish(Alert("critical", f"MAVLink connection failed: {exc}"))
                self._stop_event.wait(2.0)
        return None

    def _tick(self):
        """One cycle: read the vehicle, read the operator, judge safety, send control."""
        for step in (
            self._pump_messages,
            self._collect_input,
            self._check_state,
            self._send_control,
            self._send_gcs_heartbeat,
        ):
            self._guard(step)

    def _guard(self, step):
        """Run one step. An error is logged once and the thread carries on (R24 needs it alive)."""
        name = step.__name__
        try:
            step()
        except Exception:
            if name not in self._failing:
                log.exception("MAVLink step %s failed", name)
                self._failing.add(name)
        else:
            self._failing.discard(name)

    def _shutdown(self):
        """Tell the vehicle to stop, then close the connection."""
        try:
            if self._vehicle_sys is not None:
                self._conn.mav.manual_control_send(self._conn.target_system, *NEUTRAL, 0)
        except OSError:
            pass
        self._conn.close()
        log.info("MAVLink link stopped")

    # ----------------------------------------------------------------- receiving

    def _pump_messages(self):
        """Handle every message waiting right now (non-blocking), up to a safety cap."""
        for _ in range(200):
            msg = self._conn.recv_match(blocking=False)
            if msg is None:
                return
            if msg.get_type() != "BAD_DATA":
                self._handle_message(msg)

    def _handle_message(self, msg):
        kind = msg.get_type()
        if kind == "HEARTBEAT":
            self._on_heartbeat(msg)
            return
        # Everything else only counts if it comes from the flight controller we locked onto.
        if self._vehicle_sys is None or msg.get_srcSystem() != self._vehicle_sys:
            return
        if kind == "VFR_HUD":
            # ArduSub reports altitude relative to the surface, negative underwater.
            self._depth = -float(msg.alt)
            self._publish_telemetry()
        elif kind == "COMMAND_ACK":
            for result in self._tracker.on_ack(msg.command, msg.result):
                self._publish_result(result)
        elif kind == "SYS_STATUS":
            # voltage_battery is in millivolts (65535 = unknown); battery_remaining is % (-1 = unknown)
            self._battery_v = None if msg.voltage_battery == 0xFFFF else msg.voltage_battery / 1000
            self._battery_pct = None if msg.battery_remaining < 0 else int(msg.battery_remaining)
            self._publish_telemetry()
        elif kind == "ATTITUDE":
            # MAVLink sends radians; operators read degrees
            self._attitude = (
                math.degrees(msg.roll), math.degrees(msg.pitch), math.degrees(msg.yaw)
            )
            self._publish_telemetry()
        

    def _on_heartbeat(self, msg):
        # MAVProxy, other ground stations and companion computers send heartbeats too.
        # Only the flight controller (a real autopilot) is interesting.
        if msg.type == mavlink.MAV_TYPE_GCS or msg.autopilot == mavlink.MAV_AUTOPILOT_INVALID:
            return
        if self._vehicle_sys is None:
            self._vehicle_sys = msg.get_srcSystem()
            self._conn.target_system = msg.get_srcSystem()
            self._conn.target_component = msg.get_srcComponent()
        elif msg.get_srcSystem() != self._vehicle_sys:
            return

        self._failsafe.note_heartbeat()
        self._armed = bool(msg.base_mode & mavlink.MAV_MODE_FLAG_SAFETY_ARMED)
        self._mode = mode_name(msg.custom_mode)

        if not self._link_up:
            self._link_up = True
            self._request_streams()
            log.info("Vehicle link UP (system %d)", self._vehicle_sys)
            self._bus.publish(LinkStatus(True, f"vehicle {self._vehicle_sys}"))

        # The heartbeat shows the vehicle's real state, which can confirm a command.
        for result in self._tracker.on_state(self._armed, self._mode):
            self._publish_result(result)
        self._publish_telemetry()

    def _request_streams(self):
        """Ask the autopilot to send telemetry (some setups only send it on request)."""
        self._conn.mav.request_data_stream_send(
            self._conn.target_system,
            self._conn.target_component,
            mavlink.MAV_DATA_STREAM_ALL,
            4,   # messages per second
            1,   # 1 = start
        )

    def _publish_telemetry(self):
        roll, pitch, yaw = self._attitude
        self._bus.publish(
            Telemetry(
                self._armed, self._mode, self._depth,
                battery_v=self._battery_v, battery_pct=self._battery_pct,
                roll_deg=roll, pitch_deg=pitch, yaw_deg=yaw,
            )
        )

    def _publish_result(self, result):
        if result.success:
            log.info("Command %s: OK (%s)", result.label, result.detail)
        else:
            log.warning("Command %s FAILED (%s)", result.label, result.detail)
        self._bus.publish(result)

    # ----------------------------------------------------------------- operator input

    def _collect_input(self):
        """Read every InputState that arrived since the last tick."""
        for state in drain(self._input_q):
            self._latest_state = state
            self._failsafe.note_input()
            # A button press may be an arm/disarm/mode command.
            for action in self._edges.update(state.buttons):
                self._on_button(action)
        # Requests that come from other modules (for example the future GUI).
        for request in drain(self._arm_q):
            self._send_arm(request.arm)
        for request in drain(self._mode_q):
            self._send_mode(request.mode)

    def _on_button(self, action):
        if action == "arm":
            self._send_arm(True)
        elif action == "disarm":
            self._send_arm(False)
        elif action in self._mode_buttons:
            self._send_mode(self._mode_buttons[action])

    # ----------------------------------------------------------------- commands

    def _send_arm(self, arm):
        label = "arm" if arm else "disarm"
        self._send_command(
            label,
            mavlink.MAV_CMD_COMPONENT_ARM_DISARM,
            1.0 if arm else 0.0,    # param1: 1 = arm, 0 = disarm
            0.0,
            lambda armed, mode: armed is arm,   # the heartbeat proves it when armed == arm
        )

    def _send_mode(self, mode):
        mode = mode.upper()
        if mode not in MODE_IDS:
            self._publish_result(CommandResult(f"mode {mode}", False, "unknown mode"))
            return
        self._send_command(
            f"mode {mode}",
            mavlink.MAV_CMD_DO_SET_MODE,
            float(mavlink.MAV_MODE_FLAG_CUSTOM_MODE_ENABLED),   # param1: use custom mode numbers
            float(MODE_IDS[mode]),                              # param2: the mode number
            lambda armed, current: current == mode,
        )

    def _send_command(self, label, command_id, param1, param2, state_check):
        """Send a COMMAND_LONG and start waiting for the vehicle to confirm it."""
        if not self._link_up:
            self._publish_result(CommandResult(label, False, "no vehicle link"))
            return
        try:
            self._conn.mav.command_long_send(
                self._conn.target_system,
                self._conn.target_component,
                command_id,
                0,                  # confirmation: 0 = first attempt
                param1,
                param2,
                0, 0, 0, 0, 0,      # params 3 to 7 are unused
            )
        except OSError as exc:
            self._publish_result(CommandResult(label, False, f"send failed: {exc}"))
            return
        log.info("Sent command: %s", label)
        self._tracker.add(label, command_id, state_check)

    # ----------------------------------------------------------------- safety and sending

    def _check_state(self):
        """Judge link health, failsafe and command timeouts. No I/O here."""
        if self._link_up and not self._failsafe.link_ok():
            self._link_up = False
            log.error("Vehicle link DOWN (heartbeat lost)")
            self._bus.publish(LinkStatus(False, "heartbeat lost"))

        # Publish an Alert only when the failsafe state CHANGES, not 20 times a second.
        reason = self._failsafe.reason()
        if reason != self._failsafe_reason:
            self._failsafe_reason = reason
            if reason:
                log.error("FAILSAFE: %s; sending neutral commands", reason)
                self._bus.publish(Alert("critical", f"FAILSAFE: {reason}; vehicle set to neutral"))
            else:
                log.info("Failsafe cleared; control resumed")
                self._bus.publish(Alert("info", "Failsafe cleared; control resumed"))

        for result in self._tracker.expire():
            self._publish_result(result)

    def _send_control(self):
        """Send MANUAL_CONTROL at a steady rate (R22): the operator's motion, or neutral."""
        if self._vehicle_sys is None:
            return   # nobody to talk to yet
        if self._failsafe_reason is not None or self._latest_state is None:
            x, y, z, r = NEUTRAL
        else:
            state = self._latest_state
            x, y, z, r = to_manual_control(state.axes, state.buttons, self._gain)
        # The last argument is the 16-bit button bitmask. We do not use it.
        self._conn.mav.manual_control_send(self._conn.target_system, x, y, z, r, 0)

    def _send_gcs_heartbeat(self):
        """ArduSub's GCS failsafe needs to hear a ground-station heartbeat about once a second."""
        now = time.monotonic()
        if now < self._next_gcs_heartbeat:
            return
        self._next_gcs_heartbeat = now + 1.0
        self._conn.mav.heartbeat_send(
            mavlink.MAV_TYPE_GCS, mavlink.MAV_AUTOPILOT_INVALID, 0, 0, mavlink.MAV_STATE_ACTIVE
        )