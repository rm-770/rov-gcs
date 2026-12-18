"""Qt widgets for the operator GUI. They DISPLAY state and PUBLISH events; they never touch
threads or sockets (R13)."""

import html
from collections import deque

from PySide6.QtCore import Qt
from PySide6.QtGui import QImage, QPixmap
from PySide6.QtWidgets import (
    QComboBox,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from gcs.admin.health import HEALTH_TAG
from gcs.core.events import AdminRequest, ArmRequest, ModeRequest, PayloadRequest
from gcs.gui.layout import grid_position
from gcs.gui.status import COLORS
from gcs.vehicle.modes import MODE_IDS
from gcs.video.overlay import draw_overlay
from tether import mnflty as proto

STALE_S = 2.0     # a camera with no frame for this long shows the OFFLINE placeholder (R11)
OFFLINE_STYLE = "background:#1b1b1b; color:#e0605a; font-size:20px; font-weight:bold;"
VIDEO_STYLE = "background:#000000;"


def _confirm(parent, title, text):
    """Ask 'are you sure?' before anything dangerous."""
    answer = QMessageBox.question(parent, title, text)
    return answer == QMessageBox.StandardButton.Yes


# ---------------------------------------------------------------------- status (R12)

class StatusPanel(QGroupBox):
    def __init__(self, board):
        super().__init__("Status")
        self._board = board
        self._widgets = {}       # row name -> (dot label, text label)
        self._cache = {}         # row name -> (level, text) last drawn, to skip needless redraws
        layout = QVBoxLayout(self)
        self._banner = QLabel()
        self._banner.setWordWrap(True)
        self._banner.hide()
        self._grid = QGridLayout()
        layout.addWidget(self._banner)
        layout.addLayout(self._grid)

    def refresh(self, now):
        alert = self._board.active_alert(now)
        if alert is None:
            self._banner.hide()
        else:
            colour = "#d13b3b" if alert.level == "critical" else "#2a6fb0"
            self._banner.setStyleSheet(
                f"background:{colour}; color:white; padding:6px; font-weight:bold;")
            self._banner.setText(alert.message)
            self._banner.show()

        rows = self._board.link_rows() + self._board.vehicle_rows(now)
        current = set()
        for row in rows:
            current.add(row.name)
            if row.name not in self._widgets:
                dot, text = QLabel("●"), QLabel()
                index = len(self._widgets)
                self._grid.addWidget(dot, index, 0)
                self._grid.addWidget(QLabel(row.name), index, 1)
                self._grid.addWidget(text, index, 2)
                self._widgets[row.name] = (dot, text)
            if self._cache.get(row.name) != (row.level, row.text):
                dot, text = self._widgets[row.name]
                dot.setStyleSheet(f"color:{COLORS[row.level]}; font-size:16px;")
                text.setText(row.text)
                self._cache[row.name] = (row.level, row.text)
        for name, (dot, text) in self._widgets.items():     # rows that disappeared (stale data)
            visible = name in current
            dot.setVisible(visible)
            text.setVisible(visible)


# ---------------------------------------------------------------------- vehicle (R10)

class VehiclePanel(QGroupBox):
    def __init__(self, bus):
        super().__init__("Vehicle")
        self._bus = bus
        layout = QVBoxLayout(self)
        row = QHBoxLayout()
        arm, disarm = QPushButton("ARM"), QPushButton("DISARM")
        arm.clicked.connect(self._arm)
        disarm.clicked.connect(lambda: bus.publish(ArmRequest(False)))
        row.addWidget(arm)
        row.addWidget(disarm)
        self._mode = QComboBox()
        self._mode.addItems(list(MODE_IDS))
        self._mode.setPlaceholderText("Set flight mode...")
        self._mode.setCurrentIndex(-1)
        self._mode.textActivated.connect(lambda mode: bus.publish(ModeRequest(mode)))
        self._result = QLabel("No commands sent yet")
        self._result.setWordWrap(True)
        layout.addLayout(row)
        layout.addWidget(self._mode)
        layout.addWidget(self._result)

    def _arm(self):
        if _confirm(self, "Arm vehicle", "Arm the thrusters?\nMake sure everyone is clear."):
            self._bus.publish(ArmRequest(True))

    def show_result(self, result):
        mark = "OK" if result.success else "FAILED"
        self._result.setText(f"{mark}: {result.label} ({result.detail})")


# ---------------------------------------------------------------------- payloads (R10, R28)

class PayloadPanel(QGroupBox):
    def __init__(self, bus, tracker):
        super().__init__("Payloads")
        self._bus = bus
        self._tracker = tracker
        self._buttons = []
        self._states = {}
        self._cache = {}
        grid = QGridLayout(self)
        for row, (payload, payload_id) in enumerate(proto.PAYLOAD_IDS.items()):
            grid.addWidget(QLabel(payload.replace("_", " ").title()), row, 0)
            state = QLabel("idle")
            self._states[payload] = state
            grid.addWidget(state, row, 1)
            # The buttons come from the protocol table, so GUI and protocol cannot disagree.
            for column, action_id in enumerate(sorted(proto.ALLOWED_ACTIONS[payload_id]), start=2):
                action = proto.ACTION_NAMES[action_id]
                button = QPushButton(action.title())
                button.setEnabled(False)       # enabled only while the whole chain is online
                button.clicked.connect(lambda _=False, p=payload, a=action: self._send(p, a))
                grid.addWidget(button, row, column)
                self._buttons.append(button)

    def _send(self, payload, action):
        self._bus.publish(PayloadRequest(payload, action, self._tracker.arg_for(payload, action)))

    def set_link(self, online):
        for button in self._buttons:
            button.setEnabled(online)

    def refresh(self, now):
        for payload, state in self._tracker.snapshot(now).items():
            if self._cache.get(payload) != state:
                colour = "#d13b3b" if state.failed else "#2e9e44" if state.running else "#888888"
                self._states[payload].setStyleSheet(f"color:{colour}; font-weight:bold;")
                self._states[payload].setText(state.text)
                self._cache[payload] = state


# ---------------------------------------------------------------------- admin (R10)

class AdminPanel(QWidget):
    def __init__(self, bus, services):
        super().__init__()
        self._bus = bus
        layout = QVBoxLayout(self)
        row = QHBoxLayout()
        self._service = QComboBox()
        self._service.addItems(list(services))
        status = QPushButton("Status")
        status.clicked.connect(lambda: bus.publish(AdminRequest("status")))
        restart = QPushButton("Restart service")
        restart.clicked.connect(self._restart)
        reboot = QPushButton("Reboot bottomside")
        reboot.clicked.connect(lambda: self._dangerous("reboot", "Reboot the bottomside computer?"))
        off = QPushButton("Power off bottomside")
        off.clicked.connect(lambda: self._dangerous("poweroff", "Power OFF the bottomside computer?"))
        for widget in (self._service, restart, status, reboot, off):
            row.addWidget(widget)
        self._output = QPlainTextEdit()
        self._output.setReadOnly(True)
        layout.addLayout(row)
        layout.addWidget(self._output)

    def _restart(self):
        service = self._service.currentText()
        if service and _confirm(self, "Restart service", f"Restart '{service}' on the vehicle?"):
            self._bus.publish(AdminRequest("restart_service", service))

    def _dangerous(self, command, question):
        if _confirm(self, "Are you sure?", question + "\nThe vehicle will stop responding."):
            self._bus.publish(AdminRequest(command))

    def show_response(self, response):
        if response.service == HEALTH_TAG:
            return                                    # periodic check: not for the operator
        verdict = "OK" if response.ok else "FAILED"
        self._output.appendPlainText(
            f"[{response.command} {response.service or ''}] {verdict}\n{response.output}\n")


# ---------------------------------------------------------------------- cameras (R11)

class CameraTile(QLabel):
    def __init__(self, camera_id):
        super().__init__()
        self._id = camera_id
        self._frame = None
        self._last_at = 0.0
        self._online = False
        self._dirty = False
        self._mode = None                              # "video" or "offline": what is drawn now
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setMinimumSize(160, 120)
        # Ignored: the pixmap must not dictate the label's size, or the grid grows on every frame.
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Ignored)

    def set_frame(self, frame, now):
        self._frame, self._last_at, self._dirty = frame, now, True

    def set_online(self, online):
        self._online = online

    def resizeEvent(self, event):
        self._dirty = True                             # redraw at the new size
        super().resizeEvent(event)

    def refresh(self, now):
        live = self._online and self._frame is not None and now - self._last_at <= STALE_S
        if not live:                                   # missing or stale: never freeze (R11)
            if self._mode != "offline":
                self.clear()
                self.setStyleSheet(OFFLINE_STYLE)
                self.setText(f"CAMERA {self._id}\nOFFLINE")
                self._mode = "offline"
            return
        if self._mode != "video":
            self.setText("")
            self.setStyleSheet(VIDEO_STYLE)
            self._mode, self._dirty = "video", True
        if not self._dirty:
            return
        frame = self._frame
        # draw_overlay returns a contiguous COPY, so the shared frame is never modified.
        image = draw_overlay(frame.image, f"CAM {self._id}", frame.fps, frame.latency_ms,
                             frame.dropped)
        height, width = image.shape[:2]
        qimage = QImage(image.data, width, height, 3 * width, QImage.Format.Format_BGR888)
        pixmap = QPixmap.fromImage(qimage).scaled(
            self.size(), Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.FastTransformation)
        self.setPixmap(pixmap)
        self._dirty = False


class CameraGrid(QWidget):
    def __init__(self, camera_ids, columns):
        super().__init__()
        layout = QGridLayout(self)
        self._tiles = {}
        for index, camera_id in enumerate(camera_ids):
            row, column = grid_position(index, columns)
            tile = CameraTile(camera_id)
            layout.addWidget(tile, row, column)
            self._tiles[camera_id] = tile

    def set_status(self, status):
        tile = self._tiles.get(status.camera_id)
        if tile is not None:
            tile.set_online(status.online)

    def set_frame(self, frame, now):
        tile = self._tiles.get(frame.camera_id)
        if tile is not None:
            tile.set_frame(frame, now)

    def refresh(self, now):
        for tile in self._tiles.values():
            tile.refresh(now)


# ---------------------------------------------------------------------- log (R12)

LEVELS = {"DEBUG": 10, "INFO": 20, "WARNING": 30, "ERROR": 40}
LOG_COLOURS = {30: "#b8860b", 40: "#d13b3b"}           # warnings and errors stand out


class LogPanel(QGroupBox):
    def __init__(self):
        super().__init__("Log")
        self._records = deque(maxlen=2000)             # kept so the filter can be changed later
        self._filter = QComboBox()
        self._filter.addItems(list(LEVELS))
        self._filter.setCurrentText("INFO")
        self._filter.currentTextChanged.connect(self._redraw)
        self._text = QPlainTextEdit()
        self._text.setReadOnly(True)
        self._text.setMaximumBlockCount(2000)
        layout = QVBoxLayout(self)
        layout.addWidget(self._filter)
        layout.addWidget(self._text)

    def add(self, levelno, text):
        self._records.append((levelno, text))
        if levelno >= LEVELS[self._filter.currentText()]:
            self._write(levelno, text)

    def _write(self, levelno, text):
        colour = LOG_COLOURS.get(min(40, levelno))
        safe = html.escape(text)
        self._text.appendHtml(f'<span style="color:{colour}">{safe}</span>' if colour else safe)

    def _redraw(self):
        self._text.clear()
        threshold = LEVELS[self._filter.currentText()]
        for levelno, text in self._records:
            if levelno >= threshold:
                self._write(levelno, text)