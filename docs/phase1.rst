Phase 1: Foundation and input
=============================

Requirements: R1-R5, R8, R14, R15, R17-R19.

Design choices
--------------

* **Event bus (R18).** Each subscriber owns a ``queue.Queue``; publishing is ``put_nowait``.
  Modules never import each other's internals, and only queues cross threads (R15).
* **Fixed-rate sampler (R3).** Deadline-based timing prevents drift; a late tick resets the
  schedule instead of firing a burst of stale samples.
* **Dead-zone.** Rescaled so output starts at 0 at the zone edge: no lurch.
* **Hot-plug (R4).** A missing controller reports a neutral state, never the last value.
  pygame errors reset the joystick subsystem (seen with Bluetooth pads).
* **Profiles (R8).** JSON files, atomic saves, live reload on file change, auto-load by
  controller name; a broken edit is logged once and the old mapping stays active.

Running
-------

``python -m gcs`` (GUI) or ``python -m gcs --headless``.