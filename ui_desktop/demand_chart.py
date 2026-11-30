"""
Mic demand chart (Microphones step).

One bar per scene = how many people are on stage and need a mic in that scene.
A dashed line shows how many mics are available; bars that go above it turn red
(those scenes cannot be covered with the mics you have, sharing can't help because
two people on stage at the same time can never share a mic).

Hover a bar for who is on stage. Click a bar to open that scene on the Show step.
"""
from __future__ import annotations

import math

from PyQt6.QtCore import QPointF, QRectF, Qt, pyqtSignal
from PyQt6.QtGui import QColor, QFontMetrics, QPainter, QPalette, QPen
from PyQt6.QtWidgets import QFrame, QHBoxLayout, QLabel, QToolButton, QToolTip, QVBoxLayout, QWidget

from ui_desktop import project_ops as ops

OVER_COLOR = QColor("#C0392B")      # scenes that need more mics than you have
LINE_COLOR = QColor("#E67E22")      # available-mics line


class DemandChart(QWidget):
    scene_clicked = pyqtSignal(int)

    LEFT, RIGHT, TOP, BOTTOM = 34, 10, 8, 20

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumHeight(150)
        self.setMouseTracking(True)
        self.counts: list[int] = []
        self.actors: list[list[str]] = []
        self.labels: list[str] = []
        self.available = 0
        self._hover = -1

    # ------------------------------------------------------------------
    def set_data(self, per_scene: list[list[str]], labels: list[str], available: int):
        self.actors = per_scene
        self.counts = [len(a) for a in per_scene]
        self.labels = labels
        self.available = max(0, int(available))
        self._hover = -1
        self.update()

    # ------------------------------------------------------------------
    def _plot(self) -> QRectF:
        return QRectF(
            self.LEFT, self.TOP,
            max(10, self.width() - self.LEFT - self.RIGHT),
            max(10, self.height() - self.TOP - self.BOTTOM),
        )

    def _axis(self) -> tuple[int, int]:
        """(top of the y axis, gridline step)."""
        top = max(max(self.counts, default=0), self.available, 1)
        step = 1
        for step in (1, 2, 5, 10, 20, 25, 50, 100):
            if top / step <= 5:
                break
        return int(math.ceil(top / step) * step), step

    def _index_at(self, x: float) -> int:
        r, n = self._plot(), len(self.counts)
        if not n or not (r.left() <= x < r.right()):
            return -1
        return min(n - 1, int((x - r.left()) / (r.width() / n)))

    # ------------------------------------------------------------------
    def paintEvent(self, _event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        pal = self.palette()
        text = pal.color(QPalette.ColorRole.Text)
        grid = QColor(pal.color(QPalette.ColorRole.Mid))
        grid.setAlpha(120)
        bar = QColor(pal.color(QPalette.ColorRole.Highlight))

        r, n = self._plot(), len(self.counts)
        if n == 0:
            p.setPen(text)
            p.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter,
                       "Add scenes and cast characters to see mic demand.")
            return

        ymax, step = self._axis()

        def y_of(v: float) -> float:
            return r.bottom() - (v / ymax) * r.height()

        # gridlines + y labels
        small = p.font()
        small.setPointSize(max(7, small.pointSize() - 1))
        p.setFont(small)
        for v in range(0, ymax + 1, step):
            y = y_of(v)
            p.setPen(QPen(grid, 1))
            p.drawLine(QPointF(r.left(), y), QPointF(r.right(), y))
            p.setPen(text)
            p.drawText(QRectF(0, y - 8, self.LEFT - 5, 16),
                       Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, str(v))

        pitch = r.width() / n
        gap = 1.0 if pitch >= 5 else 0.0
        peak = max(self.counts)

        # hovered column
        if self._hover >= 0:
            hl = QColor(bar)
            hl.setAlpha(40)
            p.fillRect(QRectF(r.left() + self._hover * pitch, r.top(), pitch, r.height()), hl)

        # bars
        for i, c in enumerate(self.counts):
            if c == 0:
                continue
            h = (c / ymax) * r.height()
            rect = QRectF(r.left() + i * pitch + gap / 2, r.bottom() - h, max(1.0, pitch - gap), h)
            over = self.available and c > self.available
            p.fillRect(rect, OVER_COLOR if over else bar)
            if c == peak and pitch >= 5:
                p.setPen(QPen(text, 1))
                p.drawRect(rect)

        # available-mics line
        if self.available:
            y = y_of(self.available)
            pen = QPen(LINE_COLOR, 2, Qt.PenStyle.DashLine)
            p.setPen(pen)
            p.drawLine(QPointF(r.left(), y), QPointF(r.right(), y))

            label = f"{self.available} mics available"
            fm = QFontMetrics(p.font())
            w = fm.horizontalAdvance(label) + 10
            # above the line, unless the line is at the very top of the chart: then below it
            box = QRectF(r.right() - w - 2, y - 17 if y - 17 >= 0 else y + 3, w, 15)
            bg = QColor(pal.color(QPalette.ColorRole.Window))
            bg.setAlpha(220)
            p.fillRect(box, bg)
            p.setPen(LINE_COLOR.darker(115))
            p.drawText(box, Qt.AlignmentFlag.AlignCenter, label)

        # x labels: scene numbers, thinned out so they never overlap
        every = max(1, int(math.ceil(28 / pitch)))
        p.setPen(text)
        for i in range(0, n, every):
            p.drawText(QRectF(r.left() + i * pitch - 10 + pitch / 2, r.bottom() + 2, 20, 16),
                       Qt.AlignmentFlag.AlignCenter, str(i + 1))

    # ------------------------------------------------------------------
    def _tip(self, i: int) -> str:
        names = self.actors[i]
        shown = ", ".join(names[:14]) + (f" (+{len(names) - 14} more)" if len(names) > 14 else "")
        head = f"{self.labels[i]}\n{len(names)} mic{'s' if len(names) != 1 else ''} in use"
        if self.available and len(names) > self.available:
            head += f"  -  {len(names) - self.available} more than you have"
        return head + (f"\n{shown}" if names else "")

    def mouseMoveEvent(self, event):
        i = self._index_at(event.position().x())
        if i != self._hover:
            self._hover = i
            self.update()
            if i >= 0:
                QToolTip.showText(event.globalPosition().toPoint(), self._tip(i), self)
            else:
                QToolTip.hideText()
        self.setCursor(Qt.CursorShape.PointingHandCursor if i >= 0 else Qt.CursorShape.ArrowCursor)

    def leaveEvent(self, _event):
        self._hover = -1
        self.update()

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            i = self._index_at(event.position().x())
            if i >= 0:
                self.scene_clicked.emit(i)


class DemandPanel(QFrame):
    """Collapsible panel: one-paragraph verdict + the chart."""

    scene_clicked = pyqtSignal(int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFrameShape(QFrame.Shape.StyledPanel)

        self.toggle = QToolButton()
        self.toggle.setText("Mic demand by scene")
        self.toggle.setCheckable(True)
        self.toggle.setChecked(True)
        self.toggle.setArrowType(Qt.ArrowType.DownArrow)
        self.toggle.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.toggle.setAutoRaise(True)
        self.toggle.toggled.connect(self._on_toggled)

        hint = QLabel("Hover a bar to see who is on stage. Click a bar to open that scene.")
        hint.setStyleSheet("color: palette(mid);")

        head = QHBoxLayout()
        head.addWidget(self.toggle)
        head.addStretch(1)
        head.addWidget(hint)

        self.summary = QLabel()
        self.summary.setTextFormat(Qt.TextFormat.RichText)
        self.summary.setWordWrap(True)

        self.chart = DemandChart()
        self.chart.scene_clicked.connect(self.scene_clicked.emit)

        self.body = QWidget()
        body = QVBoxLayout(self.body)
        body.setContentsMargins(4, 0, 4, 4)
        body.addWidget(self.summary)
        body.addWidget(self.chart)

        root = QVBoxLayout(self)
        root.setContentsMargins(6, 4, 6, 4)
        root.addLayout(head)
        root.addWidget(self.body)

    def _on_toggled(self, on: bool):
        self.toggle.setArrowType(Qt.ArrowType.DownArrow if on else Qt.ArrowType.RightArrow)
        self.body.setVisible(on)

    # ------------------------------------------------------------------
    def set_data(self, per_scene, labels, available: int, max_sharers: int):
        self.chart.set_data(per_scene, labels, available)
        info = ops.demand_summary(per_scene, available, max_sharers)

        if not info["people"]:
            self.summary.setText("No one needs a mic yet. Add characters to scenes and cast them.")
            return

        peak, people, lower = info["peak"], info["people"], info["lower_bound"]
        first = info["peak_scenes"][0]
        also = len(info["peak_scenes"]) - 1
        where = labels[first] + (f" (and {also} other scene{'s' if also != 1 else ''})" if also else "")
        k = max(1, int(max_sharers))

        facts = (
            f"<b>Busiest scene:</b> {peak} mics in use at once &mdash; {where}<br>"
            f"<b>{people}</b> people need mics in total (that many mics if nobody shared). "
            f"<b>Fewest mics that could possibly work:</b> {lower}"
            + (f" (up to {k} per mic)" if k > 1 else "")
        )

        over = info["over_scenes"]
        if available < lower:
            reason = (
                f"{len(over)} scene{'s' if len(over) != 1 else ''} need more mics than you have (red bars)"
                if over else f"{people} people can't fit on {available} mics even at {k} per mic"
            )
            verdict = (
                f"<span style='color:#C0392B'><b>&#9888; Not enough mics.</b></span> "
                f"You have {available} but need at least {lower}: {reason}."
            )
        elif available >= people:
            verdict = (
                f"<span style='color:#2E7D32'><b>&#10003; {available} mics covers everyone</b></span> "
                f"with a mic each, so no sharing is needed."
            )
        else:
            verdict = (
                f"<span style='color:#2E7D32'><b>&#10003; {available} mics is enough on paper.</b></span> "
                f"At least {info['must_share']} people will have to share a mic. Auto-Assign decides "
                f"who, and whether the real scene overlaps allow it."
            )
        self.summary.setText(facts + "<br>" + verdict)
