"""
Manual mic assignment as ONE screen (replaces the Compatible Groups | Mic Groups sub-tabs).

    +-------------------------------------------+---------------------------+
    |                                           | Unassigned actors         |
    |   Mic grid (one row per mic)              |   [Mark Complete] [Undo]  |
    |   Mic | Actor 1 | Actor 2                 +---------------------------+
    |                                           | Who can share a mic       |
    |                                           +---------------------------+
    |                                           | Cannot share with anyone  |
    |                                           +---------------------------+
    |                                           | Hidden actors             |
    +-------------------------------------------+---------------------------+
    [capacity check (collapsed)]   [advanced overrides (collapsed)]

This is a thin subclass: every behavior (filtering, hover tips, completion, syncing with the
timeline) is the original ManualMicAssignmentTab's. Only the arrangement of its widgets changes.
"""
from __future__ import annotations

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QSplitter,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from ui_desktop.manual_mic_assignment import ManualMicAssignmentTab

MIN_COMBO_WIDTH = 160           # the original forces 260 px per actor column, which overflows


class CollapsibleSection(QWidget):
    """A one-line header that shows / hides its body."""

    def __init__(self, title: str, body: QWidget, expanded: bool = False, parent=None):
        super().__init__(parent)
        self.toggle = QToolButton()
        self.toggle.setAutoRaise(True)
        self.toggle.setCheckable(True)
        self.toggle.setChecked(expanded)
        self.toggle.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.toggle.toggled.connect(self._on_toggled)

        self.body = body
        self.body.setVisible(expanded)

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        root.addWidget(self.toggle, 0, Qt.AlignmentFlag.AlignLeft)
        root.addWidget(self.body)
        self.set_title(title)
        self._on_toggled(expanded)

    def set_title(self, title: str, color: str = ""):
        self.toggle.setText(title)
        self.toggle.setStyleSheet(f"QToolButton {{ color: {color}; font-weight: bold; }}" if color else "")

    def _on_toggled(self, on: bool):
        self.toggle.setArrowType(Qt.ArrowType.DownArrow if on else Qt.ArrowType.RightArrow)
        self.body.setVisible(on)


def _heading(text: str) -> QLabel:
    label = QLabel(f"<b>{text}</b>")
    label.setTextFormat(Qt.TextFormat.RichText)
    return label


class ManualMicWorkspace(ManualMicAssignmentTab):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._relayout()
        self._update_feasibility_banner()
        self._update_override_title()

    # ------------------------------------------------------------------
    # Small overrides (call the original first)
    # ------------------------------------------------------------------
    def _rebuild_groups_table(self, keep_existing: bool):
        super()._rebuild_groups_table(keep_existing)
        for r in range(self.groups_table.rowCount()):
            for c in range(1, self.groups_table.columnCount()):
                combo = self.groups_table.cellWidget(r, c)
                if combo is not None:
                    combo.setMinimumWidth(MIN_COMBO_WIDTH)

    def _update_feasibility_banner(self):
        super()._update_feasibility_banner()
        section = getattr(self, "_capacity_section", None)
        if section is None:                # still inside the base __init__
            return
        text = self.feasibility_label.text().strip()
        if "PASS" in text:
            title, color = "Capacity check: OK", "#2E7D32"
        elif "tight" in text.lower():
            title, color = "Capacity check: tight", "#B26A00"
        else:                                  # e.g. "No actors currently require microphones..."
            title, color = (text.split("\n", 1)[0] or "Capacity check"), ""
        section.set_title(title + ("   (click for details)" if "\n" in text else ""), color)

    def _update_override_title(self, *_):
        section = getattr(self, "_override_section", None)
        if section is None:
            return
        active = (
            self.allow_assigned_override_checkbox.isChecked()
            or self.allow_incompatible_override_checkbox.isChecked()
        )
        if active:
            section.set_title("Advanced overrides: ON", "#B26A00")
        else:
            section.set_title("Advanced overrides")

    # ------------------------------------------------------------------
    # The new arrangement
    # ------------------------------------------------------------------
    def _relayout(self):
        keep = [
            self.groups_table, self.compat_groups_table, self.forced_solo_table,
            self.feasibility_label, self.allow_multi_checkbox,
            self.allow_assigned_override_checkbox, self.allow_incompatible_override_checkbox,
            self.unassigned_list, self.btn_mark_complete, self.btn_unmark_complete,
            self.hidden_list,
        ]
        # Take the widgets we are reusing out of the old tabs / layouts ...
        for w in keep:
            w.setParent(None)
        # ... then throw the old structure (tabs, pages, labels, layouts) away.
        QWidget().setLayout(self.layout())
        self.tabs = None

        # ---- left: the mic grid -------------------------------------
        left = QWidget()
        left_lay = QVBoxLayout(left)
        left_lay.setContentsMargins(0, 0, 6, 0)
        left_lay.addWidget(_heading("Mics"))
        left_lay.addWidget(self.groups_table, 1)

        # ---- right: work queue + references -------------------------
        def panel(title: str, *widgets) -> QWidget:
            box = QWidget()
            lay = QVBoxLayout(box)
            lay.setContentsMargins(6, 0, 0, 0)
            lay.addWidget(_heading(title))
            for w in widgets:
                if isinstance(w, QHBoxLayout):
                    lay.addLayout(w)
                else:
                    lay.addWidget(w, 1 if hasattr(w, "setRowCount") or hasattr(w, "addItems") else 0)
            return box

        buttons = QHBoxLayout()
        buttons.addWidget(self.btn_mark_complete)
        buttons.addWidget(self.btn_unmark_complete)

        right = QSplitter(Qt.Orientation.Vertical)
        right.addWidget(panel("Unassigned actors", self.unassigned_list, buttons))
        right.addWidget(panel("Who can share a mic", self.compat_groups_table))
        right.addWidget(panel("Cannot share with anyone", self.forced_solo_table))
        right.addWidget(panel("Hidden actors (completed or already assigned)", self.hidden_list))
        right.setChildrenCollapsible(False)
        for i, stretch in enumerate((4, 4, 2, 2)):
            right.setStretchFactor(i, stretch)

        main = QSplitter(Qt.Orientation.Horizontal)
        main.addWidget(left)
        main.addWidget(right)
        main.setChildrenCollapsible(False)
        main.setStretchFactor(0, 3)
        main.setStretchFactor(1, 2)

        # ---- top strips: capacity + advanced (both collapsed) --------
        self.feasibility_label.setStyleSheet("padding: 2px 4px 6px 22px;")
        self._capacity_section = CollapsibleSection("Capacity check", self.feasibility_label)

        overrides = QWidget()
        ov_lay = QVBoxLayout(overrides)
        ov_lay.setContentsMargins(22, 0, 0, 4)
        ov_lay.addWidget(self.allow_assigned_override_checkbox)
        ov_lay.addWidget(self.allow_incompatible_override_checkbox)
        self._override_section = CollapsibleSection("Advanced overrides", overrides)
        self.allow_assigned_override_checkbox.stateChanged.connect(self._update_override_title)
        self.allow_incompatible_override_checkbox.stateChanged.connect(self._update_override_title)

        top_edge = Qt.AlignmentFlag.AlignTop
        top = QHBoxLayout()
        top.addWidget(self._capacity_section, 0, top_edge)
        top.addSpacing(16)
        top.addWidget(self.allow_multi_checkbox, 0, top_edge)
        top.addStretch(1)
        top.addWidget(self._override_section, 0, top_edge)

        root = QVBoxLayout()
        root.setContentsMargins(0, 0, 0, 0)
        root.addLayout(top)
        root.addWidget(main, 1)
        self.setLayout(root)

        # Show the first sensible split (the splitter is fine-tunable by the user)
        main.setSizes([620, 420])
        right.setSizes([220, 220, 110, 110])
