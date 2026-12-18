"""Entry point: wires the modules together, then runs the GUI (or waits, with --headless)."""

import argparse
import logging
import time

from gcs.admin.client import AdminClient
from gcs.admin.health import HealthMonitor
from gcs.admin.service import AdminService
from gcs.core.config import load_config
from gcs.core.eventbus import EventBus
from gcs.core.eventlog import EventLogger
from gcs.core.lifecycle import shutdown
from gcs.core.logging_setup import setup_logging
from gcs.gui.logbuffer import QueueLogHandler
from gcs.input.devices import GamepadDevice, KeyboardDevice
from gcs.input.profiles import ProfileManager, ProfileStore
from gcs.input.sampler import InputSampler
from gcs.payloads.client import MnfltyClient
from gcs.vehicle.link import MavlinkLink
from gcs.video.receiver import VideoViewer


def main():
    parser = argparse.ArgumentParser(description="AAST Triton ROVs ground control station")
    parser.add_argument("--config", default="config/default.yaml", help="path to the YAML config")
    parser.add_argument("--headless", action="store_true", help="run without the GUI")
    args = parser.parse_args()

    config = load_config(args.config)
    setup_logging(level=config["logging"]["level"], logfile=config["logging"]["file"])
    # The GUI's log panel reads from this handler. Attached before anything starts, so
    # startup messages are not lost. The rotating file handler is already saving everything.
    log_handler = QueueLogHandler()
    logging.getLogger().addHandler(log_handler)
    log = logging.getLogger(__name__)
    log.info("GCS starting")

    bus = EventBus()
    devices = [GamepadDevice(bus), KeyboardDevice()]
    store = ProfileStore(config["profiles"]["directory"])
    admin_cfg = config["admin"]
    admin_client = AdminClient(
        admin_cfg["host"], admin_cfg["port"], admin_cfg["token"], admin_cfg["timeout_s"]
    )
    threads = [
        EventLogger(bus),
        ProfileManager(bus, store, config["profiles"]["default"]),
        InputSampler(bus, config["input"]["rate_hz"], devices=devices,
                     deadzone=config["input"]["deadzone"]),
        MavlinkLink(bus, config["vehicle"]),
        AdminService(bus, admin_client),
        HealthMonitor(bus, admin_cfg["host"], admin_cfg["port"],
                      admin_cfg["probe_s"], admin_cfg["status_every_s"]),
        MnfltyClient(bus, config["payloads"]),
        VideoViewer(bus, config["video"]),
    ]

    gui = None
    if not args.headless:
        from gcs.gui.app import build_gui, run_gui  # --headless does not need Qt
        gui = build_gui(bus, config, store, log_handler)
    
    for thread in threads:
        thread.start()
    log.info("Running. Close the window or press Ctrl+C to stop.")
    try:
        if gui is not None:
            run_gui(*gui)
        else:
            while True:
                time.sleep(0.5)
    except KeyboardInterrupt:
        log.info("Ctrl+C received; shutting down")
    finally:
        stragglers = shutdown(threads, devices)
        log.info("GCS stopped%s", f" (still running: {stragglers})" if stragglers else "")


if __name__ == "__main__":
    main()