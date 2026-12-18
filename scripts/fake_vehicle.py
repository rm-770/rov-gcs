"""A pretend ArduSub for testing Phase 2 without hardware. Ctrl+C to stop.

It sends heartbeats and depth, answers arm and mode commands with COMMAND_ACK,
and reports the MANUAL_CONTROL values it receives.
"""

import argparse
import math
import socket
import time

from pymavlink import mavutil

from gcs.vehicle.modes import MODE_IDS

mav = mavutil.mavlink   # the MAVLink constants and message classes


class _UdpWriter:
    """pymavlink calls write() with every encoded packet; we send it over UDP."""

    def __init__(self, sock, address):
        self._sock = sock
        self._address = address

    def write(self, data):
        self._sock.sendto(data, self._address)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=14550)   # where the GCS listens
    args = parser.parse_args()

    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.bind(("127.0.0.1", 0))   # port 0 = any free local port, so no clash with the GCS
    sock.settimeout(0.02)         # recvfrom waits at most 20 ms, so the loop keeps ticking
    link = mav.MAVLink(_UdpWriter(sock, (args.host, args.port)), srcSystem=1, srcComponent=1)

    armed = False
    custom_mode = MODE_IDS["MANUAL"]
    depth = 0.0                      # metres below the surface
    control = (0, 0, 500, 0)         # the latest x, y, z, r received
    control_count = 0
    next_heartbeat = next_hud = next_report = 0.0
    previous = time.monotonic()

    print(f"Fake vehicle sending to {args.host}:{args.port}. Ctrl+C to stop.")
    started = time.monotonic()
    try:
        while True:
            now = time.monotonic()
            dt, previous = now - previous, now

            # Receive whatever the GCS sent (if anything) and decode it.
            try:
                data, _ = sock.recvfrom(2048)
                messages = link.parse_buffer(data) or []
            except TimeoutError:
                messages = []
            except OSError:
                # Windows raises "connection reset" while the GCS is not listening yet.
                messages = []
                time.sleep(0.1)

            try:
                for msg in messages:
                    kind = msg.get_type()
                    if kind == "COMMAND_LONG":
                        result = mav.MAV_RESULT_ACCEPTED
                        if msg.command == mav.MAV_CMD_COMPONENT_ARM_DISARM:
                            armed = msg.param1 == 1
                        elif msg.command == mav.MAV_CMD_DO_SET_MODE:
                            custom_mode = int(msg.param2)
                        else:
                            result = mav.MAV_RESULT_UNSUPPORTED
                        link.command_ack_send(msg.command, result)
                    elif kind == "MANUAL_CONTROL":
                        control = (msg.x, msg.y, msg.z, msg.r)
                        control_count += 1

                # Crude physics: while armed, z above 500 rises and below 500 dives.
                if armed:
                    depth = max(0.0, depth + (500 - control[2]) / 500 * 0.3 * dt)

                if now >= next_heartbeat:
                    next_heartbeat = now + 1.0
                    base = mav.MAV_MODE_FLAG_CUSTOM_MODE_ENABLED
                    if armed:
                        base |= mav.MAV_MODE_FLAG_SAFETY_ARMED
                    link.heartbeat_send(
                        mav.MAV_TYPE_SUBMARINE,
                        mav.MAV_AUTOPILOT_ARDUPILOTMEGA,
                        base,
                        custom_mode,
                        mav.MAV_STATE_ACTIVE,
                    )
                if now >= next_hud:
                    next_hud = now + 0.25
                    # Like ArduSub: altitude is negative underwater.
                    link.vfr_hud_send(0.0, 0.0, 0, 0, -depth, 0.0)
                                        # A slowly draining fake battery and a gently rocking attitude.
                    pct = max(5, 100 - int(now - started) // 20)
                    link.sys_status_send(0, 0, 0, 0, 14800, -1, pct, 0, 0, 0, 0, 0, 0)
                    link.attitude_send(int(now * 1000) & 0xFFFFFFFF,
                                       0.05 * math.sin(now), 0.03 * math.cos(now),
                                       (now / 10) % 6.28, 0, 0, 0)
                if now >= next_report:
                    next_report = now + 1.0
                    print(
                        f"armed={armed} mode={custom_mode} depth={depth:.2f} m "
                        f"control={control} ({control_count} msgs/s)"
                    )
                    control_count = 0
            except OSError:
                time.sleep(0.1)
    except KeyboardInterrupt:
        print("Stopped.")


if __name__ == "__main__":
    main()