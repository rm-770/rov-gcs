Phase 4: GUI, integration and documentation
===========================================

Requirements: R6, R7, R9-R13, R16, R28.

Toolkit
-------

PySide6 (Qt). It provides tables, tabs, combo boxes, dialogs and fast image display. Tkinter
needs extra work for video, and Dear PyGui is less standard. The cost is a large install.

Thread safety (R13)
-------------------

Only the Qt main thread touches widgets. Background threads publish onto the event bus; the
GUI owns an ``Inbox`` that polls its own queues every 33 ms and hands events to handlers. Each
poll is bounded, so a flood of events can never freeze the window. Heavy work (decoding,
network, serial) already lives on other threads. The window is built *before* the other threads
start, so it subscribes before anything is published.

Thin widgets, testable logic
----------------------------

Everything that decides something is a plain class with unit tests; the Qt code only renders it.

``StatusBoard`` (R12)
   Turns events into coloured rows: links, cameras, armed state, mode, depth, battery,
   attitude. Stale telemetry is shown as "no data". Alerts expire after 15 s.

``PayloadTracker`` (R28)
   Turns results into a display state (idle, opening, ON with a countdown, FAILED).

``BindingEditor`` (R6, R9)
   Edits a profile's bindings and finds conflicts. Saving is blocked while a conflict exists.

``LearnDetector`` (R7)
   Waits for the next button press or an axis moving at least 0.6 from rest. Buttons already
   held when learning starts are ignored until released.

Operator screens
----------------

Operator tab
   A 2x2 camera grid (R11) with an "OFFLINE" placeholder for missing or stale feeds, status
   panel with a red alert banner (R12), vehicle panel (arm with confirmation, flight-mode
   list) and payload panel (R10, R28).

Bindings tab
   Lists every action, what it is bound to, invert option, Learn and Clear buttons. Conflicts
   are highlighted and reported in red (R9). Saving goes through the same ``ProfileStore`` as
   Phase 1, so the existing live reload applies the change within a second.

Admin tab
   Service list, status, restart, reboot and power off, each dangerous one behind a
   confirmation.

Log panel (R12)
   A logging handler feeds a queue that the GUI drains. Records have colours and a level
   filter and are also written to the rotating file.

Payloads from everywhere (R28)
------------------------------

The button bindings and the GUI panel both end up as the same ``PayloadRequest`` handled by the
same client, and both display through the same ``PayloadTracker``.

Clean shutdown (R16)
--------------------

``gcs.core.lifecycle.shutdown`` asks every thread to stop, waits for them under one deadline,
closes devices after the sampler has stopped, and reports any thread that refused. The admin
client's in-flight request can be aborted, so closing the window never waits for a 20 s call.
``tests/test_shutdown.py`` starts the real classes and asserts that none is left running.

Limitations
-----------

* Payload state is acknowledged, not sensed.
* The keyboard is read globally by pynput; a later improvement is feeding Qt key events.
* Learn mode does not cover hats (the PS4 pad's D-pad is reported as buttons).
* Latency is relative, not absolute.
* Not yet verified against a real ArduSub vehicle or real payload hardware.