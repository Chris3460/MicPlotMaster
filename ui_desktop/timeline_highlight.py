"""
Actor highlighting for the Timeline.

Click any actor's name in the timeline (or pick them from the "Highlight actor" box) and
every cell where that actor appears gets a blue frame while the rest of the grid fades back,
so one person can be followed across the whole show.

  - Click the same actor again, click an empty cell, press Esc, or use Clear to turn it off.
  - If a cell has several names, the one you clicked on is used.
  - The existing colors (green start / red end / yellow single) and the right-click menu
    are untouched: this attaches to TimelineView from outside and never edits its code.

Usage:  highlighter = TimelineHighlighter(timeline_view)     # keep a reference to it
"""
from __future__ import annotations

from PyQt6.QtCore import QObject, Qt
from PyQt6.QtGui import QColor, QCursor, QKeySequence, QPainter, QPalette, QPen, QShortcut
from PyQt6.QtWidgets import (
    QComboBox,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QStyledItemDelegate,
)

ACCENT = QColor("#1F6FEB")
FIRST_MIC_ROW = 2            # row 0 = legend, row 1 = pages


class _HighlightDelegate(QStyledItemDelegate):
    def __init__(self, owner: "TimelineHighlighter", parent=None):
        super().__init__(parent)
        self.owner = owner

    def paint(self, painter: QPainter, option, index):
        super().paint(painter, option, index)
        owner = self.owner
        if not owner.actor or index.row() < FIRST_MIC_ROW:
            return

        painter.save()
        if (index.row(), index.column()) in owner.cells_by_actor.get(owner.actor, ()):
            painter.setPen(QPen(ACCENT, 3))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRect(option.rect.adjusted(1, 1, -2, -2))
        else:
            fade = QColor(option.palette.color(QPalette.ColorRole.Base))
            fade.setAlpha(175)
            painter.fillRect(option.rect, fade)
        painter.restore()


class TimelineHighlighter(QObject):
    def __init__(self, timeline):
        super().__init__(timeline)
        self.timeline = timeline
        self.table = timeline.table
        self.actor: str | None = None
        self.cells_by_actor: dict[str, set[tuple[int, int]]] = {}

        # ---- toolbar above the grid -------------------------------------
        self.combo = QComboBox()
        self.combo.setEditable(True)
        self.combo.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self.combo.setMinimumWidth(220)
        self.combo.lineEdit().setPlaceholderText("Find an actor...")
        self.combo.activated.connect(self._on_combo)

        self.btn_clear = QPushButton("Clear")
        self.btn_clear.clicked.connect(self.clear)

        self.info = QLabel("Click an actor in the grid to follow them through the show.")
        self.info.setTextFormat(Qt.TextFormat.RichText)
        self.info.setStyleSheet("color: palette(mid);")

        row = QHBoxLayout()
        row.addWidget(QLabel("Highlight actor:"))
        row.addWidget(self.combo)
        row.addWidget(self.btn_clear)
        row.addSpacing(12)
        row.addWidget(self.info, 1)
        timeline.layout().insertLayout(0, row)

        # ---- hook into the grid -----------------------------------------
        self.table.setItemDelegate(_HighlightDelegate(self, self.table))
        self.table.cellClicked.connect(self._on_cell_clicked)
        esc = QShortcut(QKeySequence("Esc"), timeline)
        esc.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        esc.activated.connect(self.clear)

        # The timeline rebuilds itself from scratch on every refresh; re-index afterwards.
        original_build = timeline.build_timeline

        def build_and_reindex():
            original_build()
            self._reindex()

        timeline.build_timeline = build_and_reindex
        self._reindex()

    # ------------------------------------------------------------------
    # Index: which cells does each actor occupy?
    # ------------------------------------------------------------------
    def _reindex(self):
        cells: dict[str, set[tuple[int, int]]] = {}
        for r in range(FIRST_MIC_ROW, self.table.rowCount()):
            for c in range(self.table.columnCount()):
                item = self.table.item(r, c)
                if item is None:
                    continue
                for name in self.timeline._parse_cell_actors(item):
                    cells.setdefault(name, set()).add((r, c))
        self.cells_by_actor = cells

        self.combo.blockSignals(True)
        self.combo.clear()
        self.combo.addItems(sorted(cells, key=str.casefold))
        self.combo.setCurrentIndex(-1)
        self.combo.blockSignals(False)

        if self.actor and self.actor not in cells:
            self.actor = None            # that actor is gone from the plan
        self._refresh_view()

    # ------------------------------------------------------------------
    # Choosing / clearing
    # ------------------------------------------------------------------
    def set_actor(self, actor: str | None, scroll: bool = False):
        self.actor = actor if actor in self.cells_by_actor else None
        self._refresh_view()
        if scroll and self.actor:
            first = min(self.cells_by_actor[self.actor], key=lambda rc: (rc[1], rc[0]))
            item = self.table.item(*first)
            if item is not None:
                self.table.scrollToItem(item, self.table.ScrollHint.EnsureVisible)

    def clear(self):
        self.set_actor(None)

    def _on_combo(self, _index: int):
        self.set_actor(self.combo.currentText().strip(), scroll=True)

    def _actor_at(self, row: int, col: int, y_in_cell: float | None = None) -> str | None:
        """The actor under a click; with several names in one cell, the line that was clicked."""
        item = self.table.item(row, col)
        if item is None:
            return None
        names = self.timeline._parse_cell_actors(item)
        if not names:
            return None
        if len(names) == 1 or y_in_cell is None:
            return names[0]
        return names[min(len(names) - 1, max(0, int(y_in_cell * len(names))))]

    def _on_cell_clicked(self, row: int, col: int, y_in_cell: float | None = None):
        if row < FIRST_MIC_ROW:
            return
        if y_in_cell is None:                        # real click: find where inside the cell
            item = self.table.item(row, col)
            if item is not None:
                rect = self.table.visualItemRect(item)
                pos = self.table.viewport().mapFromGlobal(QCursor.pos())
                if rect.height() > 0:
                    y_in_cell = (pos.y() - rect.top()) / rect.height()
        actor = self._actor_at(row, col, y_in_cell)
        if actor is None or actor == self.actor:     # empty cell or same actor again: off
            self.clear()
        else:
            self.set_actor(actor)

    # ------------------------------------------------------------------
    def _refresh_view(self):
        self.combo.blockSignals(True)
        self.combo.setCurrentText(self.actor or "")
        self.combo.blockSignals(False)
        self.btn_clear.setEnabled(self.actor is not None)

        self.info.setStyleSheet("" if self.actor else "color: palette(mid);")
        if not self.actor:
            self.info.setText("Click an actor in the grid to follow them through the show.")
        else:
            cells = self.cells_by_actor[self.actor]
            scenes = {c for _, c in cells}
            mics = []
            for r in sorted({r for r, _ in cells}):
                header = self.table.verticalHeaderItem(r)
                label = header.text() if header else f"row {r}"
                if label not in mics:
                    mics.append(label)
            where = ", ".join(mics)
            if len(mics) > 1:
                where += " (moves between mics)"
            self.info.setText(
                f"<b>{self.actor}</b> &mdash; {where} &middot; "
                f"in {len(scenes)} of {self.table.columnCount()} scenes &middot; "
                f"click again or press Esc to clear"
            )
        self.table.viewport().update()
