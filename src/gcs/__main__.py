"""Entry point: wires the modules together and runs until Ctrl+C."""

import argparse
import logging
import time

from gcs.admin.client import AdminClient
from gcs.admin.service import AdminService
from gcs.core.config import load_config
from gcs.core.eventbus import EventBus
from gcs.core.eventlog import EventLogger
from gcs.core.logging_setup import setup_logging
from gcs.input.devices import GamepadDevice, KeyboardDevice
from gcs.input.profiles import ProfileManager, ProfileStore
from gcs.input.sampler import InputSampler
from gcs.payloads.client import MnfltyClient
from gcs.vehicle.link import MavlinkLink
from gcs.video.receiver import VideoViewer


def main():
    # R19: the config file path is chosen on the command line, not hard-coded.
    parser = argparse.ArgumentParser(description="AAST Triton ROV ground control station")
    parser.add_argument("--config", default="config/default.yaml", help="path to the YAML config")
    args = parser.parse_args()

    config = load_config(args.config)
    setup_logging(level=config["logging"]["level"], logfile=config["logging"]["file"])
    log = logging.getLogger(__name__)
    log.info("GCS starting")

    # The bus is the only thing the modules share.
    bus = EventBus()

    gamepad = GamepadDevice(bus)
    keyboard = KeyboardDevice()
    devices = [gamepad, keyboard]
    store = ProfileStore(config["profiles"]["directory"])
    admin_cfg = config["admin"]
    client = AdminClient(
        admin_cfg["host"], admin_cfg["port"], admin_cfg["token"], admin_cfg["timeout_s"]
    )

    eventlog = EventLogger(bus)
    profiles = ProfileManager(bus, store, config["profiles"]["default"])
    sampler = InputSampler(
        bus,
        config["input"]["rate_hz"],
        devices=devices,
        deadzone=config["input"]["deadzone"],
    )
    link = MavlinkLink(bus, config["vehicle"])
    admin = AdminService(bus, client)
    payloads = MnfltyClient(bus, config["payloads"])
    video_viewer = VideoViewer(bus, config["video"])

    # VideoViewer has start/stop/join like a thread, so it sits in the same list.
    threads = [eventlog, profiles, sampler, link, admin, payloads, video_viewer]
    for thread in threads:
        thread.start()
    log.info("Running. Press Ctrl+C to stop.")

    try:
        while True:
            time.sleep(0.5)   # the main thread only waits; the other threads do the work
    except KeyboardInterrupt:
        log.info("Ctrl+C received; shutting down")
    finally:
        for thread in threads:
            thread.stop()
        for thread in threads:
            thread.join(timeout=2.0)
        for device in devices:
            device.close()
        log.info("GCS stopped")


if __name__ == "__main__":
    main()