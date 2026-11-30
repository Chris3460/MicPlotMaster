from __future__ import annotations

import json
import os
from pathlib import Path

RECOVERY_DIR = (
    Path(os.environ["LOCALAPPDATA"])
    / "MicPlotMaster"
)

RECOVERY_FILE = RECOVERY_DIR / "Recovery.mpm2"


from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtGui import QAction, QBrush, QColor, QKeySequence
from PyQt6.QtWidgets import (
    QMainWindow,
    QWidget,
    QDialog,
    QFileDialog,
    QMessageBox,
    QVBoxLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSpinBox,
    QSizePolicy,
    QStackedWidget,
    QTableWidget,
    QTableWidgetItem,
    QTextEdit,
)

from core.project import ProjectData, MicAssignment
from core.optimizer_scored import (
    auto_assign_mics_scored,
    PartialMicAssignmentError,
)
from core.timeline import uncast_characters_used, derive_actor_timelines
from core.scoring import pair_metrics
from core.explain import explain_mic_group
from core.manual_assignment import build_assignments_from_groups
from core.final_output import compute_final_mic_numbering

from ui_desktop.show_page import ShowPage
from ui_desktop.cast_page import CastPage
from ui_desktop.mics_page import MicsPage
from ui_desktop.layout_widgets import StepSidebar, ReviewPage, ResultsTable, StaleBanner
from ui_desktop import labels as L
from ui_desktop import project_ops as ops
from ui_desktop.demand_chart import DemandPanel
from ui_desktop.timeline_highlight import TimelineHighlighter
from ui_desktop.manual_workspace import ManualMicWorkspace
from ui_desktop.timeline_view import TimelineView
from ui_desktop.manual_mic_assignment import ManualMicAssignmentTab
from ui_desktop.final_output_preview import FinalOutputPreview
from ui_desktop.help_tab import HelpTab


from imports.csv_import import (
    import_character_scene_list_csv,
    import_character_actor_list_csv,
    CSVImportError,
)




# Workflow steps shown in the left sidebar: (key, label)
STEPS = [
    ("show", "Show"),
    ("cast", "Cast"),
    ("mics", "Microphones"),
    ("review", "Review & Export"),
]


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Mic Plot Master 3.0.1")

        # -----------------------------
        # Project state
        # -----------------------------
        self.project: ProjectData = ProjectData()
        self.project_path: str | None = None

        # ✅ Canonical mic plan lives on the project (saved/loaded)
        self.assignments = self.project.assignments

        # mic_number -> cursor position in explanation pane
        self.mic_explanation_positions: dict[int, int] = {}
        # mic_number -> adjacency risk count (number of adjacent-boundary events)
        self.mic_adjacency: dict[int, int] = {}
        # mic_number -> list of adjacency event dicts (structured)
        self.mic_adjacency_events: dict[int, list[dict]] = {}
        self._suppress_manual_groups_callback = False

        # -----------------------------
        # Undo / redo history: whole-project snapshots (see _record_change)
        # -----------------------------
        self._history: list[str] = []
        self._history_labels: list[str] = []
        self._hpos = -1
        self._history_busy = False
        self._saved_text = None          # project as of the last save/open (None = never matches)
        self._recovered = False          # this project came from a crash-recovery file
        self._record_timer = QTimer(self)
        self._record_timer.setSingleShot(True)
        self._record_timer.setInterval(300)     # one user action = one undo step
        self._record_timer.timeout.connect(self._record_change)

        # -----------------------------
        # Menu
        # -----------------------------
        # -----------------------------
        file_menu = self.menuBar().addMenu("File")
        edit_menu = self.menuBar().addMenu("Edit")
        help_menu = self.menuBar().addMenu("Help")

        self.act_undo = QAction("Undo", self)
        self.act_undo.setShortcut(QKeySequence("Ctrl+Z"))
        self.act_undo.triggered.connect(self.undo)
        self.act_redo = QAction("Redo", self)
        self.act_redo.setShortcuts([QKeySequence("Ctrl+Shift+Z"), QKeySequence("Ctrl+Y")])
        self.act_redo.triggered.connect(self.redo)
        edit_menu.addAction(self.act_undo)
        edit_menu.addAction(self.act_redo)

        act_user_guide = QAction("User Guide", self)
        act_user_guide.triggered.connect(self.open_user_guide)
        help_menu.addAction(act_user_guide)

        help_menu.addSeparator()

        act_about = QAction("About Mic Plot Master", self)
        act_about.triggered.connect(self.show_about_dialog)
        help_menu.addAction(act_about)

        act_new = QAction("New Project", self)
        act_open = QAction("Open Project…", self)
        act_save = QAction("Save", self)
        act_save_as = QAction("Save As…", self)

        file_menu.addAction(act_new)
        file_menu.addAction(act_open)
        file_menu.addSeparator()
        file_menu.addAction(act_save)
        file_menu.addAction(act_save_as)
        
        # ---- CSV Imports ----
        file_menu.addSeparator()

        act_import_scene_csv = QAction(L.MENU_IMPORT_SCENES, self)
        act_import_scene_csv.setStatusTip(L.TIP_IMPORT_SCENES)
        act_import_cast_csv = QAction(L.MENU_IMPORT_CAST, self)
        act_import_cast_csv.setStatusTip(L.TIP_IMPORT_CAST)

        file_menu.addAction(act_import_scene_csv)
        file_menu.addAction(act_import_cast_csv)

        act_import_scene_csv.triggered.connect(self.import_scene_list_csv)
        act_import_cast_csv.triggered.connect(self.import_cast_list_csv)

        act_new.triggered.connect(self.new_project)
        act_open.triggered.connect(self.open_project)
        act_save.triggered.connect(self.save_project)
        act_save_as.triggered.connect(self.save_project_as)

        # -----------------------------
        # Controls (they are displayed on the Microphones step)
        # -----------------------------
        self.max_sharers = QSpinBox()
        self.max_sharers.setMinimum(1)
        self.max_sharers.setValue(2)

        self.available_mics = QSpinBox()
        self.available_mics.setMinimum(1)
        self.available_mics.setValue(24)

        self.btn_generate = QPushButton("Auto-Assign Microphones")
        self.btn_generate.clicked.connect(self.generate)
        self.available_mics.valueChanged.connect(self._refresh_demand_chart)
        self.max_sharers.valueChanged.connect(self._refresh_demand_chart)

        # -----------------------------
        # Status bar
        # -----------------------------
        self.status = QLabel(
            "Solo mics preferred when possible. Adjacent-scene swaps are flagged as last resort."
        )
        self.status.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.summary_label = QLabel("")
        self.statusBar().addWidget(self.status, 1)
        self.statusBar().addPermanentWidget(self.summary_label)

        # -----------------------------
        # Workflow sidebar + stacked pages
        # -----------------------------
        self.sidebar = StepSidebar(STEPS)
        self.stack = QStackedWidget()
        self.sidebar.stepChanged.connect(self._on_step_changed)

        body = QHBoxLayout()
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(0)
        self.btn_undo = QPushButton("Undo")
        self.btn_redo = QPushButton("Redo")
        self.btn_undo.clicked.connect(self.undo)
        self.btn_redo.clicked.connect(self.redo)
        undo_row = QHBoxLayout()
        undo_row.setContentsMargins(10, 6, 10, 10)
        undo_row.addWidget(self.btn_undo)
        undo_row.addWidget(self.btn_redo)

        left_col = QVBoxLayout()
        left_col.setContentsMargins(0, 0, 0, 0)
        left_col.setSpacing(0)
        left_col.addWidget(self.sidebar, 1)
        left_col.addLayout(undo_row)
        body.addLayout(left_col)
        body.addWidget(self.stack, 1)

        container = QWidget()
        container.setLayout(body)
        self.setCentralWidget(container)

        self._build_pages()
        self._add_navigation_shortcuts()
        self.update_controls()
        self._history_reset()
        self.status.setText(
            "Solo mics preferred when possible. Adjacent-scene swaps are flagged as last resort."
        )

        # Auto-recovery every minute
        self.autosave_timer = QTimer(self)
        self.autosave_timer.timeout.connect(
            self.autosave_recovery
        )
        self.autosave_timer.start(60000)

        # ✅ Render loaded mic plan on initial startup
        if self.assignments:
            self._render_existing_assignments()

        # Check for crash recovery
        self.check_recovery_file()

    # =============================
    # Project lifecycle
    # =============================
    def new_project(self):
        if not self.confirm_discard_changes():
            return
        self.project = ProjectData()
        self.project_path = None
        self.rebind_project()
        self.assignments = self.project.assignments
        self.status.setText("New project created.")

    def open_project(self):
        if not self.confirm_discard_changes():
            return

        path, _ = QFileDialog.getOpenFileName(
            self,
            "Open Mic Plot Master Project",
            filter="Mic Plot Master (*.mpm2)",
        )

        if not path:
            return

        loaded_project = ProjectData.load(path)

        self.project = loaded_project
        self.project_path = path

        # Critical: after loading, make self.assignments point to the loaded
        # project's canonical assignment list.
        self.assignments = self.project.assignments

        self.rebind_project()

        self.status.setText(
            f"Opened project: {path} | Loaded mic packs: {len(self.project.assignments)}"
        )

    def save_project(self):
        if not self.project_path:
            self.save_project_as()
            return
        self.project.save(self.project_path)
        self._mark_saved()
        self.status.setText("Project saved.")

    def save_project_as(self):
        path, _ = QFileDialog.getSaveFileName(
            self, "Save Mic Plot Master Project", filter="Mic Plot Master (*.mpm2)"
        )
        if not path:
            return
        if not path.lower().endswith(".mpm2"):
            path += ".mpm2"
        self.project_path = path
        self.project.save(path)
        self._mark_saved()
        self.status.setText(f"Project saved to {path}")

    def confirm_discard_changes(self, action: str = "continuing") -> bool:
        """True if it is OK to replace/close the current project (offers to save first)."""
        if not self._is_dirty():
            return True
        reply = QMessageBox.question(
            self,
            "Unsaved changes",
            f"Save changes to {self._display_name()} before {action}?",
            QMessageBox.StandardButton.Save
            | QMessageBox.StandardButton.Discard
            | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Save,
        )
        if reply == QMessageBox.StandardButton.Cancel:
            return False
        if reply == QMessageBox.StandardButton.Save:
            self.save_project()
            return not self._is_dirty()      # still dirty = the Save As dialog was cancelled
        return True                           # Discard

    def closeEvent(self, event):
        if self.confirm_discard_changes("closing"):
            self._delete_recovery_file()
            event.accept()
        else:
            event.ignore()

    # =============================
    # Unsaved-changes tracking
    # =============================
    def _is_dirty(self) -> bool:
        return self._state_text() != self._saved_text

    def _display_name(self) -> str:
        if self.project_path:
            return os.path.basename(self.project_path)
        return "Recovered session" if self._recovered else "Untitled"

    def _update_title(self):
        if not hasattr(self, "_saved_text"):
            return
        self.setWindowTitle(f"{self._display_name()}[*] - Mic Plot Master 3.0.1")
        self.setWindowModified(self._is_dirty())

    def _mark_saved(self):
        self._saved_text = self._state_text()
        self._recovered = False
        self._delete_recovery_file()          # nothing unsaved any more
        self._update_title()

    def _delete_recovery_file(self):
        try:
            if RECOVERY_FILE.exists():
                RECOVERY_FILE.unlink()
        except Exception:
            pass

    def rebind_project(self, keep_history: bool = False):
        """
        Rebuild every page for the current project.

        - Assignments are preserved (they live on the project)
        - Mic Assignments + Explanation render immediately
        - Returns to the first step
        """
        self._suppress_manual_groups_callback = True
        try:
            self.assignments = self.project.assignments

            self.mic_explanation_positions.clear()
            self.mic_adjacency.clear()
            self.mic_adjacency_events.clear()

            self._build_pages()
            self.sidebar.select("show")
            self.update_controls()

            # Render an existing mic plan using the SAME path Auto-Assign uses
            if self.assignments:
                self._render_existing_assignments()
        finally:
            self._suppress_manual_groups_callback = False

        if not keep_history:
            self._history_reset()

    # =============================
    # Page construction + navigation
    # =============================
    def _build_pages(self):
        """
        Create all pages for self.project and put them in the stack.
        Used at startup and whenever a project is opened / created / recovered.
        """
        # The spin boxes and Auto-Assign button persist across projects, so detach
        # them before the old pages are deleted (deleting a parent deletes children).
        for w in (self.max_sharers, self.available_mics, self.btn_generate):
            w.setParent(None)

        while self.stack.count():
            old = self.stack.widget(0)
            self.stack.removeWidget(old)
            old.deleteLater()

        # Step 1 + 2
        self.show_page = ShowPage(self.project, on_change=self.update_controls)
        self.cast_page = CastPage(
            self.project,
            on_change=self.update_controls,
            on_grouping_change=self.on_grouping_changed,
        )

        # Step 3: results widgets (rendered by generate() and friends)
        self.tbl_assignments = ResultsTable()
        self.tbl_assignments.itemSelectionChanged.connect(self.on_mic_assignment_selected)

        self.txt_explanation = QTextEdit()
        self.txt_explanation.setReadOnly(True)

        # "Plan is out of date" banners (Microphones + Review steps)
        self.mics_banner = StaleBanner()
        self.review_banner = StaleBanner()
        self.mics_banner.keep_clicked.connect(self._keep_plan)
        self.review_banner.keep_clicked.connect(self._keep_plan)

        self.demand_panel = DemandPanel()
        self.demand_panel.scene_clicked.connect(self._on_demand_scene_clicked)

        # Step 4
        self.timeline_view = TimelineView(
            self.project,
            self.assignments,
            on_resolution_changed=self.on_manual_resolution_changed,
        )
        self.timeline_highlighter = TimelineHighlighter(self.timeline_view)
        self.final_output_preview = FinalOutputPreview(self.project, self.assignments)
        self.review_page = ReviewPage(
            self.timeline_view, self.final_output_preview, banner=self.review_banner
        )

        # Step 3: manual workspace + the page that hosts everything mic-related
        self.manual_tab = ManualMicWorkspace(
            project=self.project,
            max_sharers_spinbox=self.max_sharers,
            available_mics_spinbox=self.available_mics,
            on_groups_changed=self.on_manual_groups_changed,
        )
        self.mics_page = MicsPage(
            self.max_sharers,
            self.available_mics,
            self.btn_generate,
            self.tbl_assignments,
            self.txt_explanation,
            self.manual_tab,
            banner=self.mics_banner,
            demand_panel=self.demand_panel,
        )

        self._pages = {
            "show": self.show_page,
            "cast": self.cast_page,
            "mics": self.mics_page,
            "review": self.review_page,
        }
        for key, _label in STEPS:
            self.stack.addWidget(self._pages[key])

        self.stack.setCurrentIndex(self.sidebar.index_of(self.sidebar.current_key()))

    def _on_step_changed(self, key: str):
        page = getattr(self, "_pages", {}).get(key)
        if page is not None:
            self.stack.setCurrentWidget(page)
        if key == "review" and hasattr(self, "timeline_view"):
            self.timeline_view.refresh()
            self.final_output_preview.refresh()

    def goto_step(self, key: str):
        """Switch to a workflow step: 'show', 'cast', 'mics' or 'review'."""
        self.sidebar.select(key)

    def _add_navigation_shortcuts(self):
        for n, (key, _label) in enumerate(STEPS, start=1):
            act = QAction(self)
            act.setShortcut(f"Ctrl+{n}")
            act.triggered.connect(lambda _checked=False, k=key: self.goto_step(k))
            self.addAction(act)

    # =============================
    # Is the mic plan still valid for the current show?
    # =============================
    def _mark_plan_current(self):
        """Remember the show as it is right now as the show this plan was made for."""
        p = self.project
        p.plan_snapshot = ops.mic_demand_snapshot(p) if p.assignments else {}
        p.plan_scene_order = [s.id for s in p.scenes] if p.assignments else []
        self._refresh_sidebar()

    def _plan_changes(self) -> list[str]:
        """What changed in the show since the plan was built (empty list = still valid)."""
        p = self.project
        if not p.assignments:
            return []
        now = ops.mic_demand_snapshot(p)
        old = p.plan_snapshot
        if not old:
            # File saved before change tracking: if the plan still covers exactly the
            # people who need mics, trust it and start tracking from here.
            plan_actors = {a for m in p.assignments for a in (m.actors or [])}
            if plan_actors == set(now):
                p.plan_snapshot = now
                p.plan_scene_order = [s.id for s in p.scenes]
                return []
            old = {a: None for a in plan_actors}
        if not p.plan_scene_order and p.plan_snapshot:
            # Saved before scene order was tracked: start tracking from the current order.
            p.plan_scene_order = [s.id for s in p.scenes]
        return (
            ops.describe_plan_changes(old, now)
            + ops.describe_order_changes(p.plan_scene_order, p.scenes)
        )

    # =============================
    # Mic demand chart
    # =============================
    def _refresh_demand_chart(self, *_):
        if not hasattr(self, "demand_panel"):
            return
        labels = []
        for n, sc in enumerate(self.project.scenes, start=1):
            pages = ops.scene_pages(sc)
            labels.append(f"{n}. {sc.name}" + (f" ({pages})" if pages else ""))
        self.demand_panel.set_data(
            ops.scene_demand(self.project),
            labels,
            self.available_mics.value(),
            self.max_sharers.value(),
        )

    def _on_demand_scene_clicked(self, scene_index: int):
        self.goto_step("show")
        self.show_page.select_scene_by_index(scene_index)

    # =============================
    # Undo / redo
    # =============================
    # Every change leaves the whole project as JSON in self._history. Undo rebuilds the
    # project from the previous snapshot. Changes are noticed by _refresh_sidebar() (which
    # runs after nearly every edit); a short timer groups a burst of notifications - such
    # as Auto-Assign - into ONE undo step.
    HISTORY_LIMIT = 100

    # (what changed in the project file) -> (plain-English name)
    _CHANGE_NAMES = [
        (("scenes",), "scene edit"),
        (("characters",), "character edit"),
        (("character_to_actor", "actors"), "casting change"),
        (("dca_names", "dca_assignments"), "DCA change"),
        (("actor_groups", "character_groups", "group_names", "grouping_mode"), "grouping change"),
        (("assignments", "mic_scene_overrides", "plan_snapshot", "plan_scene_order"), "mic plan change"),
        (("character_sort_mode", "actor_sort_mode", "all_character_custom_order"), "sort order change"),
    ]

    def _state_text(self) -> str:
        data = self.project.to_dict()
        data.pop("last_modified", None)        # changes on every save, not an edit
        return json.dumps(data, sort_keys=True)

    def _describe_change(self, old_text: str, new_text: str) -> str:
        old, new = json.loads(old_text), json.loads(new_text)
        names = [
            label for keys, label in self._CHANGE_NAMES
            if any(old.get(k) != new.get(k) for k in keys)
        ]
        return " + ".join(names[:2]) if names else "edit"

    def _history_reset(self):
        """Start a fresh history from the project as it is now (new / open / recover)."""
        if not hasattr(self, "_record_timer"):
            return
        self._record_timer.stop()
        self._history = [self._state_text()]
        self._history_labels = [""]
        self._hpos = 0
        self._saved_text = self._history[0]
        self._recovered = False
        self._update_undo_actions()

    def _schedule_record(self):
        if getattr(self, "_history_busy", False) or not getattr(self, "_history", None):
            return
        self._record_timer.start()

    def _record_change(self, label: str | None = None):
        if self._history_busy or not self._history:
            return
        text = self._state_text()
        if text == self._history[self._hpos]:
            return
        label = label or self._describe_change(self._history[self._hpos], text)

        del self._history[self._hpos + 1:]            # a new edit ends the redo chain
        del self._history_labels[self._hpos + 1:]
        self._history.append(text)
        self._history_labels.append(label)
        self._hpos += 1

        if len(self._history) > self.HISTORY_LIMIT:
            del self._history[0]
            del self._history_labels[0]
            self._hpos -= 1
        self._update_undo_actions()

    def _update_undo_actions(self):
        if not hasattr(self, "act_undo"):
            return
        can_undo = self._hpos > 0
        can_redo = 0 <= self._hpos < len(self._history) - 1
        undo_label = self._history_labels[self._hpos] if can_undo else ""
        redo_label = self._history_labels[self._hpos + 1] if can_redo else ""

        self.act_undo.setEnabled(can_undo)
        self.act_redo.setEnabled(can_redo)
        self.act_undo.setText(f"Undo {undo_label}" if can_undo else "Undo")
        self.act_redo.setText(f"Redo {redo_label}" if can_redo else "Redo")
        self.btn_undo.setEnabled(can_undo)
        self.btn_redo.setEnabled(can_redo)
        self.btn_undo.setToolTip(f"Undo {undo_label} (Ctrl+Z)" if can_undo else "Nothing to undo")
        self.btn_redo.setToolTip(f"Redo {redo_label} (Ctrl+Shift+Z)" if can_redo else "Nothing to redo")
        self._update_title()

    def undo(self):
        self._step_history(-1)

    def redo(self):
        self._step_history(+1)

    def _step_history(self, delta: int):
        # A change made a split second ago may still be waiting to be recorded.
        if self._record_timer.isActive():
            self._record_timer.stop()
            self._record_change()

        target = self._hpos + delta
        if not (0 <= target < len(self._history)):
            return
        label = self._history_labels[self._hpos if delta < 0 else target]

        self._restore_state(self._history[target])
        self._hpos = target
        self._history[target] = self._state_text()    # the rebuild may normalise details
        self._update_undo_actions()
        self.status.setText(("Undid: " if delta < 0 else "Redid: ") + label)

    def _restore_state(self, text: str):
        """Replace the project with a snapshot, staying on the same step and scene."""
        step = self.sidebar.current_key()
        scene = self.show_page.current_scene
        scene_id = scene.id if scene else None

        self._history_busy = True
        try:
            self.project = ProjectData.from_dict(json.loads(text))
            self.assignments = self.project.assignments
            self.rebind_project(keep_history=True)
            self.sidebar.select(step)
            if scene_id is not None:
                for i, sc in enumerate(self.project.scenes):
                    if sc.id == scene_id:
                        self.show_page.select_scene_by_index(i)
                        break
        finally:
            self._history_busy = False
            self._record_timer.stop()

    def _keep_plan(self):
        self._mark_plan_current()

    def _refresh_sidebar(self):
        """Per-step status badges + the summary on the right of the status bar."""
        if not hasattr(self, "sidebar"):
            return
        self._schedule_record()

        p = self.project
        uncast = uncast_characters_used(p)
        self._refresh_demand_chart()
        changes = self._plan_changes()
        if hasattr(self, "mics_banner"):
            self.mics_banner.set_changes(
                changes, "Click Auto-Assign to rebuild it, or adjust it in Manual mode."
            )
            self.review_banner.set_changes(
                changes, "Rebuild it on the Microphones step before you export."
            )
        has_scene_chars = any(s.characters for s in p.scenes)

        badges = {
            "show": ("\u2713" if has_scene_chars else "", "Scenes, characters and DCAs"),
            "cast": (
                (f"\u26a0 {len(uncast)}" if uncast else ("\u2713" if p.characters else "")),
                (f"{len(uncast)} character(s) in scenes are not cast yet"
                 if uncast else "Casting and grouping"),
            ),
            "mics": (
                "\u26a0" if changes else ("\u2713" if p.assignments else ""),
                "The mic plan is out of date - see the banner" if changes
                else "Auto or manual mic assignment",
            ),
            "review": ("", "Timeline and final output"),
        }
        for n, (key, _label) in enumerate(STEPS, start=1):
            badge, tip = badges[key]
            self.sidebar.set_badge(key, badge, f"{tip}  (Ctrl+{n})")

        self.summary_label.setText(
            f"{len(p.scenes)} scenes  |  {len(p.characters)} characters  |  "
            f"{len(p.actors)} actors  |  {len(p.assignments)} mics   "
        )
        
    def autosave_recovery(self):
        if not self._is_dirty():
            self._delete_recovery_file()      # everything is saved: nothing to recover
            return
        if not self.project.scenes and not self.project.characters:
            return

        try:
            RECOVERY_DIR.mkdir(
                parents=True,
                exist_ok=True
            )

            self.project.save(
                str(RECOVERY_FILE)
            )

        except Exception:
            pass


    def check_recovery_file(self):
        if not RECOVERY_FILE.exists():
            return

        reply = QMessageBox.question(
            self,
            "Recover Previous Session",
            (
                "Mic Plot Master found unsaved work from a "
                "previous session.\n\n"
                "Would you like to recover it?"
            ),
            QMessageBox.StandardButton.Yes
            | QMessageBox.StandardButton.No,
        )

        if reply == QMessageBox.StandardButton.Yes:
            try:
                self.project = ProjectData.load(
                    str(RECOVERY_FILE)
                )

                self.project_path = None          # Save will ask where to save it
                self.assignments = self.project.assignments

                self.rebind_project()
                self._recovered = True
                self._saved_text = None           # recovered work is, by definition, unsaved
                self._update_title()

                self.status.setText(
                    "Recovered previous session."
                )

            except Exception as e:
                QMessageBox.warning(
                    self,
                    "Recovery Failed",
                    str(e)
                )

        if not self._recovered:               # keep it until the recovered work is saved
            self._delete_recovery_file()


            
        
# =============================   ============
    def _csv_error_text(self, error: Exception) -> str:
        """The importer names its files 'Character_Scene_List.csv' etc.; show our wording instead."""
        return (
            str(error)
            .replace("Character_Scene_List.csv", L.ERROR_NAME_SCENES)
            .replace("Character_Actor_List.csv", L.ERROR_NAME_CAST)
        )

    def _ask_replace(self, title: str, text: str) -> bool:
        return QMessageBox.question(
            self, title, text,
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        ) == QMessageBox.StandardButton.Yes

    def _clear_mic_plan_after_import(self):
        self.project.mic_scene_overrides.clear()
        self.project.plan_snapshot.clear()
        self.project.plan_scene_order.clear()
        self.project.assignments.clear()
        self.assignments = self.project.assignments
        self.mic_explanation_positions.clear()
        self.mic_adjacency.clear()
        self.mic_adjacency_events.clear()

    def import_scene_list_csv(self):
        path, _ = QFileDialog.getOpenFileName(
            self, L.DIALOG_IMPORT_SCENES, filter=L.CSV_FILTER,
        )
        if not path:
            return
        if self.project.scenes and not self._ask_replace(
            L.DIALOG_IMPORT_SCENES, L.CONFIRM_IMPORT_SCENES
        ):
            return

        # The import numbers the scenes afresh, and DCAs are stored by scene number, so
        # remember each scene's DCAs by NAME and put them back on the matching new scene.
        old_dcas = {}
        for sc in self.project.scenes:
            names = self.project.dca_names.get(sc.id)
            if names:
                old_dcas.setdefault(
                    sc.name.strip().casefold(),
                    (sc.name, list(names), dict(self.project.dca_assignments.get(sc.id, {}))),
                )

        try:
            import_character_scene_list_csv(path, self.project)
        except CSVImportError as e:
            QMessageBox.critical(self, L.DIALOG_IMPORT_ERROR, self._csv_error_text(e))
            return

        self.project.dca_names.clear()
        self.project.dca_assignments.clear()
        for sc in self.project.scenes:
            hit = old_dcas.pop(sc.name.strip().casefold(), None)
            if hit:
                _name, names, assign = hit
                in_scene = set(ops.actors_in_scene(self.project, sc))
                self.project.dca_names[sc.id] = names
                self.project.dca_assignments[sc.id] = {
                    a: d for a, d in assign.items() if a in in_scene and d in names
                }

        self._clear_mic_plan_after_import()
        self.rebind_project(keep_history=True)
        self.status.setText(
            f"Imported {len(self.project.scenes)} scenes and "
            f"{len(self.project.characters)} characters from {path}"
        )
        self._record_change("scene import")        # one undo step: "Undo scene import"

        if old_dcas:
            lost = [name for name, _n, _a in old_dcas.values()]
            QMessageBox.information(
                self,
                L.DIALOG_IMPORT_SCENES,
                "These scenes had DCAs, but no scene in the file has the same name, so "
                "their DCAs were removed:\n\n"
                + "\n".join(f"  - {n}" for n in lost[:10])
                + (f"\n  ...and {len(lost) - 10} more" if len(lost) > 10 else "")
                + "\n\nYou can undo the import with Ctrl+Z.",
            )

    def import_cast_list_csv(self):
        path, _ = QFileDialog.getOpenFileName(
            self, L.DIALOG_IMPORT_CAST, filter=L.CSV_FILTER,
        )
        if not path:
            return
        if any(self.project.character_to_actor.values()) and not self._ask_replace(
            L.DIALOG_IMPORT_CAST, L.CONFIRM_IMPORT_CAST
        ):
            return

        try:
            import_character_actor_list_csv(path, self.project)
        except CSVImportError as e:
            QMessageBox.critical(self, L.DIALOG_IMPORT_ERROR, self._csv_error_text(e))
            return

        # Actors that are no longer in the show shouldn't leave groups / DCAs behind.
        current = set(self.project.actors)
        self.project.actor_groups = {
            a: g for a, g in self.project.actor_groups.items() if a in current
        }
        for assign in self.project.dca_assignments.values():
            for a in [a for a in assign if a not in current]:
                del assign[a]

        self._clear_mic_plan_after_import()
        self.rebind_project(keep_history=True)
        self.status.setText(f"Imported cast list from {path}")
        self._record_change("cast list import")

    # CSV Imports


    # =============================
    # Helpers: scene labels and act inference
    # =============================
    def _format_scene_label(self, idx: int) -> str:
        """
        Returns: "#<N> <SceneName> (pX)" or "#<N> <SceneName> (pX-Y)" if pages are present.
        If pages are missing/0, returns "#<N> <SceneName>".
        """
        number_prefix = f"#{idx + 1} "

        if idx < 0 or idx >= len(self.project.scenes):
            return f"{number_prefix}Scene {idx + 1}"

        s = self.project.scenes[idx]
        name = s.name.strip() if getattr(s, "name", "") else f"Scene {idx + 1}"
        base = f"{number_prefix}{name}"

        start = getattr(s, "start_page", 0) or 0
        end = getattr(s, "end_page", 0) or 0

        if start and end:
            if start == end:
                return f"{base} (p{start})"
            return f"{base} (p{start}-{end})"
        if start and not end:
            return f"{base} (p{start})"
        if end and not start:
            return f"{base} (p{end})"
        return base

    def _compute_mic_users_by_scene(self) -> dict[int, int]:
        """
        Returns scene_index -> count of mic users active in that scene.
        Mic users = cast actors + UNCAST placeholders (based on derive_actor_timelines(include_uncast=True)).
        """
        timelines = derive_actor_timelines(self.project, include_uncast=True)
        counts: dict[int, int] = {i: 0 for i in range(len(self.project.scenes))}
        for t in timelines.values():
            for idx in t.indices:
                counts[idx] = counts.get(idx, 0) + 1
        return counts
        
    def _find_scene_capacity_violations(self) -> list[dict]:
        """
        Returns scenes requiring more mics than are available.

        Each entry:
        {
            "scene_index": int,
            "scene_name": str,
            "required": int,
            "over_by": int,
        }
        """
        available = self.available_mics.value()

        mic_users_by_scene = self._compute_mic_users_by_scene()

        violations = []

        for scene_idx, count in mic_users_by_scene.items():

            if count > available:

                scene = self.project.scenes[scene_idx]

                violations.append({
                    "scene_index": scene_idx,
                    "scene_name": scene.name,
                    "required": count,
                    "over_by": count - available,
                })

        return violations

    def _infer_act_by_scene(self) -> dict[int, int]:
        """
        Heuristic act inference:
          - Start with Act 1
          - Treat a scene as an act boundary if:
              a) "intermission" in scene name (case-insensitive), OR
              b) mic users active in that scene == 0
          - Increment act number AFTER such a boundary scene.
        Returns: scene_index -> act_number
        """
        mic_users_by_scene = self._compute_mic_users_by_scene()
        act_by_scene: dict[int, int] = {}
        act = 1

        for idx, scene in enumerate(self.project.scenes):
            act_by_scene[idx] = act

            name = (scene.name or "").lower()
            boundary = ("intermission" in name) or (mic_users_by_scene.get(idx, 0) == 0)

            if boundary:
                act += 1

        return act_by_scene
        
    def _replace_mic_assignments(self, new_assignments: list[MicAssignment]) -> None:
            """
            Replace the current mic plan without breaking references held by
            TimelineView, FinalOutputPreview, Manual Assignment, or ProjectData.

            IMPORTANT:
            Do not simply do:
                self.assignments = new_assignments

            Several tabs are constructed with a reference to the assignments list.
            Rebinding self.assignments leaves those tabs pointing at the old list.
            """

            # Normalize None to an empty list
            new_assignments = list(new_assignments or [])

            # Make sure self.assignments points at the canonical project list.
            # If it does not, re-point it before mutating.
            if self.assignments is not self.project.assignments:
                self.assignments = self.project.assignments

            # Mutate the existing shared list in-place.
            self.assignments.clear()
            self.assignments.extend(new_assignments)

            # Keep project assignments explicitly canonical.
            self.project.assignments = self.assignments

            # Rebind dependent views defensively in case any were constructed
            # before the list was normalized.
            if hasattr(self, "timeline_view"):
                self.timeline_view.assignments = self.assignments

            if hasattr(self, "final_output_preview"):
                self.final_output_preview.assignments = self.assignments

            # Manual tab should mirror the canonical plan, but do not let that
            # trigger on_manual_groups_changed while we are syncing programmatically.
            if hasattr(self, "manual_tab"):
                old_suppress = self._suppress_manual_groups_callback
                self._suppress_manual_groups_callback = True
                try:
                    self.manual_tab.load_from_assignments(self.assignments)
                finally:
                    self._suppress_manual_groups_callback = old_suppress

            self._mark_plan_current()

    # =============================
    # Helpers: adjacency extraction (structured)
    # =============================
    def _adjacency_events_for_mic(self, actors: list[str], mic_number: int) -> list[dict]:
        """
        Override-aware adjacency detection.
        Only considers actors actually using THIS mic in each scene.
        """
        overrides = getattr(self.project, "mic_scene_overrides", {}) or {}
        timelines = derive_actor_timelines(self.project, include_uncast=True)

        # scene_index -> actor using THIS mic
        scene_usage: list[tuple[int, str]] = []

        for actor in actors:
            t = timelines.get(actor)
            if not t:
                continue

            for scene_idx in t.indices:
                # ✅ determine effective mic for THIS actor in THIS scene
                effective_mic = overrides.get((actor, scene_idx), mic_number)

                if effective_mic == mic_number:
                    scene_usage.append((scene_idx, actor))

        # sort chronologically
        scene_usage.sort(key=lambda x: x[0])

        raw: list[dict] = []
        for i in range(1, len(scene_usage)):
            prev_idx, prev_actor = scene_usage[i - 1]
            next_idx, next_actor = scene_usage[i]

            if prev_actor != next_actor and (next_idx - prev_idx) == 1:
                s1 = self._format_scene_label(prev_idx)
                s2 = self._format_scene_label(next_idx)

                pair_key = f"{prev_actor} → {next_actor}"
                detail_short = f"{s1} → {s2}"
                detail = f"{detail_short}: {pair_key}"

                raw.append({
                    "pair_key": pair_key,
                    "prev_idx": prev_idx,
                    "next_idx": next_idx,
                    "detail": detail,
                    "detail_short": detail_short,
                })

        # group by actor→actor pair
        grouped: dict[str, list[dict]] = {}
        for r in raw:
            grouped.setdefault(r["pair_key"], []).append(r)

        events: list[dict] = []
        for pair_key, items in grouped.items():
            count = len(items)
            summary = f"⚠ {pair_key} appear in adjacent scenes ({count} time{'s' if count != 1 else ''})"
            for it in items:
                it["summary"] = summary
            events.extend(items)

        events.sort(key=lambda x: (x["prev_idx"], x["next_idx"], x["pair_key"]))
        return events
        
    def _render_existing_assignments(self):
        """
        Render mic plan that already exists on project (load / rebind).
        This is what Auto-Assign normally does at the UI layer.
        """
        if not self.assignments:
            return

        self._refresh_sidebar()

        # ---- Adjacency + explanation need the same setup as generate() ----
        self.mic_explanation_positions.clear()
        self.mic_adjacency.clear()
        self.mic_adjacency_events.clear()

        # ---- Render Mic Assignments table ----
        self.tbl_assignments.setRowCount(len(self.assignments))
        self.tbl_assignments.setColumnCount(2)
        self.tbl_assignments.setHorizontalHeaderLabels(["Mic", "Actors"])

        for row, a in enumerate(self.assignments):
            mic_item = QTableWidgetItem(str(a.mic_number))
            mic_item.setFlags(mic_item.flags() & ~Qt.ItemFlag.ItemIsEditable)

            actors_item = QTableWidgetItem(", ".join(a.actors))
            actors_item.setFlags(actors_item.flags() & ~Qt.ItemFlag.ItemIsEditable)

            self.tbl_assignments.setItem(row, 0, mic_item)
            self.tbl_assignments.setItem(row, 1, actors_item)

        self.tbl_assignments.resizeColumnsToContents()

        # ---- Build Mic Explanation ----
        self._build_explanation_with_risk_summary()

        # ---- Refresh dependent views ----
        if hasattr(self, "timeline_view"):
            self.timeline_view.build_timeline()

        if hasattr(self, "final_output_preview"):
            self.final_output_preview.refresh()


        
        # ---- Refresh dependent views ----
        if hasattr(self, "timeline_view"):
            self.timeline_view.build_timeline()
        if hasattr(self, "final_output_preview"):
            self.final_output_preview.refresh()

        # ✅ NEW: restore Manual Assignment grid
        if hasattr(self, "manual_tab"):
            self.manual_tab.load_from_assignments(self.assignments)

    def _load_partial_mic_plan(
        self,
        partial_assignments,
        unassigned_actors,
    ):
        """
        Load the optimizer's usable partial plan and display unresolved actors
        in the Timeline's UNASSIGNED row.
        """

        new_plan = [
            MicAssignment(
                mic_number=int(a.mic_number),
                actors=list(a.actors or []),
            )
            for a in partial_assignments
        ]

        self._replace_mic_assignments(new_plan)

        # Clear old routing overrides before starting a new resolution session.
        self.project.mic_scene_overrides.clear()

        self.timeline_view.set_unassigned_actors(
            list(unassigned_actors)
        )

        self.timeline_view.refresh()
        self.final_output_preview.refresh()

        self.goto_step("review")
        self.review_page.show_timeline()

        names = "\n".join(
            f"• {name}" for name in unassigned_actors
        )

        QMessageBox.warning(
            self,
            "Manual timeline resolution required",
            (
                "Mic Plot Master assigned as much of the show as possible, "
                "but could not place the following actor(s) on one microphone:\n\n"
                f"{names}\n\n"
                "The Timeline now includes an UNASSIGNED row.\n\n"
                "Right-click an actor's scene in that row to assign that scene "
                "or block to an available microphone.\n\n"
                "Final output and Excel export will remain unavailable until "
                "the UNASSIGNED row is empty."
            ),
        )
    # =============================
    # Generate plan + adjacency risk handling (Option A)
    # =============================
    def generate(self):
        timelines = derive_actor_timelines(self.project, include_uncast=True)
        if not timelines:
            QMessageBox.information(
                self, "No mic demand", "Add characters to at least one scene first."
            )
            return

        uncast = uncast_characters_used(self.project)
        
        # ----------------------------------
        # Scene-capacity feasibility check
        # ----------------------------------

        violations = self._find_scene_capacity_violations()

        if violations:
            self.show_scene_capacity_dialog(violations)
            return

        # Run optimizer with guard + suggestions (+ one-click set max sharers + auto re-run)
        try:
            new_assignments = auto_assign_mics_scored(
                self.project,
                max_sharers=self.max_sharers.value(),
                available_mics=self.available_mics.value(),
                prefer_min_shares=True,
                include_uncast=True,
            )
            # Build serializable assignment objects
            new_plan = [
                MicAssignment(
                    mic_number=int(a.mic_number),
                    actors=list(a.actors or [])
                )
                for a in new_assignments
            ]

            # Replace the shared assignment list in-place
            self._replace_mic_assignments(new_plan)

            
            if hasattr(self, "timeline_view"):
                self.timeline_view.refresh()

            if hasattr(self, "final_output_preview"):
                self.final_output_preview.refresh()
        
        except PartialMicAssignmentError as e:
            self._load_partial_mic_plan(
                e.partial_assignments,
                e.unassigned_actors,
            )
            return        
        except ValueError as e:
            timelines = derive_actor_timelines(self.project, include_uncast=True)
            mic_users = len(timelines)

            m = self.available_mics.value()
            s = self.max_sharers.value()
            capacity = m * s
            shortfall = max(0, mic_users - capacity)

            min_mics_needed = (mic_users + s - 1) // s      # ceil(mic_users / s)
            min_sharers_needed = (mic_users + m - 1) // m   # ceil(mic_users / m)

            msg = QMessageBox(self)
            msg.setIcon(QMessageBox.Icon.Critical)
            msg.setWindowTitle("No feasible mic plan")
            msg.setText(str(e))
            msg.setInformativeText(
                f"Mic users (including UNCAST placeholders): {mic_users}\n"
                f"Current capacity: {m} microphones × {s} sharers = {capacity}\n"
                f"Shortfall: {shortfall}\n\n"
                "To make this work:\n"
                f"• You would need at least {min_mics_needed} microphones (info only)\n"
                f"• OR increase max sharers per mic to at least {min_sharers_needed}\n"
                "• OR reduce mic demand (remove characters from scenes / reduce mic-required roles)\n\n"
                "Tip: Available microphones is treated as a real-world constraint and will not be auto-changed."
            )

            btn_set_sharers = msg.addButton(
                f"Set max sharers to {min_sharers_needed}",
                QMessageBox.ButtonRole.AcceptRole
            )
            msg.addButton(QMessageBox.StandardButton.Cancel)
            msg.exec()

            if msg.clickedButton() == btn_set_sharers:
                self.max_sharers.setValue(min_sharers_needed)
                self.status.setText(
                    f"Updated max sharers to {min_sharers_needed}. Re-running auto-assign…"
                )
                self.generate()

            return

        # ---- Compute adjacency risk per mic + structured boundary details ----
        self.mic_adjacency.clear()
        self.mic_adjacency_events.clear()

        total_adj = 0
        shared_packs = 0
        mic_users_set = set()

        for a in self.assignments:
            mic_users_set.update(a.actors)
            if len(a.actors) > 1:
                shared_packs += 1

            # ✅ override-aware adjacency events
            events = self._adjacency_events_for_mic(a.actors, a.mic_number)

            # numeric risk = number of adjacent scene boundaries
            adj = len(events)

            self.mic_adjacency[a.mic_number] = adj
            self.mic_adjacency_events[a.mic_number] = events
            total_adj += adj
            
        # ---- Status summary line ----
        used_mics = len(self.assignments)
        available = self.available_mics.value()
        mic_users = len(mic_users_set)

        summary = (
            f"Mic users: {mic_users} | Available: {available} | Used: {used_mics} | "
            f"Shared packs: {shared_packs} | Adjacent-swap risk events: {total_adj}"
        )
        if uncast:
            summary += " | UNCAST: " + ", ".join(uncast)
        self.status.setText(summary)

        # ---- Option A warning: allow plan but flag adjacency strongly ----
        if total_adj > 0:
            risky_mics = [str(mn) for mn, v in sorted(self.mic_adjacency.items()) if v > 0]
            QMessageBox.warning(
                self,
                "Adjacent-scene swap risk detected",
                "A mic plan was generated, but it contains adjacent-scene swaps (last resort).\n\n"
                f"Risky mic(s): {', '.join(risky_mics)}\n\n"
                "See the explanation panel on the Microphones step for exact scene boundaries and a risk summary.\n"
                "Tips to eliminate adjacent swaps:\n"
                "• Increase available microphones\n"
                "• Reduce mic-demand overlap by scenes\n"
                "• Ensure casting is complete (remove UNCAST placeholders)",
            )

        # ---- Render Mic Assignments table (UNCAST styling + adjacency highlighting + tooltip mirroring) ----
        self.tbl_assignments.setRowCount(len(self.assignments))
        self.tbl_assignments.setColumnCount(2)
        self.tbl_assignments.setHorizontalHeaderLabels(["Mic", "Actors"])

        red_text = QBrush(QColor("red"))
        warning_bg = QBrush(QColor("#F8D7DA"))

        for row, a in enumerate(self.assignments):
            mic_num = a.mic_number
            adj = self.mic_adjacency.get(mic_num, 0)
            events = self.mic_adjacency_events.get(mic_num, [])

            mic_item = QTableWidgetItem(str(mic_num))
            mic_item.setFlags(mic_item.flags() & ~Qt.ItemFlag.ItemIsEditable)

            actors_item = QTableWidgetItem(", ".join(a.actors))
            actors_item.setFlags(actors_item.flags() & ~Qt.ItemFlag.ItemIsEditable)

            if any(x.startswith("UNCAST: ") for x in a.actors):
                f = actors_item.font()
                f.setBold(True)
                actors_item.setFont(f)
                actors_item.setForeground(red_text)

            if adj > 0:
                mic_item.setBackground(warning_bg)
                actors_item.setBackground(warning_bg)

                # Mirror the explanation hierarchy in tooltip:
                # one summary line per pair, then indented boundary lines
                tooltip_lines: list[str] = []
                seen_summaries: set[str] = set()
                for ev in events:
                    summary_line = ev["summary"]
                    if summary_line not in seen_summaries:
                        tooltip_lines.append(summary_line)
                        seen_summaries.add(summary_line)
                    tooltip_lines.append(f"    ⚠ {ev['detail_short']}")
                actors_item.setToolTip("\n".join(tooltip_lines))

            self.tbl_assignments.setItem(row, 0, mic_item)
            self.tbl_assignments.setItem(row, 1, actors_item)

        self.tbl_assignments.resizeColumnsToContents()

        # ---- Build Mic Explanation panel with:
        #   - Risk Summary (with inferred acts)
        #   - Mic-by-mic details
        self._build_explanation_with_risk_summary()

        self.goto_step("mics")
        self.mics_page.show_auto()

    def _build_explanation_with_risk_summary(self):
        # Build act inference
        act_by_scene = self._infer_act_by_scene()

        # Collect all adjacency events across plan
        all_events: list[tuple[int, dict]] = []
        for mic_num, events in self.mic_adjacency_events.items():
            for ev in events:
                all_events.append((mic_num, ev))

        total_adj_events = len(all_events)
        risky_mics = sorted([mn for mn, v in self.mic_adjacency.items() if v > 0])

        acts_involved: set[int] = set()
        for _, ev in all_events:
            acts_involved.add(act_by_scene.get(ev["prev_idx"], 1))
            acts_involved.add(act_by_scene.get(ev["next_idx"], 1))

        lines: list[str] = []
        self.mic_explanation_positions.clear()

        # -----------------------------
        # Risk Summary (top)
        # -----------------------------
        lines.append("⚠ Risk Summary")
        lines.append("-" * 40)
        lines.append(f"• Adjacent-swap risk events: {total_adj_events}")
        lines.append(f"• Risky microphones: {len(risky_mics)}" + (f" ({', '.join(str(x) for x in risky_mics)})" if risky_mics else ""))

        if total_adj_events == 0:
            lines.append("• No adjacency risks detected.")
        else:
            if len(acts_involved) == 1:
                only_act = sorted(acts_involved)[0]
                lines.append(f"• All adjacency risks occur in Act {only_act}.")
            else:
                span = f"{min(acts_involved)}–{max(acts_involved)}"
                lines.append(f"• Adjacency risks span Acts {span}.")

            lines.append("")
            # List risks grouped by mic, then by pair summary with indented boundaries
            for mic_num in risky_mics:
                lines.append(f"⚠ Mic {mic_num}")
                # group events by summary line
                events = self.mic_adjacency_events.get(mic_num, [])
                seen: set[str] = set()
                for ev in events:
                    if ev["summary"] not in seen:
                        lines.append(f"  {ev['summary']}")
                        seen.add(ev["summary"])
                    lines.append(f"      ⚠ {ev['detail_short']}")
                lines.append("")

        lines.append("")  # spacer before full details

        # -----------------------------
        # Full Mic-by-mic Explanation
        # -----------------------------
        # We'll build the same mic sections you already like, but without extra clutter.
        pos = 0
        for line in lines:
            pos += len(line) + 1

        # Now append mic-by-mic blocks and set anchors
        for a in self.assignments:
            self.mic_explanation_positions[a.mic_number] = pos

            header = f"Mic {a.mic_number}"
            sep = "-" * 40
            lines.append(header); pos += len(header) + 1
            lines.append(sep);    pos += len(sep) + 1

            adj = self.mic_adjacency.get(a.mic_number, 0)
            if adj > 0:
                lines.append(f"⚠ Adjacent-swap risk events: {adj} (last resort)")
            else:
                lines.append("✅ No adjacent-swap risk detected")
            pos += len(lines[-1]) + 1

            # Render adjacency hierarchy (once per pair summary, then indented boundaries)
            events = self.mic_adjacency_events.get(a.mic_number, [])
            if events:
                seen_summaries: set[str] = set()
                for ev in events:
                    if ev["summary"] not in seen_summaries:
                        lines.append(ev["summary"])
                        pos += len(lines[-1]) + 1
                        seen_summaries.add(ev["summary"])
                    lines.append(f"    ⚠ {ev['detail_short']}")
                    pos += len(lines[-1]) + 1

            # Now include safe swap window lines, but skip adjacency lines (we already handled)
            for line in explain_mic_group(self.project, a.actors):
                if "appear in adjacent scenes" in line:
                    continue
                lines.append(line)
                pos += len(line) + 1

            lines.append(""); pos += 1

        self.txt_explanation.setPlainText("\n".join(lines))

    # =============================
    # Click mic -> jump to explanation
    # =============================
    def on_mic_assignment_selected(self):
        items = self.tbl_assignments.selectedItems()
        if not items:
            return
        try:
            mic_num = int(items[0].text())
        except ValueError:
            return

        pos = self.mic_explanation_positions.get(mic_num)
        if pos is None:
            return

        # Jump so the selected mic's section is at the TOP of the explanation pane:
        # go to the end first, then back to the target (ensureCursorVisible scrolls minimally).
        cur = self.txt_explanation.textCursor()
        cur.movePosition(cur.MoveOperation.End)
        self.txt_explanation.setTextCursor(cur)
        self.txt_explanation.ensureCursorVisible()

        cur.setPosition(pos)
        self.txt_explanation.setTextCursor(cur)
        self.txt_explanation.ensureCursorVisible()

    # =============================
    # Exports
    # =============================

    def update_controls(self):
        """
        Enable Auto-Assign when there is actual mic demand.

        In this codebase, mic demand is derived from:
          - scene.characters (who appears in each scene)
          - project.character_to_actor (casting)
        The optimizer/timeline engine already computes this via derive_actor_timelines(),
        so we use that as the single source of truth.
        """
        timelines = derive_actor_timelines(self.project, include_uncast=True)
        has_demand = bool(timelines)  # any mic users, including UNCAST placeholders

        self.btn_generate.setEnabled(has_demand)
        self._refresh_sidebar()
 

    def on_grouping_changed(self):
        """
        Grouping affects ONLY final mic numbering (preview + export),
        never the timeline or internal mic IDs.
        """
        self._schedule_record()
        if hasattr(self, "final_output_preview"):
            self.final_output_preview.refresh()        
    # =============================
    # Manual assignment integration
    # =============================
    def open_manual_assignment_tab(self):
        self.goto_step("mics")
        self.mics_page.show_manual()

    def on_manual_groups_changed(self, mic_groups: dict[int, list[str]]):
        
        if self._suppress_manual_groups_callback:
            return
    
        """
        Called whenever the Manual Assignment tab changes mic groups.
        Converts groups into assignments and refreshes Timeline live.
        """
        raw = build_assignments_from_groups(mic_groups)

        self.project.assignments[:] = [
            MicAssignment(mic_number=int(a.mic_number), actors=list(a.actors or []))
            for a in raw
        ]

        self.assignments = self.project.assignments

        if hasattr(self, "timeline_view"):
            self.timeline_view.refresh()
            
        if hasattr(self, "final_output_preview"):
            self.final_output_preview.refresh()

        self.status.setText(
            f"Manual mic groups updated: {len(self.assignments)} mic(s) defined."
        )
        self._mark_plan_current()
        
    def on_manual_resolution_changed(self):
        """
        Called when an actor is moved out of the UNASSIGNED timeline row.
        """
        self._schedule_record()

        if hasattr(self, "timeline_view"):
            unresolved = self.timeline_view.unresolved_scene_count()

            if unresolved > 0:
                self.status.setText(
                    f"Manual resolution required: "
                    f"{unresolved} actor-scene assignment(s) remain."
                )
            else:
                self.status.setText(
                    "Manual timeline resolution complete. "
                    "Final output and export are now available."
                )

        if hasattr(self, "final_output_preview"):
            self.final_output_preview.refresh()    
    def refresh_all_views(self):
        """
        Refresh all views that depend on mic routing / overrides.
        Called after Timeline overrides or clears.
        """
        if hasattr(self, "final_output_preview"):
            self.final_output_preview.refresh()

        if hasattr(self, "timeline_view"):
            self.timeline_view.refresh()
            
    def rebuild_from_existing_assignments(self):
        """
        Rebuild all derived state after loading a project that already
        contains mic assignments.
        """

        if not self.assignments:
            return

        # =============================
        # Recompute adjacency (CRITICAL)
        # =============================
        self.mic_adjacency.clear()
        self.mic_adjacency_events.clear()

        for a in self.assignments:
            events = self._adjacency_events_for_mic(a.actors, a.mic_number)
            self.mic_adjacency[a.mic_number] = len(events)
            self.mic_adjacency_events[a.mic_number] = events

        # =============================
        # Rebuild Mic Assignments table
        # =============================
        self.tbl_assignments.setRowCount(len(self.assignments))
        self.tbl_assignments.setColumnCount(2)
        self.tbl_assignments.setHorizontalHeaderLabels(["Mic", "Actors"])

        for row, a in enumerate(self.assignments):
            mic_item = QTableWidgetItem(str(a.mic_number))
            mic_item.setFlags(mic_item.flags() & ~Qt.ItemFlag.ItemIsEditable)

            actors_item = QTableWidgetItem(", ".join(a.actors))
            actors_item.setFlags(actors_item.flags() & ~Qt.ItemFlag.ItemIsEditable)

            self.tbl_assignments.setItem(row, 0, mic_item)
            self.tbl_assignments.setItem(row, 1, actors_item)

        self.tbl_assignments.resizeColumnsToContents()

        # =============================
        # Rebuild Mic Explanation
        # =============================
        self._build_explanation_with_risk_summary()

        # =============================
        # Refresh dependent views
        # =============================
        if hasattr(self, "timeline_view"):
            self.timeline_view.build_timeline()

        if hasattr(self, "final_output_preview"):
            self.final_output_preview.refresh()

        # =============================
        # Manual + Grouping tabs
        # =============================
        if hasattr(self, "manual_tab"):
            self.manual_tab.rebuild_all()

        if hasattr(self, "cast_page"):
            self.cast_page.refresh()


    def activate_loaded_mic_plan(self):
        print("🔥 activate_loaded_mic_plan CALLED")

        # ✅ Source-of-truth assignments
        project_assignments = self.project.assignments or []

        print(f"   project.assignments = {len(project_assignments)}")
        print(f"   self.assignments before = {len(self.assignments)}")

        if not project_assignments:
            print("❌ No project assignments, nothing to activate")
            return

        # ✅ FORCE self.assignments to match the project (self-healing)
        self.assignments.clear()
        self.assignments.extend(project_assignments)

        print(f"   self.assignments after = {len(self.assignments)}")

        # ✅ Ensure timeline model is built
        if hasattr(self, "timeline_view"):
            self.timeline_view.build_timeline()

        # ✅ Compute adjacency
        self.mic_adjacency.clear()
        self.mic_adjacency_events.clear()

        for a in self.assignments:
            events = self._adjacency_events_for_mic(a.actors, a.mic_number)
            self.mic_adjacency[a.mic_number] = len(events)
            self.mic_adjacency_events[a.mic_number] = events

        # ✅ Mic Assignments table
        self.tbl_assignments.setRowCount(len(self.assignments))
        self.tbl_assignments.setColumnCount(2)
        self.tbl_assignments.setHorizontalHeaderLabels(["Mic", "Actors"])

        for row, a in enumerate(self.assignments):
            self.tbl_assignments.setItem(
                row, 0, QTableWidgetItem(str(a.mic_number))
            )
            self.tbl_assignments.setItem(
                row, 1, QTableWidgetItem(", ".join(a.actors))
            )

        self.tbl_assignments.resizeColumnsToContents()

        # ✅ Mic Explanation
        self._build_explanation_with_risk_summary()

        # ✅ Final Output Preview
        if hasattr(self, "final_output_preview"):
            self.final_output_preview.refresh()

        
    def show_about_dialog(self):
        dialog = QDialog(self)
        dialog.setWindowTitle("About Mic Plot Master")

        layout = QVBoxLayout(dialog)

        help_tab = HelpTab()
        layout.addWidget(help_tab)

        dialog.setLayout(layout)
        dialog.resize(500, 400)
        dialog.exec()
        
    def open_user_guide(self):
        import sys
        from pathlib import Path
        from PyQt6.QtCore import QUrl
        from PyQt6.QtGui import QDesktopServices

        if getattr(sys, "frozen", False):
            # PyInstaller runtime
            base_dir = Path(sys._MEIPASS)
        else:
            # Normal Python execution
            base_dir = Path(__file__).resolve().parents[1]

        guide_path = base_dir / "Help" / "User_Guide.html"

        if not guide_path.exists():
            QMessageBox.warning(
                self,
                "User Guide Not Found",
                f"Could not find:\n{guide_path}",
            )
            return

        QDesktopServices.openUrl(QUrl.fromLocalFile(str(guide_path)))
        
    def show_scene_capacity_dialog(self, violations):
        """
        Show a friendly scene-capacity error and optionally
        jump directly to problem scenes.
        """

        available = self.available_mics.value()

        highest_required = max(v["required"] for v in violations)

        text_lines = [
            "The following scenes require more microphones than are currently available.",
            "",
            f"Available microphones: {available}",
            "",
            "Problem scenes:",
            ""
        ]

        for v in violations:
            text_lines.extend([
                f"• {v['scene_name']}",
                f"    Requires: {v['required']} microphones",
                f"    Over limit by: {v['over_by']}",
                ""
            ])

        text_lines.extend([
            f"Increase available microphones to at least {highest_required}",
            "or reduce mic demand in the scenes above."
        ])

        msg = QMessageBox(self)
        msg.setIcon(QMessageBox.Icon.Warning)
        msg.setWindowTitle("Mic Demand Exceeds Available Microphones")
        msg.setText("\n".join(text_lines))

        btn_increase = msg.addButton(
            f"Increase Mics to {highest_required}",
            QMessageBox.ButtonRole.AcceptRole,
        )

        scene_buttons = {}

        for v in violations:
            btn = msg.addButton(
                f"Go To: {v['scene_name']}",
                QMessageBox.ButtonRole.ActionRole,
            )
            scene_buttons[btn] = v["scene_index"]

        btn_close = msg.addButton(
            QMessageBox.StandardButton.Close
        )

        while True:

            msg.exec()

            clicked = msg.clickedButton()

            if clicked == btn_increase:
                self.available_mics.setValue(highest_required)
                return

            if clicked in scene_buttons:

                self.goto_step("show")

                self.show_page.select_scene_by_index(
                    scene_buttons[clicked]
                )

                continue

            return
