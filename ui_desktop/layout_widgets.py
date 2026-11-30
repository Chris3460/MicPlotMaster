"""
Small reusable widgets for the workflow-style layout.
"""
from __future__ import annotations

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtGui import QFont, QWheelEvent
from PyQt6.QtWidgets import (
    QButtonGroup,
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QStackedWidget,
    QTableWidget,
    QVBoxLayout,
    QWidget,
)


class NoScrollComboBox(QComboBox):
    """Mouse wheel only changes the value while the popup is open (prevents accidents in tables)."""

    def wheelEvent(self, event: QWheelEvent):
        if self.view().isVisible():
            super().wheelEvent(event)
        else:
            event.ignore()


class ResultsTable(QTableWidget):
    """
    QTableWidget whose LAST column always fills the remaining width, even after the
    owner calls resizeColumnsToContents() (which would otherwise shrink it).
    """

    def _fill_last_column(self):
        n = self.columnCount()
        if n == 0:
            return
        used = sum(self.columnWidth(i) for i in range(n - 1))
        self.setColumnWidth(n - 1, max(self.columnWidth(n - 1), self.viewport().width() - used))

    def resizeColumnsToContents(self):
        super().resizeColumnsToContents()
        self._fill_last_column()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._fill_last_column()


class SegmentedToggle(QWidget):
    """A row of mutually exclusive buttons, e.g.  [ Auto-assign | Manual ]."""

    changed = pyqtSignal(int)

    def __init__(self, labels: list[str], parent=None):
        super().__init__(parent)
        self._group = QButtonGroup(self)
        self._group.setExclusive(True)
        self._buttons: list[QPushButton] = []

        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(0)

        for i, text in enumerate(labels):
            b = QPushButton(text)
            b.setCheckable(True)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.setMinimumHeight(30)
            b.setStyleSheet(
                "QPushButton { padding: 4px 16px; border: 1px solid palette(mid); }"
                "QPushButton:checked { background: palette(highlight);"
                " color: palette(highlighted-text); font-weight: bold; }"
            )
            self._group.addButton(b, i)
            self._buttons.append(b)
            row.addWidget(b)

        self._buttons[0].setChecked(True)
        self._group.idClicked.connect(self.changed.emit)

    def currentIndex(self) -> int:
        return self._group.checkedId()

    def setCurrentIndex(self, index: int):
        """Programmatic change; emits `changed` so linked stacks follow."""
        if 0 <= index < len(self._buttons) and self.currentIndex() != index:
            self._buttons[index].setChecked(True)
            self.changed.emit(index)


class StepSidebar(QListWidget):
    """Vertical list of workflow steps, each with an optional status badge."""

    stepChanged = pyqtSignal(str)

    def __init__(self, steps: list[tuple[str, str]], parent=None):
        super().__init__(parent)
        self._keys: list[str] = []
        self._labels: dict[str, str] = {}

        self.setFixedWidth(200)
        self.setFrameShape(QListWidget.Shape.NoFrame)
        self.setSpacing(2)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setStyleSheet(
            "QListWidget { background: palette(window); border-right: 1px solid palette(mid); }"
            "QListWidget::item { padding: 14px 12px; border-radius: 6px; margin: 2px 6px; }"
            "QListWidget::item:selected { background: palette(highlight);"
            " color: palette(highlighted-text); }"
        )

        font = QFont(self.font())
        font.setPointSize(font.pointSize() + 2)
        self.setFont(font)

        for n, (key, label) in enumerate(steps, start=1):
            self._keys.append(key)
            self._labels[key] = f"{n}   {label}"
            self.addItem(QListWidgetItem(self._labels[key]))

        self.currentRowChanged.connect(self._on_row)
        self.setCurrentRow(0)

    def _on_row(self, row: int):
        if 0 <= row < len(self._keys):
            self.stepChanged.emit(self._keys[row])

    def index_of(self, key: str) -> int:
        return self._keys.index(key)

    def select(self, key: str):
        self.setCurrentRow(self.index_of(key))

    def current_key(self) -> str:
        return self._keys[max(0, self.currentRow())]

    def set_badge(self, key: str, badge: str, tooltip: str = ""):
        item = self.item(self.index_of(key))
        base = self._labels[key]
        item.setText(f"{base}    {badge}" if badge else base)
        item.setToolTip(tooltip)


class StaleBanner(QFrame):
    """
    Yellow strip: "this mic plan no longer matches the show".
    Hidden until set_changes() is given at least one change.
    """

    keep_clicked = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("staleBanner")
        # Fixed light colors on purpose: a warning must read the same in any theme.
        self.setStyleSheet(
            "#staleBanner { background: #FFF3CD; border: 1px solid #E0B84C; border-radius: 4px; }"
            "#staleBanner QLabel { color: #5C4400; }"
            "#staleBanner QPushButton { color: #5C4400; background: #FFE49A;"
            " border: 1px solid #E0B84C; padding: 4px 10px; border-radius: 3px; }"
        )
        self.label = QLabel()
        self.label.setWordWrap(True)
        self.btn_keep = QPushButton("Keep this plan anyway")
        self.btn_keep.setToolTip(
            "Use this if the change doesn't matter to the mic plan (for example, "
            "a corrected spelling)."
        )
        self.btn_keep.clicked.connect(self.keep_clicked.emit)

        row = QHBoxLayout(self)
        row.setContentsMargins(10, 6, 10, 6)
        row.addWidget(self.label, 1)
        row.addWidget(self.btn_keep)
        self.setVisible(False)

    def set_changes(self, changes: list[str], hint: str = ""):
        if not changes:
            self.setVisible(False)
            return
        text = "<b>\u26a0 This mic plan is out of date.</b> The show has changed since it was made:<br>"
        text += "<br>".join(f"&bull; {c}" for c in changes)
        if hint:
            text += f"<br>{hint}"
        self.label.setText(text)
        self.setVisible(True)


class ReviewPage(QWidget):
    """Timeline and Final Output Preview behind one toggle."""

    def __init__(self, timeline_view: QWidget, final_output_preview: QWidget, banner=None, parent=None):
        super().__init__(parent)
        self.timeline_view = timeline_view
        self.final_output_preview = final_output_preview

        self.toggle = SegmentedToggle(["Timeline", "Final Output Preview"])
        self.stack = QStackedWidget()
        self.stack.addWidget(timeline_view)
        self.stack.addWidget(final_output_preview)
        self.toggle.changed.connect(self.stack.setCurrentIndex)

        header = QHBoxLayout()
        header.addWidget(self.toggle)
        header.addStretch(1)

        root = QVBoxLayout(self)
        if banner is not None:
            root.addWidget(banner)
        root.addLayout(header)
        root.addWidget(self.stack, 1)

    def show_timeline(self):
        self.toggle.setCurrentIndex(0)

    def show_final_output(self):
        self.toggle.setCurrentIndex(1)
