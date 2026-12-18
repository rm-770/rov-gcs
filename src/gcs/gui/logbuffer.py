"""A logging handler that hands records to the GUI through a queue (R12, R13)."""

import logging
import queue


class QueueLogHandler(logging.Handler):
    FORMAT = "%(asctime)s %(levelname)-7s %(name)s: %(message)s"

    def __init__(self, maxsize=5000):
        super().__init__(level=logging.DEBUG)
        self.records = queue.Queue(maxsize=maxsize)
        self.setFormatter(logging.Formatter(self.FORMAT))

    def emit(self, record):
        try:
            self.records.put_nowait((record.levelno, self.format(record)))
        except queue.Full:
            pass      # never block (or log!) from inside a logging handler