"""The main window: owns the widgets and the polling timer (R10, R13)."""

import time

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (
    QMainWindow,
    QScrollArea,
    QSplitter,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from gcs.core.eventbus import drain
from gcs.core.events import (
    AdminResponse,
    Alert,
    CameraFrame,
    CameraStatus,
    CommandResult,
    ControllerConnected,
    ControllerDisconnected,
    LinkStatus,
    PayloadLinkStatus,
    PayloadResult,
    ProfileChanged,
    RawInput,
    Telemetry,
    TetherStatus,
)
from gcs.gui.bindings_tab import BindingsTab
from gcs.gui.inbox import Inbox
from gcs.gui.status import StatusBoard
from gcs.gui.widgets import (
    AdminPanel,
    CameraGrid,
    LogPanel,
    PayloadPanel,
    StatusPanel,
    VehiclePanel,
)
from gcs.payloads.controls import parse_binding
from gcs.payloads.state import PayloadTracker


class MainWindow(QMainWindow):
    def __init__(self, bus, config, store, log_handler):
        super().__init__()
        self.setWindowTitle("AAST Triton ROVs - Ground Control Station")
        self.resize(1400, 900)
        self._log_handler = log_handler

        camera_ids = list(config["video"]["cameras"])
        bindings = config["payloads"]["buttons"]
        # Run times used by the GUI buttons are the same ones the button bindings use.
        arg_for = {}
        for text in bindings.values():
            request = parse_binding(text)
            arg_for[(request.payload, request.action)] = request.arg

        self.board = StatusBoard(camera_ids)
        self.tracker = PayloadTracker(arg_for)
        self.status_panel = StatusPanel(self.board)
        self.vehicle_panel = VehiclePanel(bus)
        self.payload_panel = PayloadPanel(bus, self.tracker)
        self.admin_panel = AdminPanel(bus, config["admin"]["services"])
        self.camera_grid = CameraGrid(camera_ids, config["gui"]["grid_columns"])
        self.bindings_tab = BindingsTab(bus, store, list(bindings))
        self.log_panel = LogPanel()

        side = QWidget()
        side_layout = QVBoxLayout(side)
        for panel in (self.status_panel, self.vehicle_panel, self.payload_panel):
            side_layout.addWidget(panel)
        side_layout.addStretch()
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(side)

        operator = QSplitter(Qt.Orientation.Horizontal)
        operator.addWidget(self.camera_grid)
        operator.addWidget(scroll)
        operator.setStretchFactor(0, 3)
        operator.setStretchFactor(1, 1)

        tabs = QTabWidget()
        tabs.addTab(operator, "Operator")
        tabs.addTab(self.bindings_tab, "Bindings")
        tabs.addTab(self.admin_panel, "Admin")
        central = QSplitter(Qt.Orientation.Vertical)
        central.addWidget(tabs)
        central.addWidget(self.log_panel)
        central.setStretchFactor(0, 4)
        central.setStretchFactor(1, 1)
        self.setCentralWidget(central)

        # Subscribe on the main thread. Order matters: CameraStatus before CameraFrame.
        self._inbox = Inbox(bus)
        listen = self._inbox.listen
        listen(Telemetry, self.board.on_telemetry)
        listen(LinkStatus, self.board.on_vehicle)
        listen(TetherStatus, self.board.on_tether)
        listen(CommandResult, self.vehicle_panel.show_result)
        listen(Alert, self.board.on_alert)
        listen(PayloadResult, lambda e: self.tracker.on_result(e.label, e.success, e.detail))
        listen(PayloadLinkStatus, self._on_payload_link)
        listen(AdminResponse, self._on_admin)
        listen(ControllerConnected, lambda e: self.board.on_controller(e.name, True))
        listen(ControllerDisconnected, lambda e: self.board.on_controller(e.name, False))
        listen(ProfileChanged, self._on_profile)
        listen(RawInput, self.bindings_tab.on_raw)
        listen(CameraStatus, self._on_camera_status)
        listen(CameraFrame, lambda e: self.camera_grid.set_frame(e, time.monotonic()), maxsize=16)

        self._timer = QTimer(self)
        self._timer.setInterval(config["gui"]["poll_ms"])
        self._timer.timeout.connect(self._tick)
        self._timer.start()

    def _on_payload_link(self, event):
        self.board.on_payload(event)
        self.payload_panel.set_link(event.connected)

    def _on_admin(self, event):
        self.board.on_admin(event)
        self.admin_panel.show_response(event)

    def _on_profile(self, event):
        self.board.on_profile(event.name)
        self.bindings_tab.set_active_profile(event.name)

    def _on_camera_status(self, event):
        self.board.on_camera(event)
        self.camera_grid.set_status(event)

    def _tick(self):
        """The ONE place events enter the GUI. Bounded work, so the window stays responsive."""
        self._inbox.poll()
        for levelno, text in drain(self._log_handler.records):
            self.log_panel.add(levelno, text)
        now = time.monotonic()
        self.camera_grid.refresh(now)
        self.status_panel.refresh(now)
        self.payload_panel.refresh(now)
        self.bindings_tab.tick(now)

    def closeEvent(self, event):
        self._timer.stop()
        super().closeEvent(event)