Phase 3: Payloads and video
===========================

Requirements: R25-R27, R29-R32.

Shared wire formats
-------------------

The package ``tether`` holds both wire formats. The GCS and the bottomside import it, so a
format change happens in exactly one place. ``bottomside`` never imports ``gcs``.

MNFLTY payload protocol (R25)
-----------------------------

Frame layout::

   START(0xA5) | LEN | SEQ | TYPE | DATA (0-8 bytes) | CRC8

.. list-table::
   :header-rows: 1
   :widths: 15 85

   * - Field
     - Meaning
   * - START
     - Always ``0xA5``, so a receiver can find the start of a frame again after noise.
   * - LEN
     - Number of bytes in SEQ + TYPE + DATA (2 to 10).
   * - SEQ
     - Sender's sequence number; replies echo it.
   * - TYPE
     - 1 command, 2 ack, 3 nack, 4 heartbeat, 5 pong.
   * - CRC8
     - Polynomial 0x07 over LEN, SEQ, TYPE and DATA.

Integers identify everything. Payloads: gripper A = 1, gripper B = 2, pump A = 3, pump B = 4.
Actions: open = 1, close = 2, stop = 3 (grippers); on = 4, off = 5 (pumps). A command's data is
``[payload, action, run time in 0.1 s]``. A run time of 0 selects the payload default, and every
run limits itself, so a lost "stop" cannot leave a pump running.

Error handling: a frame with a bad CRC is dropped silently (its sequence number cannot be
trusted) and the sender's reply timeout catches it. A valid frame that makes no sense gets a
NACK with a code (unknown payload, action invalid for that payload, bad length, unknown type).
The bridge adds code ``0x80``: "cannot reach the microcontroller".

The Arduino firmware implements the same layout, parses byte by byte, resynchronises on noise,
and stops all outputs if it hears nothing from the host for 3 s.

Bridge (R26)
------------

The bridge accepts TCP clients and forwards frames to the microcontroller over a serial port.

Why TCP
   Commands are rare, must not be lost or reordered, and the operator must know whether the
   link is up. TCP provides ordering, retransmission and connection state. Its weakness,
   head-of-line blocking, does not matter for a few bytes per second, and the client's own
   heartbeat timeout bounds the damage.

Sequence remapping
   Two clients may both send ``seq = 1``. The bridge gives each forwarded frame a bridge-wide
   number, remembers which client it belongs to, and restores the client's number on the reply.

Other features: serial reconnect with a settle delay (Arduinos reset when the port opens), a
separate rotating log of all traffic, and an idle timeout for silent clients. A simulated
microcontroller allows end-to-end tests without hardware.

GCS client (R27)
----------------

A thread with a small state machine: disconnected, bridge connected, online. It provides a
configurable address and port, connection state events, connect and reply timeouts, exponential
back-off reconnect (0.5 s doubling to 8 s) and a 1 s end-to-end heartbeat. Commands are
never queued while disconnected: a "close gripper" pressed ten seconds ago must not fire when
the link returns. A bridge silent for 3 s is treated as a lost connection, because a pulled
tether does not always close a TCP connection.

Video (R29-R32)
---------------

Transport and encoding (R31)
   Each camera frame is an independent JPEG, split into chunks of at most 1200 bytes (under
   the Ethernet limit, so no IP fragmentation) and sent over UDP with an 18-byte header: magic
   byte, camera id, frame id, capture time, chunk index and chunk count. A lost chunk costs one
   frame and never corrupts later ones. TCP was rejected because it retransmits stale video
   and builds exactly the latency R32 forbids. The cost is bandwidth: roughly four cameras at
   15 fps and 40 KB per frame, about 19 Mbit/s.

Streamer (R29)
   One thread per camera (up to four), each with its own deadline-based timing. An unplugged
   camera is retried every 2 s without affecting the others. A test-pattern source allows
   development without cameras.

Viewer (R30, R32)
   ``VideoReceiver`` reads UDP and reassembles chunks (newest frame wins). Each camera has a
   ``LatestSlot`` holding only the newest completed frame, and its own ``CameraDecoder`` thread.

   * Old frames are dropped: a new frame overwrites an undecoded one and is counted.
   * A camera is offline when no frame arrives for 2 s, and recovers by itself.
   * FPS is the number of frames received in the last second.
   * Latency is *relative*: the delay above the best case recently seen. The two computers'
     clocks are not synchronised, so an absolute figure would be meaningless without NTP or
     chrony.

Limitations
-----------

* Payload state is *acknowledged*, not sensed; the protocol has no sensor feedback.
* The Arduino pins in the firmware are assumptions and must match the real wiring.
* Relative latency only.