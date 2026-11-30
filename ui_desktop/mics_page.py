"""
Step 3: Microphones.

One place for everything mic-related:
  - mic count + max sharers (only relevant here, so they live here)
  - an Auto | Manual mode toggle
  - Auto: results table with the explanation for the selected mic beside it
  - Manual: the existing manual assignment workspace
"""
from __future__ import annotations

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QSplitter,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from ui_desktop.layout_widgets import SegmentedToggle


class MicsPage(QWidget):
    AUTO = 0
    MANUAL = 1

    def __init__(
        self,
        max_sharers,
        available_mics,
        btn_generate,
        tbl_assignments,
        txt_explanation,
        manual_tab,
        banner=None,
        demand_panel=None,
        parent=None,
    ):
        super().__init__(parent)
        self.btn_generate = btn_generate

        # ---- Header strip -------------------------------------------------
        self.mode_toggle = SegmentedToggle(["Auto-assign", "Manual"])
        self.mode_toggle.changed.connect(self._on_mode_changed)

        header = QHBoxLayout()
        header.addWidget(QLabel("Mode:"))
        header.addWidget(self.mode_toggle)
        header.addSpacing(24)
        header.addWidget(QLabel("Available microphones:"))
        header.addWidget(available_mics)
        header.addSpacing(12)
        header.addWidget(QLabel("Max sharers per mic:"))
        header.addWidget(max_sharers)
        header.addStretch(1)
        header.addWidget(btn_generate)

        # ---- Auto view: results + explanation side by side ----------------
        tbl_assignments.setSelectionBehavior(tbl_assignments.SelectionBehavior.SelectRows)
        tbl_assignments.setSelectionMode(tbl_assignments.SelectionMode.SingleSelection)
        tbl_assignments.verticalHeader().setVisible(False)
        txt_explanation.setPlaceholderText(
            "No mic plan yet.\n\n"
            "Click 'Auto-Assign Microphones' to build one. Then click any mic on the left "
            "to see why it is set up that way."
        )

        left = QWidget()
        left_lay = QVBoxLayout(left)
        left_lay.setContentsMargins(0, 0, 0, 0)
        left_lay.addWidget(QLabel("Mic assignments"))
        left_lay.addWidget(tbl_assignments)

        right = QWidget()
        right_lay = QVBoxLayout(right)
        right_lay.setContentsMargins(0, 0, 0, 0)
        right_lay.addWidget(QLabel("Why the plan looks like this (click a mic to jump to it)"))
        right_lay.addWidget(txt_explanation)

        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.addWidget(left)
        splitter.addWidget(right)
        splitter.setStretchFactor(0, 2)
        splitter.setStretchFactor(1, 3)
        splitter.setChildrenCollapsible(False)

        # ---- Stack: Auto | Manual ------------------------------------------
        self.stack = QStackedWidget()
        self.stack.addWidget(splitter)      # AUTO
        self.stack.addWidget(manual_tab)    # MANUAL

        root = QVBoxLayout(self)
        if banner is not None:
            root.addWidget(banner)
        root.addLayout(header)
        if demand_panel is not None:
            root.addWidget(demand_panel)
        root.addWidget(self.stack, 1)

        self._on_mode_changed(self.AUTO)

    # -----------------------------------------------------------------
    def _on_mode_changed(self, index: int):
        self.stack.setCurrentIndex(index)
        # Auto-Assign would overwrite a hand-built plan, so hide it in manual mode.
        self.btn_generate.setVisible(index == self.AUTO)

    def show_auto(self):
        self.mode_toggle.setCurrentIndex(self.AUTO)

    def show_manual(self):
        self.mode_toggle.setCurrentIndex(self.MANUAL)

    def is_manual(self) -> bool:
        return self.mode_toggle.currentIndex() == self.MANUAL
