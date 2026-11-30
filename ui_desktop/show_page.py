"""
Step 1: Show.

Replaces the old Scenes tab and DCA tab.

  Left  : searchable scene list (with badges for DCAs / uncast characters)
  Right : the selected scene - name, pages, and ONE table of
          Character | Actor | DCA
          plus the scene's DCA names.

Actors can be cast inline, and DCAs are assigned per actor (an actor playing two
characters in a scene gets one DCA for both rows).
"""
from __future__ import annotations

from PyQt6.QtCore import QItemSelectionModel, Qt, QSignalBlocker, QTimer
from PyQt6.QtGui import QAction, QBrush, QColor
from PyQt6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from core.project import ProjectData, Scene
from exports.csv_export import export_character_scene_list
from ui_desktop import labels as L
from ui_desktop import project_ops as ops
from ui_desktop.layout_widgets import NoScrollComboBox

UNCAST_COLOR = QColor("#C0392B")

FILTER_ALL = "All scenes"
FILTER_DCA = "With DCAs"
FILTER_UNCAST = "With uncast characters"
FILTER_EMPTY = "Empty / intermissions"


# =====================================================================
# Dialog: add / remove characters in a scene
# =====================================================================
class CharacterPickerDialog(QDialog):
    """Tick the characters that appear in the scene; type a name to create a new one."""

    def __init__(self, project: ProjectData, scene: Scene, parent=None):
        super().__init__(parent)
        self.project = project
        self.setWindowTitle(f"Characters in {scene.name}")
        self.resize(420, 560)

        self.filter = QLineEdit()
        self.filter.setPlaceholderText("Filter characters...")
        self.filter.textChanged.connect(self._apply_filter)

        self.list = QListWidget()
        self._items: dict[str, QListWidgetItem] = {}
        in_scene = set(scene.characters)
        for name in ops.ordered_characters(project):
            self._add_item(name, name in in_scene)

        self.new_name = QLineEdit()
        self.new_name.setPlaceholderText("Create a new character...")
        self.new_name.returnPressed.connect(self._create)
        btn_new = QPushButton("Create && tick")
        btn_new.clicked.connect(self._create)

        new_row = QHBoxLayout()
        new_row.addWidget(self.new_name, 1)
        new_row.addWidget(btn_new)

        self.count_label = QLabel()
        self.list.itemChanged.connect(self._update_count)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)

        root = QVBoxLayout(self)
        root.addWidget(self.filter)
        root.addWidget(self.list, 1)
        root.addLayout(new_row)
        root.addWidget(self.count_label)
        root.addWidget(buttons)
        self._update_count()

    def _add_item(self, name: str, checked: bool):
        actor = self.project.character_to_actor.get(name)
        item = QListWidgetItem(f"{name}   -   {actor}" if actor else name)
        item.setData(Qt.ItemDataRole.UserRole, name)
        item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
        item.setCheckState(Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked)
        self.list.addItem(item)
        self._items[name] = item

    def _create(self):
        name = self.new_name.text().strip()
        if not name:
            return
        existing = ops.find_character(self.project, name)
        key = existing or next(
            (n for n in self._items if n.casefold() == name.casefold()), None
        )
        if key:
            item = self._items[key]
        else:
            self._add_item(name, True)
            key = name
            item = self._items[key]
        item.setCheckState(Qt.CheckState.Checked)
        self.list.scrollToItem(item)
        self.new_name.clear()
        self.filter.clear()

    def _apply_filter(self, text: str):
        needle = text.strip().casefold()
        for name, item in self._items.items():
            item.setHidden(bool(needle) and needle not in item.text().casefold())

    def _update_count(self, *_):
        self.count_label.setText(f"{len(self.checked_names())} characters in this scene")

    def checked_names(self) -> list[str]:
        return [
            n for n, it in self._items.items()
            if it.checkState() == Qt.CheckState.Checked
        ]


# =====================================================================
# Dialog: copy this scene's DCAs to other scenes
# =====================================================================
class CopyDCAsDialog(QDialog):
    """Tick the scenes that should get the same DCAs as `source`."""

    def __init__(self, project: ProjectData, source: Scene, parent=None):
        super().__init__(parent)
        self.project = project
        self.source = source
        self.setWindowTitle(f"Copy DCAs from {source.name}")
        self.resize(480, 620)

        names = project.dca_names.get(source.id, [])
        intro = QLabel(f"Copy <b>{', '.join(names)}</b> to the scenes you tick below.")
        intro.setWordWrap(True)

        self.filter = QLineEdit()
        self.filter.setPlaceholderText("Filter scenes (e.g. 'reprise')...")
        self.filter.setClearButtonEnabled(True)
        self.filter.textChanged.connect(self._apply_filter)

        self.list = QListWidget()
        self.list.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self._items: dict[int, QListWidgetItem] = {}
        for number, scene in enumerate(project.scenes, start=1):
            if scene.id == source.id:
                continue
            has = bool(project.dca_names.get(scene.id))
            pages = ops.scene_pages(scene)
            text = f"{number}. {scene.name}" + (f"  ({pages})" if pages else "") + ("   \u266a has DCAs" if has else "")
            item = QListWidgetItem(text)
            item.setData(Qt.ItemDataRole.UserRole, scene.id)
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(Qt.CheckState.Unchecked)
            self.list.addItem(item)
            self._items[scene.id] = item
        self.list.itemChanged.connect(self._update_summary)

        btn_all = QPushButton("Tick all shown")
        btn_none = QPushButton("Untick all")
        btn_sel = QPushButton("Tick highlighted")
        btn_all.clicked.connect(lambda: self._tick(shown_only=True))
        btn_none.clicked.connect(lambda: self._set_all(Qt.CheckState.Unchecked))
        btn_sel.clicked.connect(self._tick_highlighted)
        btn_sel.setToolTip("Click one scene, Shift-click another to highlight the range, then use this.")
        row = QHBoxLayout()
        row.addWidget(btn_all)
        row.addWidget(btn_none)
        row.addWidget(btn_sel)

        self.chk_assign = QCheckBox("Also copy each actor's DCA (only for actors who are in that scene)")
        self.chk_assign.setChecked(True)
        self.chk_skip = QCheckBox("Skip scenes that already have DCAs (keeps what you've set up)")
        self.chk_skip.setChecked(True)
        self.chk_assign.toggled.connect(self._update_summary)
        self.chk_skip.toggled.connect(self._update_summary)

        self.summary = QLabel()
        self.summary.setWordWrap(True)

        self.buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        self.buttons.button(QDialogButtonBox.StandardButton.Ok).setText("Copy")
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)

        root = QVBoxLayout(self)
        root.addWidget(intro)
        root.addWidget(self.filter)
        root.addWidget(self.list, 1)
        root.addLayout(row)
        root.addWidget(self.chk_assign)
        root.addWidget(self.chk_skip)
        root.addWidget(self.summary)
        root.addWidget(self.buttons)
        self._update_summary()

    # ---- ticking ----
    def _apply_filter(self, text: str):
        needle = text.strip().casefold()
        for item in self._items.values():
            item.setHidden(bool(needle) and needle not in item.text().casefold())

    def _tick(self, shown_only: bool):
        for item in self._items.values():
            if not (shown_only and item.isHidden()):
                item.setCheckState(Qt.CheckState.Checked)

    def _set_all(self, state):
        for item in self._items.values():
            item.setCheckState(state)

    def _tick_highlighted(self):
        for item in self.list.selectedItems():
            item.setCheckState(Qt.CheckState.Checked)

    # ---- results ----
    def selected_scenes(self) -> list[Scene]:
        by_id = {s.id: s for s in self.project.scenes}
        return [
            by_id[sid] for sid, it in self._items.items()
            if it.checkState() == Qt.CheckState.Checked and sid in by_id
        ]

    def _update_summary(self, *_):
        chosen = self.selected_scenes()
        skipping = [s for s in chosen if self.chk_skip.isChecked() and self.project.dca_names.get(s.id)]
        will = len(chosen) - len(skipping)
        text = f"{will} scene{'s' if will != 1 else ''} will get these DCAs."
        if skipping:
            text += f"  {len(skipping)} skipped (already have DCAs)."
        replacing = [s for s in chosen if not self.chk_skip.isChecked() and self.project.dca_names.get(s.id)]
        if replacing:
            text += f"  <b>{len(replacing)} existing DCA setup(s) will be replaced.</b>"
        self.summary.setText(text)
        self.buttons.button(QDialogButtonBox.StandardButton.Ok).setEnabled(will > 0)


# =====================================================================
# Page
# =====================================================================
class ShowPage(QWidget):
    COL_CHARACTER = 0
    COL_ACTOR = 1
    COL_DCA = 2

    def __init__(self, project: ProjectData, on_change=None):
        super().__init__()
        self.project = project
        self.on_change = on_change
        self.current_scene: Scene | None = None
        self._loading = False

        self._build_ui()
        ops.sort_scenes_by_pages(self.project)
        self.refresh()

    # -----------------------------------------------------------------
    # UI construction
    # -----------------------------------------------------------------
    def _build_ui(self):
        # ---------- Left: scene list ----------
        self.scene_filter = QLineEdit()
        self.scene_filter.setPlaceholderText("Search scenes...")
        self.scene_filter.setClearButtonEnabled(True)
        self.scene_filter.textChanged.connect(self.refresh_scene_list)

        self.scene_filter_mode = QComboBox()
        self.scene_filter_mode.addItems([FILTER_ALL, FILTER_DCA, FILTER_UNCAST, FILTER_EMPTY])
        self.scene_filter_mode.currentIndexChanged.connect(self.refresh_scene_list)

        self.scene_list = QListWidget()
        self.scene_list.currentItemChanged.connect(self._on_scene_item_changed)

        self.scene_count_label = QLabel()

        self.btn_add_scene = QPushButton("Add Scene")
        self.btn_add_scene.clicked.connect(self.add_scene)
        self.btn_delete_scene = QPushButton("Delete Scene")
        self.btn_delete_scene.clicked.connect(self.delete_scene)

        self.btn_export_csv = QPushButton(L.BUTTON_EXPORT_SCENES)
        self.btn_export_csv.setToolTip(L.TIP_EXPORT_SCENES)
        self.btn_export_csv.clicked.connect(self.export_scene_csv)

        btn_row = QHBoxLayout()
        btn_row.addWidget(self.btn_add_scene)
        btn_row.addWidget(self.btn_delete_scene)

        left = QWidget()
        left_lay = QVBoxLayout(left)
        left_lay.setContentsMargins(0, 0, 6, 0)
        left_lay.addWidget(QLabel("<b>Scenes</b>"))
        left_lay.addWidget(self.scene_filter)
        left_lay.addWidget(self.scene_filter_mode)
        left_lay.addWidget(self.scene_list, 1)
        left_lay.addWidget(self.scene_count_label)
        left_lay.addLayout(btn_row)
        left_lay.addWidget(self.btn_export_csv)

        # ---------- Right: scene detail ----------
        self.scene_name = QLineEdit()
        self.scene_name.editingFinished.connect(self.update_scene)

        self.start_page = QSpinBox()
        self.end_page = QSpinBox()
        for sp in (self.start_page, self.end_page):
            sp.setRange(0, 10000)
            sp.setKeyboardTracking(False)
            sp.editingFinished.connect(self.update_scene)
            sp.lineEdit().returnPressed.connect(self._commit_and_advance)

        self.btn_copy = QPushButton("Copy from previous scene")
        copy_menu = QMenu(self.btn_copy)
        copy_menu.addAction("Characters", self.copy_characters_from_previous)
        copy_menu.addAction("DCAs", self.copy_dcas_from_previous)
        self.btn_copy.setMenu(copy_menu)

        title_row = QHBoxLayout()
        title_row.addWidget(QLabel("Scene:"))
        title_row.addWidget(self.scene_name, 1)
        title_row.addSpacing(12)
        title_row.addWidget(QLabel("Pages:"))
        title_row.addWidget(self.start_page)
        title_row.addWidget(QLabel("-"))
        title_row.addWidget(self.end_page)
        title_row.addSpacing(12)
        title_row.addWidget(self.btn_copy)

        # Character table
        self.char_sort = QComboBox()
        self.char_sort.addItems(
            [ops.SORT_AZ, ops.SORT_ZA, ops.SORT_ADDED, ops.SORT_ADDED_REV, ops.SORT_CUSTOM]
        )
        self.char_sort.currentTextChanged.connect(self._on_char_sort_changed)

        self.btn_pick = QPushButton("Add / remove characters...")
        self.btn_pick.clicked.connect(self.pick_characters)
        self.btn_remove = QPushButton("Remove selected")
        self.btn_remove.clicked.connect(self.remove_selected_characters)
        self.btn_select_no_dca = QPushButton("Select without a DCA")
        self.btn_select_no_dca.clicked.connect(self.select_without_dca)
        self.btn_set_dca = QPushButton("Set DCA for selected")
        self.dca_menu = QMenu(self.btn_set_dca)
        self.dca_menu.aboutToShow.connect(lambda: self._build_dca_menu(self.dca_menu))
        self.btn_set_dca.setMenu(self.dca_menu)
        self.btn_up = QPushButton("Move up")
        self.btn_down = QPushButton("Move down")
        self.btn_up.clicked.connect(lambda: self._move_selected(-1))
        self.btn_down.clicked.connect(lambda: self._move_selected(+1))

        table_head = QHBoxLayout()
        table_head.addWidget(QLabel("<b>Characters in this scene</b>"))
        table_head.addStretch(1)
        table_head.addWidget(QLabel("Sort:"))
        table_head.addWidget(self.char_sort)

        self.table = QTableWidget(0, 3)
        self.table.setHorizontalHeaderLabels(["Character", "Actor", "DCA"])
        hh = self.table.horizontalHeader()
        hh.setSectionResizeMode(self.COL_CHARACTER, QHeaderView.ResizeMode.Stretch)
        hh.setSectionResizeMode(self.COL_ACTOR, QHeaderView.ResizeMode.Stretch)
        hh.setSectionResizeMode(self.COL_DCA, QHeaderView.ResizeMode.Interactive)
        self.table.setColumnWidth(self.COL_DCA, 170)
        self.table.verticalHeader().setVisible(False)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self._table_menu)
        self.table.itemSelectionChanged.connect(self._update_selection_ui)

        table_btns = QHBoxLayout()
        table_btns.addWidget(self.btn_pick)
        table_btns.addWidget(self.btn_remove)
        table_btns.addSpacing(12)
        table_btns.addWidget(self.btn_select_no_dca)
        table_btns.addWidget(self.btn_set_dca)
        table_btns.addStretch(1)
        table_btns.addWidget(self.btn_up)
        table_btns.addWidget(self.btn_down)

        self.table_hint = QLabel(
            "Ctrl-click or Shift-click character names to select several, then use "
            "'Set DCA for selected' (or right-click) to give them all the same DCA."
        )
        self.table_hint.setStyleSheet("color: palette(mid);")

        # DCA group
        self.dca_list = QListWidget()
        self.dca_list.setMaximumHeight(140)
        self.btn_dca_add = QPushButton("Add DCA...")
        self.btn_dca_rename = QPushButton("Rename...")
        self.btn_dca_delete = QPushButton("Delete")
        self.btn_dca_copy = QPushButton("Copy to scenes...")
        self.btn_dca_copy.setToolTip(
            "Give other scenes (a reprise, a repeated number) the same DCAs as this one."
        )
        self.btn_dca_copy.clicked.connect(self.copy_dcas_to_other_scenes)
        self.btn_dca_add.clicked.connect(self._add_dca)
        self.btn_dca_rename.clicked.connect(self._rename_dca)
        self.btn_dca_delete.clicked.connect(self._delete_dca)

        dca_btns = QVBoxLayout()
        dca_btns.addWidget(self.btn_dca_add)
        dca_btns.addWidget(self.btn_dca_rename)
        dca_btns.addWidget(self.btn_dca_delete)
        dca_btns.addSpacing(6)
        dca_btns.addWidget(self.btn_dca_copy)
        dca_btns.addStretch(1)

        dca_row = QHBoxLayout()
        dca_row.addWidget(self.dca_list, 1)
        dca_row.addLayout(dca_btns)

        self.dca_box = QGroupBox("DCAs in this scene (songs only - leave empty for dialogue scenes)")
        dca_lay = QVBoxLayout(self.dca_box)
        dca_lay.addLayout(dca_row)

        self.detail = QWidget()
        right_lay = QVBoxLayout(self.detail)
        right_lay.setContentsMargins(6, 0, 0, 0)
        right_lay.addLayout(title_row)
        right_lay.addSpacing(6)
        right_lay.addLayout(table_head)
        right_lay.addWidget(self.table, 1)
        right_lay.addWidget(self.table_hint)
        right_lay.addLayout(table_btns)
        right_lay.addWidget(self.dca_box)

        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.addWidget(left)
        splitter.addWidget(self.detail)
        splitter.setStretchFactor(0, 1)
        splitter.setStretchFactor(1, 3)
        splitter.setSizes([320, 900])
        splitter.setChildrenCollapsible(False)

        root = QVBoxLayout(self)
        root.addWidget(splitter)

    # -----------------------------------------------------------------
    # Helpers
    # -----------------------------------------------------------------
    def _notify(self):
        if self.on_change:
            self.on_change()

    def _scene_by_id(self, sid) -> Scene | None:
        return next((s for s in self.project.scenes if s.id == sid), None)

    def _scene_label(self, scene: Scene, number: int) -> str:
        label = f"{number}. {scene.name}"
        pages = ops.scene_pages(scene)
        if pages:
            label += f"  ({pages})"
        if ops.is_intermission(scene) and "intermission" in (scene.name or "").lower():
            label = f"[INTERMISSION] {label}"
        badges = ""
        if self.project.dca_names.get(scene.id):
            badges += "  \u266a"
        if ops.uncast_in_scene(self.project, scene):
            badges += "  \u26a0"
        return label + badges

    def _passes_filter(self, scene: Scene) -> bool:
        text = self.scene_filter.text().strip().casefold()
        if text:
            hay = f"{scene.name} {ops.scene_pages(scene)}".casefold()
            if text not in hay:
                return False
        mode = self.scene_filter_mode.currentText()
        if mode == FILTER_DCA:
            return bool(self.project.dca_names.get(scene.id))
        if mode == FILTER_UNCAST:
            return bool(ops.uncast_in_scene(self.project, scene))
        if mode == FILTER_EMPTY:
            return not scene.characters
        return True

    # -----------------------------------------------------------------
    # Refresh
    # -----------------------------------------------------------------
    def showEvent(self, event):
        # Casting / characters may have changed on the Cast step.
        self.refresh()
        super().showEvent(event)

    def refresh(self):
        """Rebuild the scene list and the scene detail, keeping the selection."""
        self.refresh_scene_list()
        self._load_current_scene()

    def refresh_scene_list(self, *_):
        keep = self.current_scene.id if self.current_scene else None
        with QSignalBlocker(self.scene_list):
            self.scene_list.clear()
            shown = 0
            for number, scene in enumerate(self.project.scenes, start=1):
                if not self._passes_filter(scene):
                    continue
                item = QListWidgetItem(self._scene_label(scene, number))
                item.setData(Qt.ItemDataRole.UserRole, scene.id)
                if ops.is_intermission(scene):
                    item.setForeground(QBrush(Qt.GlobalColor.gray))
                self.scene_list.addItem(item)
                shown += 1

            total = len(self.project.scenes)
            self.scene_count_label.setText(
                f"{total} scene{'s' if total != 1 else ''}"
                + (f"  (showing {shown})" if shown != total else "")
            )

            if keep is not None:
                for i in range(self.scene_list.count()):
                    if self.scene_list.item(i).data(Qt.ItemDataRole.UserRole) == keep:
                        self.scene_list.setCurrentRow(i)
                        break

        # If the selected scene is no longer visible (filtered) keep showing it,
        # but if nothing is selected pick the first visible one.
        if self.scene_list.currentRow() < 0 and self.current_scene is None and self.scene_list.count():
            self.scene_list.setCurrentRow(0)

    def _on_scene_item_changed(self, current, _previous):
        if current is None:
            return
        self.current_scene = self._scene_by_id(current.data(Qt.ItemDataRole.UserRole))
        self._load_current_scene()

    def _load_current_scene(self):
        scene = self.current_scene
        if scene is not None and scene not in self.project.scenes:
            scene = self.current_scene = None

        enabled = scene is not None
        for w in (
            self.scene_name, self.start_page, self.end_page, self.btn_pick,
            self.btn_remove, self.table, self.btn_copy, self.dca_box,
            self.btn_delete_scene, self.char_sort,
        ):
            w.setEnabled(enabled)

        self._loading = True
        try:
            if not enabled:
                with QSignalBlocker(self.scene_name):
                    self.scene_name.clear()
                self.table.setRowCount(0)
                self.dca_list.clear()
                self._update_move_buttons()
                self._update_selection_ui()
                return

            with QSignalBlocker(self.scene_name), QSignalBlocker(self.start_page), QSignalBlocker(self.end_page):
                self.scene_name.setText(scene.name)
                self.start_page.setValue(scene.start_page or 0)
                self.end_page.setValue(scene.end_page or 0)
        finally:
            self._loading = False

        self._populate_table()
        self._refresh_dca_list()
        self._update_move_buttons()

    # -----------------------------------------------------------------
    # Scene operations
    # -----------------------------------------------------------------
    def add_scene(self):
        self.scene_filter.clear()
        self.scene_filter_mode.setCurrentIndex(0)

        sid = ops.next_scene_id(self.project)
        scene = Scene(
            id=sid,
            name=f"Scene {len(self.project.scenes) + 1}",
            start_page=0,
            end_page=0,
            characters=[],
        )
        with ops.preserve_scene_overrides(self.project):
            self.project.scenes.append(scene)
            ops.sort_scenes_by_pages(self.project)
        self.current_scene = scene
        self.refresh()
        self.scene_name.setFocus()
        self.scene_name.selectAll()
        self._notify()

    def delete_scene(self):
        scene = self.current_scene
        if not scene:
            return
        reply = QMessageBox.question(
            self,
            "Delete Scene",
            f"Delete '{scene.name}'?\nThis cannot be undone.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if reply != QMessageBox.StandardButton.Yes:
            return

        idx = self.project.scenes.index(scene)
        with ops.preserve_scene_overrides(self.project):
            ops.delete_scene(self.project, scene)
        remaining = self.project.scenes
        self.current_scene = remaining[min(idx, len(remaining) - 1)] if remaining else None
        self.refresh()
        self._notify()

    def update_scene(self):
        if self._loading or not self.current_scene:
            return
        scene = self.current_scene
        new_name = self.scene_name.text().strip() or "Untitled Scene"
        new_start = self.start_page.value()
        new_end = self.end_page.value()

        changed = (
            new_name != scene.name
            or new_start != scene.start_page
            or new_end != scene.end_page
        )
        if not changed:
            return

        scene.name, scene.start_page, scene.end_page = new_name, new_start, new_end
        with ops.preserve_scene_overrides(self.project):
            ops.sort_scenes_by_pages(self.project)
        self.refresh_scene_list()
        self._notify()

    def _commit_and_advance(self):
        self.update_scene()
        self.focusNextChild()

    def select_scene_by_index(self, scene_index: int):
        """Used by the 'go to problem scene' dialog."""
        if not (0 <= scene_index < len(self.project.scenes)):
            return
        self.scene_filter.clear()
        self.scene_filter_mode.setCurrentIndex(0)
        self.current_scene = self.project.scenes[scene_index]
        self.refresh()
        self.scene_list.scrollToItem(self.scene_list.currentItem())

    def export_scene_csv(self):
        path, _ = QFileDialog.getSaveFileName(
            self, L.DIALOG_EXPORT_SCENES, L.DEFAULT_FILE_SCENES, L.CSV_FILTER
        )
        if not path:
            return
        if not path.lower().endswith(".csv"):
            path += ".csv"
        export_character_scene_list(path, self.project)

    # -----------------------------------------------------------------
    # Character table
    # -----------------------------------------------------------------
    def _ordered_scene_characters(self) -> list[str]:
        if not self.current_scene:
            return []
        chars = list(self.current_scene.characters)
        mode = self.char_sort.currentText()
        if mode == ops.SORT_CUSTOM:
            return chars
        return ops.sort_by_mode(chars, mode, self.project.characters)

    def _row_character(self, row: int) -> str:
        item = self.table.item(row, self.COL_CHARACTER)
        return item.text() if item else ""

    def _populate_table(self):
        scene = self.current_scene
        self._loading = True
        try:
            self.table.setRowCount(0)
            if not scene:
                return

            names = self.project.dca_names.get(scene.id, [])
            actors = sorted(self.project.actors, key=str.lower)
            chars = self._ordered_scene_characters()
            self.table.setRowCount(len(chars))

            for r, ch in enumerate(chars):
                item = QTableWidgetItem(ch)
                item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
                self.table.setItem(r, self.COL_CHARACTER, item)

                actor_combo = NoScrollComboBox()
                actor_combo.setEditable(True)
                actor_combo.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
                actor_combo.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
                actor_combo.addItem("")
                actor_combo.addItems(actors)
                current = self.project.character_to_actor.get(ch)
                if current:
                    actor_combo.setCurrentText(current)
                actor_combo.activated.connect(
                    lambda _i, c=actor_combo, name=ch: self._commit_actor(c, name)
                )
                actor_combo.lineEdit().editingFinished.connect(
                    lambda c=actor_combo, name=ch: self._commit_actor(c, name)
                )
                self.table.setCellWidget(r, self.COL_ACTOR, actor_combo)

                dca_combo = NoScrollComboBox()
                dca_combo.addItem("")
                dca_combo.addItems(names)
                dca_combo.currentTextChanged.connect(
                    lambda text, name=ch: self._on_dca_changed(name, text)
                )
                self.table.setCellWidget(r, self.COL_DCA, dca_combo)

            self._sync_row_states()
        finally:
            self._loading = False
        self._update_selection_ui()

    def _sync_row_states(self):
        """Refresh DCA combos + uncast styling without rebuilding the table."""
        scene = self.current_scene
        if not scene:
            return
        names = self.project.dca_names.get(scene.id, [])
        assign = self.project.dca_assignments.get(scene.id, {})
        was_loading = self._loading
        self._loading = True
        try:
            for r in range(self.table.rowCount()):
                ch = self._row_character(r)
                actor = self.project.character_to_actor.get(ch)

                item = self.table.item(r, self.COL_CHARACTER)
                if actor:
                    item.setForeground(QBrush())
                    item.setToolTip("")
                else:
                    item.setForeground(QBrush(UNCAST_COLOR))
                    item.setToolTip("Not cast yet - this will show as UNCAST in the mic plan.")

                combo = self.table.cellWidget(r, self.COL_DCA)
                if combo is None:
                    continue
                with QSignalBlocker(combo):
                    combo.setEnabled(bool(actor) and bool(names))
                    cur = assign.get(actor, "") if actor else ""
                    combo.setCurrentText(cur if cur in names else "")
                if not names:
                    combo.setToolTip("Add a DCA to this scene first (box below).")
                elif not actor:
                    combo.setToolTip("Cast this character first.")
                else:
                    combo.setToolTip("")
        finally:
            self._loading = was_loading

    def _commit_actor(self, combo: QComboBox, character: str):
        if self._loading:
            return
        text = combo.currentText().strip()
        previous = self.project.character_to_actor.get(character)
        if (text or None) == previous:
            return

        created = ops.cast_actor(self.project, character, text)
        if created:
            # Other rows' dropdowns need the new name; rebuild once the popup has closed.
            QTimer.singleShot(0, self._populate_table)
        else:
            self._sync_row_states()
        self._refresh_dca_list()
        self.refresh_scene_list()
        self._notify()

    def _on_dca_changed(self, character: str, text: str):
        if self._loading or not self.current_scene:
            return
        actor = self.project.character_to_actor.get(character)
        if not actor:
            return
        sid = self.current_scene.id
        assign = self.project.dca_assignments.setdefault(sid, {})
        if text:
            assign[actor] = text
        else:
            assign.pop(actor, None)
        self._sync_row_states()      # same actor on another row follows
        self._refresh_dca_list()
        self._notify()

    def _on_char_sort_changed(self, mode: str):
        if self.current_scene and mode == ops.SORT_CUSTOM:
            # Start Custom from what is currently on screen.
            visible = [self._row_character(r) for r in range(self.table.rowCount())]
            if visible and visible != self.current_scene.characters:
                self.current_scene.characters = visible
                self._notify()
        self._populate_table()
        self._update_move_buttons()

    def _update_move_buttons(self):
        custom = self.char_sort.currentText() == ops.SORT_CUSTOM and self.current_scene is not None
        self.btn_up.setEnabled(custom)
        self.btn_down.setEnabled(custom)

    def _move_selected(self, delta: int):
        scene = self.current_scene
        rows = sorted({i.row() for i in self.table.selectedIndexes()})
        if not scene or len(rows) != 1:
            return
        r = rows[0]
        n = r + delta
        chars = scene.characters
        if not (0 <= r < len(chars) and 0 <= n < len(chars)):
            return
        chars[r], chars[n] = chars[n], chars[r]
        self._populate_table()
        self.table.selectRow(n)
        self._notify()

    # ---- add / remove characters ----
    def pick_characters(self):
        scene = self.current_scene
        if not scene:
            return
        dlg = CharacterPickerDialog(self.project, scene, self)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return

        picked = [ops.add_character(self.project, n) for n in dlg.checked_names()]
        picked_set = set(picked)
        new_list = [c for c in scene.characters if c in picked_set]
        new_list += [c for c in picked if c not in new_list]

        if new_list != scene.characters:
            removed = [c for c in scene.characters if c not in picked_set]
            scene.characters = new_list
            for c in removed:
                actor = self.project.character_to_actor.get(c)
                if actor:
                    ops.prune_dca(self.project, actor)
            self.refresh()
            self._notify()
        else:
            self.refresh()   # characters may have been created but not ticked

    def remove_selected_characters(self):
        scene = self.current_scene
        rows = sorted({i.row() for i in self.table.selectedIndexes()})
        if not scene or not rows:
            QMessageBox.information(self, "Remove", "Click a character name in the table first.")
            return
        gone = {self._row_character(r) for r in rows}
        actors = {self.project.character_to_actor.get(c) for c in gone}
        scene.characters = [c for c in scene.characters if c not in gone]
        for a in actors:
            if a:
                ops.prune_dca(self.project, a)
        self.refresh()
        self._notify()

    # ---- right-click menu ----
    def _table_menu(self, pos):
        row = self.table.rowAt(pos.y())
        if row < 0:
            return
        selected_rows = {i.row() for i in self.table.selectedIndexes()}
        if row not in selected_rows:
            self.table.selectRow(row)
        ch = self._row_character(row)

        menu = QMenu(self)
        dca_menu = menu.addMenu("Set DCA for selected")
        self._build_dca_menu(dca_menu)
        act_no_dca = menu.addAction("Select everyone with no DCA")
        act_no_dca.setEnabled(bool(self._rows_without_dca()))
        menu.addSeparator()
        act_remove = menu.addAction("Remove from this scene")
        act_rename = menu.addAction("Rename character...")
        menu.addSeparator()
        act_delete = menu.addAction("Delete character from whole show...")

        chosen = menu.exec(self.table.viewport().mapToGlobal(pos))
        if chosen == act_no_dca:
            self.select_without_dca()
        elif chosen == act_remove:
            self.remove_selected_characters()
        elif chosen == act_rename:
            self._rename_character(ch)
        elif chosen == act_delete:
            self._delete_character(ch)

    def _rename_character(self, old: str):
        new, ok = QInputDialog.getText(self, "Rename Character", "Character name:", text=old)
        new = (new or "").strip()
        if not ok or not new or new == old:
            return
        if ops.find_character(self.project, new, exclude=old):
            QMessageBox.warning(self, "Character Already Exists", f"'{new}' already exists.")
            return
        ops.rename_character(self.project, old, new)
        self.refresh()
        self._notify()

    def _delete_character(self, name: str):
        reply = QMessageBox.question(
            self,
            "Delete Character",
            f"Delete '{name}'?\n\nThis removes the character from the whole show, "
            "including every scene it appears in.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if reply != QMessageBox.StandardButton.Yes:
            return
        ops.delete_character(self.project, name)
        self.refresh()
        self._notify()

    # -----------------------------------------------------------------
    # Apply a DCA to several selected rows at once
    # -----------------------------------------------------------------
    def _selected_rows(self) -> list[int]:
        return sorted({i.row() for i in self.table.selectedIndexes()})

    def _rows_without_dca(self) -> list[int]:
        """Rows whose character is cast but whose actor has no DCA in this scene."""
        scene = self.current_scene
        if not scene:
            return []
        names = self.project.dca_names.get(scene.id, [])
        if not names:
            return []
        assign = self.project.dca_assignments.get(scene.id, {})
        rows = []
        for r in range(self.table.rowCount()):
            actor = self.project.character_to_actor.get(self._row_character(r))
            if actor and assign.get(actor) not in names:
                rows.append(r)
        return rows

    def select_without_dca(self):
        """Select every cast character whose actor has no DCA yet (then use 'Set DCA for selected')."""
        rows = self._rows_without_dca()
        if not rows:
            return
        model = self.table.model()
        self.table.clearSelection()
        flags = (
            QItemSelectionModel.SelectionFlag.Select | QItemSelectionModel.SelectionFlag.Rows
        )
        for r in rows:
            self.table.selectionModel().select(model.index(r, self.COL_CHARACTER), flags)
        self.table.scrollTo(model.index(rows[0], self.COL_CHARACTER))
        self.table.setFocus()

    def _update_selection_ui(self):
        missing = len(self._rows_without_dca())
        has_dcas = bool(
            self.current_scene and self.project.dca_names.get(self.current_scene.id)
        )
        self.btn_select_no_dca.setText(
            f"Select without a DCA ({missing})" if has_dcas else "Select without a DCA"
        )
        self.btn_select_no_dca.setEnabled(missing > 0)
        self.btn_select_no_dca.setToolTip(
            "Everyone who is cast in this scene already has a DCA." if has_dcas and not missing
            else "Add a DCA to this scene first (box below)." if not has_dcas
            else "Selects every cast character whose actor has no DCA yet. "
                 "Characters that aren't cast are skipped."
        )
        n = len(self._selected_rows())
        has_names = bool(
            self.current_scene and self.project.dca_names.get(self.current_scene.id)
        )
        self.btn_set_dca.setText(f"Set DCA for selected ({n})" if n else "Set DCA for selected")
        self.btn_set_dca.setEnabled(n > 0 and has_names)
        self.btn_set_dca.setToolTip(
            "" if has_names else "Add a DCA to this scene first (box below)."
        )

    def _build_dca_menu(self, menu: QMenu):
        menu.clear()
        names = self.project.dca_names.get(self.current_scene.id, []) if self.current_scene else []
        for name in names:
            menu.addAction(name, lambda _checked=False, n=name: self._apply_dca_to_selected(n))
        if names:
            menu.addSeparator()
        act = menu.addAction("Clear DCA", lambda _checked=False: self._apply_dca_to_selected(""))
        act.setEnabled(bool(self._selected_rows()))
        if not names:
            menu.insertAction(act, QAction("(add a DCA to this scene first)", menu, enabled=False))

    def _apply_dca_to_selected(self, dca: str):
        """Give every selected, cast character's actor this DCA ('' clears it)."""
        scene = self.current_scene
        rows = self._selected_rows()
        if not scene or not rows:
            return

        actors, uncast = set(), []
        for r in rows:
            ch = self._row_character(r)
            actor = self.project.character_to_actor.get(ch)
            if actor:
                actors.add(actor)
            else:
                uncast.append(ch)

        assign = self.project.dca_assignments.setdefault(scene.id, {})
        for actor in actors:
            if dca:
                assign[actor] = dca
            else:
                assign.pop(actor, None)

        self._sync_row_states()      # selection is kept: nothing is rebuilt
        self._refresh_dca_list()
        self._notify()

        if uncast:
            QMessageBox.information(
                self,
                "Some characters skipped",
                "These characters aren't cast yet, so they were skipped:\n\n"
                + "\n".join(f"  - {c}" for c in uncast)
                + "\n\nCast them first, then apply the DCA again.",
            )

    # -----------------------------------------------------------------
    # DCAs (names are per scene; assignments are per actor)
    # -----------------------------------------------------------------
    def _names(self) -> list[str]:
        return self.project.dca_names.setdefault(self.current_scene.id, [])

    def _refresh_dca_list(self):
        scene = self.current_scene
        self.dca_list.clear()
        if not scene:
            return
        names = self.project.dca_names.get(scene.id, [])
        assign = self.project.dca_assignments.get(scene.id, {})
        in_scene = set(ops.actors_in_scene(self.project, scene))
        for n in names:
            count = sum(1 for a, d in assign.items() if d == n and a in in_scene)
            self.dca_list.addItem(f"{n}   ({count})")
        self.btn_dca_copy.setEnabled(bool(names))
        self._update_selection_ui()

    def _selected_dca(self) -> str | None:
        row = self.dca_list.currentRow()
        names = self.project.dca_names.get(self.current_scene.id, []) if self.current_scene else []
        if row < 0 or row >= len(names):
            QMessageBox.information(self, "DCA", "Click a DCA in the list first.")
            return None
        return names[row]

    def _add_dca(self):
        if not self.current_scene:
            return
        name, ok = QInputDialog.getText(self, "Add DCA", "DCA name:")
        name = (name or "").strip()
        if not ok or not name:
            return
        names = self._names()
        if name.lower() in (n.lower() for n in names):
            QMessageBox.information(self, "Add DCA", "That DCA already exists in this scene.")
            return
        names.append(name)
        self._populate_table()
        self._refresh_dca_list()
        self.refresh_scene_list()
        self._notify()

    def _rename_dca(self):
        old = self._selected_dca()
        if old is None:
            return
        new, ok = QInputDialog.getText(self, "Rename DCA", "New name:", text=old)
        new = (new or "").strip()
        if not ok or not new or new == old:
            return
        names = self._names()
        if new.lower() in (n.lower() for n in names if n != old):
            QMessageBox.information(self, "Rename DCA", "That name is already used in this scene.")
            return
        names[names.index(old)] = new
        assign = self.project.dca_assignments.setdefault(self.current_scene.id, {})
        for a, d in list(assign.items()):
            if d == old:
                assign[a] = new
        self._populate_table()
        self._refresh_dca_list()
        self._notify()

    def _delete_dca(self):
        old = self._selected_dca()
        if old is None:
            return
        self._names().remove(old)
        assign = self.project.dca_assignments.setdefault(self.current_scene.id, {})
        for a, d in list(assign.items()):
            if d == old:
                del assign[a]
        self._populate_table()
        self._refresh_dca_list()
        self.refresh_scene_list()
        self._notify()

    # -----------------------------------------------------------------
    # Copy this scene's DCAs to other scenes
    # -----------------------------------------------------------------
    def copy_dcas_to_other_scenes(self):
        scene = self.current_scene
        if not scene or not self.project.dca_names.get(scene.id):
            QMessageBox.information(self, "Copy DCAs", "Add a DCA to this scene first.")
            return
        if len(self.project.scenes) < 2:
            QMessageBox.information(self, "Copy DCAs", "There are no other scenes to copy to.")
            return

        dlg = CopyDCAsDialog(self.project, scene, self)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return

        results = ops.copy_dca_setup(
            self.project,
            scene,
            dlg.selected_scenes(),
            copy_assignments=dlg.chk_assign.isChecked(),
            skip_existing=dlg.chk_skip.isChecked(),
        )
        self.refresh()
        self._notify()

        done = [r for r in results if not r["skipped"]]
        skipped = [r for r in results if r["skipped"]]
        names = ", ".join(self.project.dca_names.get(scene.id, []))
        lines = [f"Copied {names} to {len(done)} scene{'s' if len(done) != 1 else ''}.", ""]
        for r in done[:12]:
            line = f"  - {r['scene'].name}: {r['assigned']} actor(s) assigned"
            if r["unassigned"]:
                who = ", ".join(r["unassigned"][:4]) + (", ..." if len(r["unassigned"]) > 4 else "")
                line += f"; {len(r['unassigned'])} in the scene without a DCA ({who})"
            lines.append(line)
        if len(done) > 12:
            lines.append(f"  ...and {len(done) - 12} more scenes")
        if skipped:
            lines += ["", "Skipped (already had DCAs): " + ", ".join(r["scene"].name for r in skipped[:8])
                      + (", ..." if len(skipped) > 8 else "")]
        QMessageBox.information(self, "DCAs copied", "\n".join(lines))

    # -----------------------------------------------------------------
    # Copy from previous scene
    # -----------------------------------------------------------------
    def _previous_scene(self) -> Scene | None:
        if not self.current_scene:
            return None
        idx = self.project.scenes.index(self.current_scene)
        return self.project.scenes[idx - 1] if idx > 0 else None

    def copy_characters_from_previous(self):
        prev = self._previous_scene()
        scene = self.current_scene
        if not prev or not scene:
            QMessageBox.information(self, "Copy", "There is no previous scene to copy from.")
            return
        if scene.characters:
            reply = QMessageBox.question(
                self,
                "Copy characters",
                f"Replace the characters in '{scene.name}' with those from '{prev.name}'?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            )
            if reply != QMessageBox.StandardButton.Yes:
                return
        scene.characters = list(prev.characters)
        self.refresh()
        self._notify()

    def copy_dcas_from_previous(self):
        prev = self._previous_scene()
        scene = self.current_scene
        if not prev or not scene:
            QMessageBox.information(self, "Copy", "There is no previous scene to copy from.")
            return
        prev_names = list(self.project.dca_names.get(prev.id, []))
        if not prev_names:
            QMessageBox.information(self, "Copy", f"'{prev.name}' has no DCAs to copy.")
            return
        if self.project.dca_names.get(scene.id):
            reply = QMessageBox.question(
                self,
                "Copy DCAs",
                f"Replace the DCAs in '{scene.name}' with those from '{prev.name}'?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            )
            if reply != QMessageBox.StandardButton.Yes:
                return

        self.project.dca_names[scene.id] = prev_names
        in_scene = set(ops.actors_in_scene(self.project, scene))
        prev_assign = self.project.dca_assignments.get(prev.id, {})
        self.project.dca_assignments[scene.id] = {
            a: d for a, d in prev_assign.items() if a in in_scene and d in prev_names
        }
        self.refresh()
        self._notify()
