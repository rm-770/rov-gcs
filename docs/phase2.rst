Phase 2: Vehicle link (MAVLink and admin)
=========================================

Requirements: R20-R24, R33, R34.

Overview
--------

The vehicle link turns the operator's *actions* (published by Phase 1) into MAVLink messages
and publishes the vehicle's state back onto the event bus. A separate admin channel manages
the bottomside computer. Both are decoupled from everything else through the bus.

Modules
-------

``gcs.vehicle.modes``
   ArduSub flight-mode numbers (for example ``MANUAL`` = 19, ``ALT_HOLD`` = 2).

``gcs.vehicle.motion``
   Pure functions that convert surge, sway, heave and yaw (-1..1) into MANUAL_CONTROL
   integers, plus ``EdgeDetector`` (reports a button once per press).

``gcs.vehicle.failsafe``
   ``FailsafeMonitor``: time since the last operator input and the last vehicle heartbeat.
   The clock is injectable, so tests never sleep.

``gcs.vehicle.commands``
   ``CommandTracker``: remembers arm/disarm/mode commands until the vehicle confirms them.

``gcs.vehicle.link``
   ``MavlinkLink``: the only thread that touches the pymavlink connection.

``gcs.admin`` and ``bottomside.admin_server``
   Admin client, the thread that serves requests from the bus, the health monitor, and the
   bottomside server.

Design choices
--------------

One thread owns the connection (R15)
   pymavlink connections are not thread-safe, so a single thread opens, reads and writes it.
   Everything else talks to it through the event bus.

The GCS sends its own heartbeat (R20)
   ArduSub's GCS failsafe fires when no ground-station heartbeat is heard. The link sends one
   about once a second and treats the flight controller's heartbeat as the proof of life.
   Heartbeats from other ground stations or companion computers are ignored: only a real
   autopilot is locked onto.

Heave neutral is 500 (R22)
   ArduSub's ``z`` axis is 0..1000 with 500 as neutral, while the other three axes are
   -1000..1000 with 0 as neutral. Sending ``z = 0`` means full descent, so the neutral tuple
   is ``(0, 0, 500, 0)`` and every conversion is tested around that.

Commands are confirmed, not assumed (R21)
   A command succeeds when a COMMAND_ACK says *accepted*, or when the heartbeat shows the
   requested state (armed, or the new mode). An ACK of *in progress* keeps waiting, a denial
   is reported with its reason, and silence becomes a failure after a timeout.

Failsafe (R24)
   If the vehicle heartbeat is missing for 3 s, or operator input is missing for 0.5 s, the
   link sends neutral instead of the operator's input and publishes one critical alert. The
   alert is published when the state *changes*, not on every cycle. Control resumes by itself
   when the problem clears.

Each step is isolated
   Every part of one control cycle runs inside a guard that logs an error once and carries on.
   A thread that dies silently would also disable the failsafe, which is the worst outcome.

Telemetry (R23)
   Armed state, mode, depth (from VFR_HUD altitude, negated), battery (SYS_STATUS) and
   attitude (ATTITUDE, radians converted to degrees) are published as ``Telemetry`` events.

Admin channel (R33, R34)
------------------------

A separate TCP port (never the MAVLink port) carries one JSON line per request. The server:

* checks a shared token with a constant-time comparison;
* accepts only four commands: ``status``, ``reboot``, ``poweroff``, ``restart_service``;
* restarts only services named in a whitelist in ``config/bottomside.yaml``; a client can name
  a service but never supply a unit or a command line;
* runs commands as argument lists, never through a shell;
* limits request size and applies a socket timeout;
* has a ``dry_run`` mode that only reports what it would do, used on development machines.

The client call can block for up to 20 s, so it runs on its own thread (``AdminService``);
the MAVLink loop, which must run 20 times a second, is never delayed by it.

Limitations
-----------

* Arming is a single action; a competition build should add hold-to-confirm.
* The token is a shared secret over plain TCP. This is acceptable on a private tether only.
* The failsafe sends neutral but does not change flight mode or surface the vehicle.