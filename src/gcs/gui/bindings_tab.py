"""The binding screen: bind any input to any action, learn mode, conflict warnings."""

import time

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from gcs.core.events import LoadProfileRequest
from gcs.input.binding_editor import BindingEditor
from gcs.input.learn import LearnDetector
from gcs.input.mapping import Mapping


class BindingsTab(QWidget):
    LEARN_TIMEOUT_S = 10.0

    def __init__(self, bus, store, payload_actions, clock=time.monotonic):
        super().__init__()
        self._bus, self._store, self._clock = bus, store, clock
        self._payload_actions = list(payload_actions)
        self._editor = None
        self._profile = None
        self._learning = None          # the action being learned, or None
        self._detector = None
        self._learn_started = 0.0

        top = QHBoxLayout()
        self._profiles = QComboBox()
        self._reload = QPushButton("Reload from file")
        self._save = QPushButton("Save")
        self._activate = QPushButton("Activate this profile")
        self._cancel = QPushButton("Cancel learning")
        self._cancel.hide()
        self._active_label = QLabel("Active: -")
        for widget in (QLabel("Profile:"), self._profiles, self._reload, self._save,
                       self._activate, self._active_label):
            top.addWidget(widget)
        top.addStretch()

        self._warning = QLabel()                 # conflicts show here in red (R9)
        self._warning.setStyleSheet("color:#d13b3b; font-weight:bold;")
        self._hint = QLabel("Click Learn next to an action, then press or move the input.")
        self._table = QTableWidget(0, 6)
        self._table.setHorizontalHeaderLabels(
            ["Action", "Type", "Bound to", "Invert", "", ""])
        self._table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        self._table.verticalHeader().hide()

        layout = QVBoxLayout(self)
        layout.addLayout(top)
        layout.addWidget(self._warning)
        row = QHBoxLayout()
        row.addWidget(self._hint)
        row.addWidget(self._cancel)
        layout.addLayout(row)
        layout.addWidget(self._table)

        self._profiles.addItems(store.list_names())
        self._profiles.currentTextChanged.connect(self._on_profile_chosen)
        self._reload.clicked.connect(lambda: self._load(self._profiles.currentText()))
        self._save.clicked.connect(self._save_profile)
        self._activate.clicked.connect(self._activate_profile)
        self._cancel.clicked.connect(lambda: self._finish_learn("Learning cancelled."))
        if self._profiles.count():
            self._load(self._profiles.currentText())

    # ------------------------------------------------------------------ events from the window

    def set_active_profile(self, name):
        self._active_label.setText(f"Active: {name}")

    def on_raw(self, event):
        """Called with every RawInput. Only does work while learning (R7)."""
        if self._detector is None:
            return
        result = self._detector.feed(event.axes, event.buttons)
        if result is None:
            return
        action = self._learning
        try:
            self._editor.bind(action, result.raw, result.kind, result.rest_value)
        except ValueError as exc:
            self._finish_learn(str(exc))
            return
        self._finish_learn(f"Bound '{action}' to {result.raw}.")

    def tick(self, now):
        if self._learning and now - self._learn_started > self.LEARN_TIMEOUT_S:
            self._finish_learn("Learning timed out.")

    # ------------------------------------------------------------------ profile handling

    def _on_profile_chosen(self, name):
        if not name or name == self._profile:
            return
        if self._editor is not None and self._editor.dirty:
            answer = QMessageBox.question(self, "Unsaved changes", "Discard unsaved changes?")
            if answer != QMessageBox.StandardButton.Yes:
                self._profiles.blockSignals(True)
                self._profiles.setCurrentText(self._profile)
                self._profiles.blockSignals(False)
                return
        self._load(name)

    def _load(self, name):
        try:
            self._editor = BindingEditor(self._store.load_dict(name), self._payload_actions)
        except (OSError, ValueError) as exc:
            self._hint.setText(f"Could not load profile '{name}': {exc}")
            return
        self._profile = name
        self._hint.setText(f"Loaded '{name}'. Click Learn next to an action.")
        self._render()

    def _save_profile(self):
        try:
            data = self._editor.to_dict()
            data["name"] = self._profile        # the file name is the profile's identity
            self._store.save(Mapping.from_dict(data))
        except (ValueError, OSError) as exc:
            QMessageBox.warning(self, "Cannot save", str(exc))
            return
        self._editor.mark_saved()
        self._hint.setText("Saved. If this profile is active, it reloads by itself within a second.")
        self._refresh_buttons()

    def _activate_profile(self):
        if self._profile:
            self._bus.publish(LoadProfileRequest(self._profile))

    # ------------------------------------------------------------------ learn mode

    def _start_learn(self, action):
        kind = self._editor.kind_for(action)
        self._learning = action
        self._detector = LearnDetector(kind)
        self._learn_started = self._clock()
        what = "move the stick or trigger" if kind == "axis" else "press the button or key"
        self._hint.setText(f"Learning '{action}': {what} now ({int(self.LEARN_TIMEOUT_S)} s).")
        self._cancel.show()
        self._set_learn_enabled(False)

    def _finish_learn(self, message):
        self._learning = None
        self._detector = None
        self._cancel.hide()
        self._hint.setText(message)
        self._render()

    def _set_learn_enabled(self, enabled):
        for row in range(self._table.rowCount()):
            for column in (4, 5):
                widget = self._table.cellWidget(row, column)
                if widget is not None:
                    widget.setEnabled(enabled)

    # ------------------------------------------------------------------ drawing

    def _render(self):
        editor = self._editor
        if editor is None:
            return
        conflicts = editor.conflicts()
        actions = editor.actions()
        self._table.setRowCount(0)
        self._table.setRowCount(len(actions))
        for row, action in enumerate(actions):
            kind = editor.kind_for(action)
            entries = editor.inputs_for(action)
            bound = ", ".join(
                e.raw + (" (!)" if e.raw in conflicts else "") for e in entries) or "-"
            for column, text in enumerate((action, kind, bound)):
                item = QTableWidgetItem(text)
                item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
                if any(e.raw in conflicts for e in entries):
                    item.setBackground(QColor("#f5c6c6"))
                    item.setForeground(QColor("#7a1010"))
                self._table.setItem(row, column, item)

            invert = QCheckBox()
            invert.setEnabled(kind == "axis" and bool(entries))
            invert.setChecked(bool(entries) and entries[0].invert and kind == "axis")
            invert.toggled.connect(lambda value, a=action: self._set_invert(a, value))
            self._table.setCellWidget(row, 3, invert)

            learn, clear = QPushButton("Learn"), QPushButton("Clear")
            learn.clicked.connect(lambda _=False, a=action: self._start_learn(a))
            clear.clicked.connect(lambda _=False, a=action: self._clear(a))
            self._table.setCellWidget(row, 4, learn)
            self._table.setCellWidget(row, 5, clear)
        self._table.resizeColumnToContents(0)
        self._refresh_buttons()

    def _set_invert(self, action, value):
        self._editor.set_invert(action, value)
        self._refresh_buttons()                  # no re-render: this runs inside the checkbox

    def _clear(self, action):
        self._editor.unbind(action)
        # Redraw AFTER this click handler returns: it would delete the button being clicked.
        QTimer.singleShot(0, self._render)

    def _refresh_buttons(self):
        editor = self._editor
        warnings = editor.warnings() if editor else []
        self._warning.setText("\n".join(f"Conflict: {w}" for w in warnings))
        self._save.setEnabled(bool(editor) and not warnings and editor.dirty)