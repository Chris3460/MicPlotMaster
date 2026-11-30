"""
Step 2: Cast.

Replaces the old Cast tab and Grouping tab.

  Table : Character | Actor | Group | Scenes
  Left  : actor list (add / rename / delete) with a "where does this actor appear" panel

The Group column follows the grouping mode:
  none      -> column hidden
  character -> each character has its own group
  actor     -> the group belongs to the actor (all of their characters follow)

Grouping only affects final mic numbering (preview/export), never the timeline.
"""
from __future__ import annotations

from collections import Counter

from PyQt6.QtCore import Qt, QSignalBlocker, QTimer
from PyQt6.QtGui import QBrush, QColor
from PyQt6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QFileDialog,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from core.project import ProjectData
from exports.csv_export import export_character_actor_list
from ui_desktop import labels as L
from ui_desktop import project_ops as ops
from ui_desktop.layout_widgets import NoScrollComboBox

LEADS = "Leads"
UNCAST_COLOR = QColor("#C0392B")

GROUP_MODES = [("No grouping", "none"), ("By actor", "actor"), ("By character", "character")]


class CastPage(QWidget):
    COL_CHARACTER = 0
    COL_ACTOR = 1
    COL_GROUP = 2
    COL_SCENES = 3

    def __init__(self, project: ProjectData, on_change=None, on_grouping_change=None):
        super().__init__()
        self.project = project
        self.on_change = on_change
        self.on_grouping_change = on_grouping_change
        self._loading = False

        self._build_ui()
        self.refresh()

    # -----------------------------------------------------------------
    # UI
    # -----------------------------------------------------------------
    def _build_ui(self):
        # ---------- toolbar ----------
        self.filter = QLineEdit()
        self.filter.setPlaceholderText("Filter characters or actors...")
        self.filter.setClearButtonEnabled(True)
        self.filter.textChanged.connect(self._apply_filter)

        self.chk_uncast = QCheckBox("Uncast only")
        self.chk_uncast.toggled.connect(self._apply_filter)

        self.char_sort = QComboBox()
        self.char_sort.addItems(ops.CHARACTER_SORT_MODES)
        self.char_sort.setCurrentText(self.project.character_sort_mode or ops.SORT_AZ)
        self.char_sort.currentTextChanged.connect(self._on_char_sort_changed)

        self.btn_up = QPushButton("Move up")
        self.btn_down = QPushButton("Move down")
        self.btn_up.clicked.connect(lambda: self._move_character(-1))
        self.btn_down.clicked.connect(lambda: self._move_character(+1))

        self.group_mode = QComboBox()
        for label, value in GROUP_MODES:
            self.group_mode.addItem(label, value)
        mode = (self.project.grouping_mode or "none").strip().lower()
        idx = max(0, self.group_mode.findData(mode))
        self.group_mode.setCurrentIndex(idx)
        self.group_mode.currentIndexChanged.connect(self._on_group_mode_changed)

        self.btn_add_group = QPushButton("Add group...")
        self.btn_add_group.clicked.connect(self._add_group)

        top = QHBoxLayout()
        top.addWidget(self.filter, 1)
        top.addWidget(self.chk_uncast)
        top.addSpacing(16)
        top.addWidget(QLabel("Sort characters:"))
        top.addWidget(self.char_sort)
        top.addWidget(self.btn_up)
        top.addWidget(self.btn_down)

        top2 = QHBoxLayout()
        top2.addWidget(QLabel("Group casting:"))
        top2.addWidget(self.group_mode)
        top2.addWidget(self.btn_add_group)
        top2.addStretch(1)
        self.status_label = QLabel()
        top2.addWidget(self.status_label)

        # ---------- table ----------
        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(["Character", "Actor", "Group", "Scenes"])
        hh = self.table.horizontalHeader()
        hh.setSectionResizeMode(self.COL_CHARACTER, QHeaderView.ResizeMode.Stretch)
        hh.setSectionResizeMode(self.COL_ACTOR, QHeaderView.ResizeMode.Stretch)
        hh.setSectionResizeMode(self.COL_GROUP, QHeaderView.ResizeMode.Interactive)
        hh.setSectionResizeMode(self.COL_SCENES, QHeaderView.ResizeMode.ResizeToContents)
        self.table.setColumnWidth(self.COL_GROUP, 160)
        self.table.verticalHeader().setVisible(False)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.itemSelectionChanged.connect(self._on_table_selection)

        self.btn_add_char = QPushButton("Add character...")
        self.btn_rename_char = QPushButton("Rename...")
        self.btn_delete_char = QPushButton("Delete")
        self.btn_add_char.clicked.connect(self._add_character)
        self.btn_rename_char.clicked.connect(self._rename_character)
        self.btn_delete_char.clicked.connect(self._delete_character)

        self.btn_export = QPushButton(L.BUTTON_EXPORT_CAST)
        self.btn_export.setToolTip(L.TIP_EXPORT_CAST)
        self.btn_export.clicked.connect(self._export_csv)

        table_btns = QHBoxLayout()
        table_btns.addWidget(self.btn_add_char)
        table_btns.addWidget(self.btn_rename_char)
        table_btns.addWidget(self.btn_delete_char)
        table_btns.addStretch(1)
        table_btns.addWidget(self.btn_export)

        hint = QLabel("Click a character's name to select its row for Rename / Delete / Move.")
        hint.setStyleSheet("color: palette(mid);")

        table_box = QWidget()
        table_lay = QVBoxLayout(table_box)
        table_lay.setContentsMargins(6, 0, 0, 0)
        table_lay.addWidget(self.table, 1)
        table_lay.addWidget(hint)
        table_lay.addLayout(table_btns)

        # ---------- actors ----------
        self.actor_sort = QComboBox()
        self.actor_sort.addItems(ops.ACTOR_SORT_MODES)
        self.actor_sort.setCurrentText(getattr(self.project, "actor_sort_mode", ops.SORT_AZ))
        self.actor_sort.currentTextChanged.connect(self._on_actor_sort_changed)

        self.actor_list = QListWidget()
        self.actor_list.currentItemChanged.connect(self._on_actor_selected)

        self.btn_add_actor = QPushButton("Add actor...")
        self.btn_edit_actor = QPushButton("Rename...")
        self.btn_delete_actor = QPushButton("Delete")
        self.btn_add_actor.clicked.connect(self._add_actor)
        self.btn_edit_actor.clicked.connect(self._edit_actor)
        self.btn_delete_actor.clicked.connect(self._delete_actor)

        self.detail = QLabel("Select an actor or a character to see where they appear.")
        self.detail.setWordWrap(True)
        self.detail.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
        self.detail.setTextFormat(Qt.TextFormat.RichText)
        self.detail.setMinimumHeight(110)

        actor_head = QHBoxLayout()
        actor_head.addWidget(QLabel("<b>Actors</b>"))
        actor_head.addStretch(1)
        actor_head.addWidget(self.actor_sort)

        actor_btns = QHBoxLayout()
        actor_btns.addWidget(self.btn_add_actor)
        actor_btns.addWidget(self.btn_edit_actor)
        actor_btns.addWidget(self.btn_delete_actor)

        left = QWidget()
        left_lay = QVBoxLayout(left)
        left_lay.setContentsMargins(0, 0, 6, 0)
        left_lay.addLayout(actor_head)
        left_lay.addWidget(self.actor_list, 1)
        left_lay.addLayout(actor_btns)
        left_lay.addWidget(QLabel("<b>Details</b>"))
        left_lay.addWidget(self.detail)

        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.addWidget(left)
        splitter.addWidget(table_box)
        splitter.setStretchFactor(0, 1)
        splitter.setStretchFactor(1, 3)
        splitter.setSizes([300, 900])
        splitter.setChildrenCollapsible(False)

        root = QVBoxLayout(self)
        root.addLayout(top)
        root.addLayout(top2)
        root.addWidget(splitter, 1)

    # -----------------------------------------------------------------
    # Helpers
    # -----------------------------------------------------------------
    def _notify(self):
        if self.on_change:
            self.on_change()

    def _notify_grouping(self):
        if self.on_grouping_change:
            self.on_grouping_change()

    def _mode(self) -> str:
        return self.group_mode.currentData() or "none"

    def _groups(self) -> list[str]:
        return [""] + [LEADS] + list(self.project.group_names or [])

    def _row_character(self, row: int) -> str:
        item = self.table.item(row, self.COL_CHARACTER)
        return item.text() if item else ""

    def _selected_character(self) -> str | None:
        row = self.table.currentRow()
        if row < 0:
            QMessageBox.information(
                self, "No Character Selected", "Click a character's name in the table first."
            )
            return None
        return self._row_character(row)

    # -----------------------------------------------------------------
    # Refresh
    # -----------------------------------------------------------------
    def showEvent(self, event):
        self.refresh()     # characters/scenes may have changed on the Show step
        super().showEvent(event)

    def refresh(self):
        self._populate_actor_list()
        self._populate_table()

    def _populate_actor_list(self):
        keep = None
        cur = self.actor_list.currentItem()
        if cur:
            keep = cur.data(Qt.ItemDataRole.UserRole)
        with QSignalBlocker(self.actor_list):
            self.actor_list.clear()
            for actor in ops.ordered_actors(self.project):
                roles = ops.characters_for_actor(self.project, actor)
                item = QListWidgetItem(f"{actor}   ({len(roles)})" if roles else actor)
                item.setData(Qt.ItemDataRole.UserRole, actor)
                self.actor_list.addItem(item)
                if actor == keep:
                    self.actor_list.setCurrentItem(item)

    def _populate_table(self):
        self._loading = True
        try:
            chars = ops.ordered_characters(self.project)
            counts = Counter(c for s in self.project.scenes for c in s.characters)
            actors = sorted(self.project.actors, key=str.lower)

            self.table.setRowCount(0)
            self.table.setRowCount(len(chars))
            for r, ch in enumerate(chars):
                item = QTableWidgetItem(ch)
                item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
                self.table.setItem(r, self.COL_CHARACTER, item)

                combo = NoScrollComboBox()
                combo.setEditable(True)
                combo.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
                combo.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
                combo.addItem("")
                combo.addItems(actors)
                current = self.project.character_to_actor.get(ch)
                if current:
                    combo.setCurrentText(current)
                combo.activated.connect(lambda _i, c=combo, name=ch: self._commit_actor(c, name))
                combo.lineEdit().editingFinished.connect(
                    lambda c=combo, name=ch: self._commit_actor(c, name)
                )
                self.table.setCellWidget(r, self.COL_ACTOR, combo)

                gcombo = NoScrollComboBox()
                gcombo.addItems(self._groups())
                gcombo.currentTextChanged.connect(
                    lambda text, name=ch: self._on_group_changed(name, text)
                )
                self.table.setCellWidget(r, self.COL_GROUP, gcombo)

                n = counts.get(ch, 0)
                scenes_item = QTableWidgetItem(str(n))
                scenes_item.setFlags(scenes_item.flags() & ~Qt.ItemFlag.ItemIsEditable)
                scenes_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                if n == 0:
                    scenes_item.setToolTip("This character is not in any scene yet.")
                self.table.setItem(r, self.COL_SCENES, scenes_item)

            self.table.setColumnHidden(self.COL_GROUP, self._mode() == "none")
            self._sync_rows()
        finally:
            self._loading = False
        self._apply_filter()
        self._update_move_buttons()

    def _sync_rows(self):
        """Update uncast styling and group combos without rebuilding the table."""
        mode = self._mode()
        was = self._loading
        self._loading = True
        try:
            uncast = 0
            for r in range(self.table.rowCount()):
                ch = self._row_character(r)
                actor = self.project.character_to_actor.get(ch)

                item = self.table.item(r, self.COL_CHARACTER)
                if actor:
                    item.setForeground(QBrush())
                    item.setToolTip("")
                else:
                    uncast += 1
                    item.setForeground(QBrush(UNCAST_COLOR))
                    item.setToolTip("Not cast yet")

                gcombo = self.table.cellWidget(r, self.COL_GROUP)
                if gcombo is None:
                    continue
                with QSignalBlocker(gcombo):
                    if mode == "character":
                        value, enabled = self.project.character_groups.get(ch, ""), True
                        gcombo.setToolTip("")
                    elif mode == "actor":
                        value = self.project.actor_groups.get(actor, "") if actor else ""
                        enabled = bool(actor)
                        gcombo.setToolTip("" if actor else "Cast this character first.")
                    else:
                        value, enabled = "", False
                    gcombo.setEnabled(enabled)
                    gcombo.setCurrentText(value if value in self._groups() else "")

            total = self.table.rowCount()
            self.status_label.setText(
                f"{total} characters, {total - uncast} cast, {uncast} uncast"
            )
        finally:
            self._loading = was

    def _apply_filter(self, *_):
        needle = self.filter.text().strip().casefold()
        only_uncast = self.chk_uncast.isChecked()
        for r in range(self.table.rowCount()):
            ch = self._row_character(r)
            actor = self.project.character_to_actor.get(ch) or ""
            hidden = False
            if needle and needle not in ch.casefold() and needle not in actor.casefold():
                hidden = True
            if only_uncast and actor:
                hidden = True
            self.table.setRowHidden(r, hidden)

    # -----------------------------------------------------------------
    # Casting
    # -----------------------------------------------------------------
    def _commit_actor(self, combo: QComboBox, character: str):
        if self._loading:
            return
        text = combo.currentText().strip()
        previous = self.project.character_to_actor.get(character)
        if (text or None) == previous:
            return   # guards the editable-combo focus quirk (popup would otherwise close)

        created = ops.cast_actor(self.project, character, text)
        self._populate_actor_list()
        if created:
            QTimer.singleShot(0, self._populate_table)   # other dropdowns need the new name
        else:
            self._sync_rows()
            self._apply_filter()
        self._on_table_selection()
        self._notify()

    def _on_group_changed(self, name: str, text: str):
        if self._loading:
            return
        mode = self._mode()
        group = (text or "").strip()
        if mode == "character":
            mapping, key = self.project.character_groups, name
        elif mode == "actor":
            key = self.project.character_to_actor.get(name)
            if not key:
                return
            mapping = self.project.actor_groups
        else:
            return

        if group:
            mapping[key] = group
        else:
            mapping.pop(key, None)

        self._sync_rows()        # other characters of the same actor follow
        self._notify_grouping()

    # -----------------------------------------------------------------
    # Sorting
    # -----------------------------------------------------------------
    def _on_char_sort_changed(self, mode: str):
        self.project.character_sort_mode = mode
        if mode == ops.SORT_CUSTOM:
            ops.sync_custom_order(self.project)
        self._populate_table()
        self._notify_grouping()    # final-output ordering follows character sort

    def _update_move_buttons(self):
        custom = self.char_sort.currentText() == ops.SORT_CUSTOM
        self.btn_up.setEnabled(custom)
        self.btn_down.setEnabled(custom)

    def _move_character(self, delta: int):
        if self.char_sort.currentText() != ops.SORT_CUSTOM:
            return
        row = self.table.currentRow()
        if row < 0:
            return
        name = self._row_character(row)
        order = ops.sync_custom_order(self.project)
        i = order.index(name)
        j = i + delta
        if not (0 <= j < len(order)):
            return
        order[i], order[j] = order[j], order[i]
        self.project.all_character_custom_order = order
        self._populate_table()
        self.table.selectRow(j)
        self._notify_grouping()
        self._notify()

    def _on_actor_sort_changed(self, mode: str):
        self.project.actor_sort_mode = mode
        self._populate_actor_list()

    # -----------------------------------------------------------------
    # Grouping
    # -----------------------------------------------------------------
    def _on_group_mode_changed(self, _idx: int):
        self.project.grouping_mode = self._mode()
        self.table.setColumnHidden(self.COL_GROUP, self._mode() == "none")
        self._sync_rows()
        self._notify_grouping()
        self._notify()

    def _add_group(self):
        name, ok = QInputDialog.getText(self, "Add Group", "Group name:")
        name = (name or "").strip()
        if not ok or not name or name.lower() == LEADS.lower():
            return
        names = self.project.group_names or []
        if name not in names:
            names.append(name)
            self.project.group_names = names
        if self._mode() == "none":
            # Adding a group is pointless with the column hidden - switch it on.
            self.group_mode.setCurrentIndex(self.group_mode.findData("character"))
        self._populate_table()
        self._notify_grouping()

    # -----------------------------------------------------------------
    # Detail panel
    # -----------------------------------------------------------------
    def _on_actor_selected(self, current, _prev):
        if current is None:
            return
        self._show_actor_detail(current.data(Qt.ItemDataRole.UserRole))

    def _on_table_selection(self):
        row = self.table.currentRow()
        if row < 0:
            return
        ch = self._row_character(row)
        actor = self.project.character_to_actor.get(ch)
        if actor:
            self._show_actor_detail(actor)
        else:
            scenes = [s for s in self.project.scenes if ch in s.characters]
            self.detail.setText(
                f"<b>{ch}</b><br>Not cast yet.<br>Appears in {len(scenes)} scene(s)."
            )

    def _show_actor_detail(self, actor: str):
        roles = ops.characters_for_actor(self.project, actor)
        scenes = [
            s for s in self.project.scenes if any(r in s.characters for r in roles)
        ]
        group = self.project.actor_groups.get(actor, "")
        parts = [f"<b>{actor}</b>"]
        parts.append("Plays: " + (", ".join(sorted(roles, key=str.casefold)) if roles else "<i>nobody yet</i>"))
        parts.append(f"In {len(scenes)} of {len(self.project.scenes)} scenes")
        if scenes:
            names = [s.name for s in scenes[:6]]
            more = f" and {len(scenes) - 6} more" if len(scenes) > 6 else ""
            parts.append("First scenes: " + ", ".join(names) + more)
        if group and self._mode() == "actor":
            parts.append(f"Group: {group}")
        self.detail.setText("<br>".join(parts))

    # -----------------------------------------------------------------
    # Actor management
    # -----------------------------------------------------------------
    def _selected_actor(self) -> str | None:
        item = self.actor_list.currentItem()
        if not item:
            QMessageBox.information(self, "No Actor Selected", "Select an actor first.")
            return None
        return item.data(Qt.ItemDataRole.UserRole)

    def _add_actor(self):
        name, ok = QInputDialog.getText(self, "Add Actor", "Actor name:")
        name = (name or "").strip()
        if not ok or not name:
            return
        if name in self.project.actors:
            QMessageBox.information(self, "Add Actor", f"'{name}' already exists.")
            return
        self.project.actors.append(name)
        self.refresh()
        self._notify()

    def _edit_actor(self):
        actor = self._selected_actor()
        if not actor:
            return
        new, ok = QInputDialog.getText(self, "Rename Actor", "Actor name:", text=actor)
        new = (new or "").strip()
        if not ok or not new or new == actor:
            return
        if new in self.project.actors:
            QMessageBox.warning(self, "Actor Exists", f"An actor named '{new}' already exists.")
            return
        ops.rename_actor(self.project, actor, new)
        self.refresh()
        self._notify()

    def _delete_actor(self):
        actor = self._selected_actor()
        if not actor:
            return
        roles = ops.characters_for_actor(self.project, actor)
        msg = f"Delete actor '{actor}'?\n\n"
        if roles:
            msg += (
                "This actor is currently cast as:\n\n"
                + "\n".join(f"  - {c}" for c in sorted(roles))
                + "\n\nThose characters will become uncast."
            )
        else:
            msg += "This actor is not cast as any character."
        reply = QMessageBox.question(
            self, "Delete Actor", msg,
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if reply != QMessageBox.StandardButton.Yes:
            return
        ops.delete_actor(self.project, actor)
        self.refresh()
        self._notify()

    # -----------------------------------------------------------------
    # Character management
    # -----------------------------------------------------------------
    def _add_character(self):
        name, ok = QInputDialog.getText(self, "Add Character", "Character name:")
        name = (name or "").strip()
        if not ok or not name:
            return
        if ops.find_character(self.project, name):
            QMessageBox.information(self, "Add Character", f"'{name}' already exists.")
            return
        ops.add_character(self.project, name)
        self.refresh()
        self._notify()

    def _rename_character(self):
        old = self._selected_character()
        if not old:
            return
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

    def _delete_character(self):
        name = self._selected_character()
        if not name:
            return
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
    def _export_csv(self):
        path, _ = QFileDialog.getSaveFileName(
            self, L.DIALOG_EXPORT_CAST, L.DEFAULT_FILE_CAST, L.CSV_FILTER
        )
        if not path:
            return
        if not path.lower().endswith(".csv"):
            path += ".csv"
        export_character_actor_list(path, self.project)
