"""One place that stops everything and reports what refused to stop (R16)."""

import logging
import time

log = logging.getLogger(__name__)


def shutdown(threads, devices=(), timeout=5.0):
    """Stop every thread, wait for them, then close the devices.

    Returns the names of threads that were still running after `timeout` seconds (hopefully none).
    """
    for item in threads:
        try:
            item.stop()                      # sets a stop flag: never blocks
        except Exception:
            log.exception("stop() failed for %r", item)
    deadline = time.monotonic() + timeout
    for item in threads:
        try:
            item.join(max(0.1, deadline - time.monotonic()))
        except Exception:
            log.exception("join() failed for %r", item)
    stragglers = [getattr(item, "name", type(item).__name__) for item in threads if item.is_alive()]
    # Devices are closed AFTER the sampler has stopped: pygame must not be torn down under it.
    for device in devices:
        try:
            device.close()
        except Exception:
            log.exception("close() failed for %r", device)
    if stragglers:
        log.error("Threads still running after shutdown: %s", ", ".join(stragglers))
    return stragglers