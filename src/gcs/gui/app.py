"""Starts the Qt event loop on the main thread."""

import signal
import sys

from PySide6.QtWidgets import QApplication

from gcs.gui.main_window import MainWindow


def build_gui(bus, config, store, log_handler):
    """Create the window now, so it subscribes before any thread publishes."""
    app = QApplication.instance() or QApplication(sys.argv[:1])
    return app, MainWindow(bus, config, store, log_handler)


def run_gui(app, window):
    """Show the window and block until it is closed."""
    window.show()
    signal.signal(signal.SIGINT, lambda *_: app.quit())
    return app.exec()