"""The advantages block: a combo-box picker plus the chosen advantages.

The chosen advantages live on the shared :class:`~mm_companion.core.character.Character`
and this block is a view over that list. They render across a variable number of
side-by-side panels whose count adapts to the block's width (see
:mod:`mm_companion.ui.sections.column_flow`), so a row is no longer positionally
1:1 with the model — each rendered row keeps a reference back to its backing
``AdvantageSelection`` (``_row_refs``, a
:class:`~mm_companion.ui.sections.row_table.RowIndex`). A sort dropdown reorders the
list (Name / Rank / Type permanently rewrite ``Character.advantages``; Manual leaves
it alone).

A row is **dragged** to a new place and **right-clicked** to remove — the shared
table-block gestures, out of :mod:`mm_companion.ui.sections.row_table`, in place of
the ▲/▼ and "Remove" buttons this block used to carry. Dragging works across the
panels, since they are one ordered list split for display; while a preset sort mode
is in force there is nothing to hand-order and the drag stands down.

Rank limits are enforced here from the rules layer: a ranked advantage's spin box is
capped at its own maximum (:func:`~mm_companion.core.rules.advantage_rank_cap` — the
fixed numbers and Improved Initiative's ``ceil(PL/2)``), and Heroic-type advantages
also draw from a shared per-character budget
(:func:`~mm_companion.core.rules.heroic_advantage_budget`) shown beside the picker.
"""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QBrush, QColor, QKeySequence, QResizeEvent, QShortcut
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QCompleter,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPushButton,
    QSizePolicy,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from mm_companion.core.character import AdvantageSelection, Character
from mm_companion.core.data_loader import Advantage, GameData, ParameterSpec
from mm_companion.core.rules import (
    HEROIC_TYPE,
    advantage_points_spent,
    advantage_rank_cap,
    advantage_uses,
    debilitated_traits,
    granted_advantage_selections,
    heroic_advantage_budget,
    heroic_advantage_ranks,
    heroic_advantage_ranks_free,
    reset_advantage_uses,
)
from mm_companion.ui import theme
from mm_companion.ui.advantage_parameters import parameter_display, parameter_options
from mm_companion.ui.advantage_uses import UsePips, advantage_use_note
from mm_companion.ui.sections.column_flow import ColumnFlowPanels, even_split
from mm_companion.ui.sections.row_table import (
    SHED_HYSTERESIS,
    SORT_MANUAL,
    AutoHeightTable,
    RowIndex,
    RowReorder,
    SortControl,
    install_row_menu,
    move_within,
    remove_contributor,
    wrapping_column_width,
)
from mm_companion.ui.sections.stat_table import CONDITION_TINT
from mm_companion.ui.sections.titled_section import TitledSection
from mm_companion.ui.wheel_guard import guard_wheel
from mm_companion.ui.widgets import make_spin_box, muted_style, no_reentry, tinted_style

RANK_MIN, RANK_MAX = 1, 20

# Sort modes for the chosen-advantages list (UI-only state, not persisted).
# SORT_MANUAL is the shared one — see row_table, which only lets rows be dragged
# while it is in force.
SORT_NAME, SORT_RANK, SORT_TYPE = "name", "rank", "type"

#: This block's drag payload. Its own format, so no other block's rows can land here.
ROW_MIME = "application/x-mm-rows-advantages"

# Rough widths used to decide how many panels fit without clipping a row. The Name
# column sizes to content up to a cap and *wraps* past it, the Type column sizes to
# content, and the Description wraps but still wants a readable minimum. All three
# bounds are theme metrics — a denser preset narrows them — while the paddings below
# stay fixed heuristics.


def picker_combo_min() -> int:
    """Room the picker combo insists on before the controls wrap to their own row."""
    return int(theme.metric("column.advantage.combo"))


def min_desc_width() -> int:
    """Readable minimum for the wrapping Description column."""
    return int(theme.metric("column.advantage.desc"))


def name_max_width() -> int:
    """Widest the Advantage column grows before a long name wraps instead."""
    return int(theme.metric("column.advantage.name-max"))


NAME_PADDING = 24
TYPE_PADDING = 24
FRAME_PADDING = 24

#: The columns. Uses is last and shows only while some advantage on the sheet is a
#: resource spent at the table (Luck, Determination — see ui/advantage_uses.py).
COL_NAME, COL_TYPE, COL_DESCRIPTION, COL_USES = range(4)
HEADERS = ["Advantage", "Type", "Description", "Uses"]


class AdvantagesSection(ColumnFlowPanels, TitledSection):
    """A picker and table of advantages backed by the shared :class:`Character`.

    Emits :attr:`changed` whenever the point build changes, so the sheet can
    recompute spent power points.
    """

    changed = Signal()
    #: A use of an advantage was spent or given back — an edit (undoable, dirties the
    #: sheet) that moves no number on the build, so it is kept off :attr:`changed`.
    edited = Signal()
    #: The history line for that use, answered by the Dice block like a hero point's.
    noteRequested = Signal(str)

    def __init__(self, data: GameData, character: Character, parent: QWidget | None = None) -> None:
        super().__init__(parent)

        self._data = data
        self._character = character
        self._advantages_by_name = {a.name: a for a in data.advantages}

        outer = QVBoxLayout(self)

        # Searchable: the list is long, so typing filters it by any part of the
        # name, and nothing is picked until the player picks something.
        self._advantage_combo = QComboBox()
        self._advantage_combo.setEditable(True)
        self._advantage_combo.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        for advantage in data.advantages:
            label = f"{advantage.name} ({', '.join(advantage.types)})"
            self._advantage_combo.addItem(label, advantage)
            if advantage.description:
                self._advantage_combo.setItemData(
                    self._advantage_combo.count() - 1,
                    advantage.description,
                    Qt.ItemDataRole.ToolTipRole,
                )
        completer = self._advantage_combo.completer()
        completer.setFilterMode(Qt.MatchFlag.MatchContains)
        completer.setCompletionMode(QCompleter.CompletionMode.PopupCompletion)
        completer.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        self._advantage_combo.lineEdit().setPlaceholderText("Search advantages…")
        self._advantage_combo.setCurrentIndex(-1)
        # What the picked advantage does, read before it is added.
        self._advantage_about = QLabel()
        self._advantage_about.setWordWrap(True)
        self._advantage_about.setStyleSheet(muted_style(italic=True))
        self._advantage_about.hide()
        # Let the combo shrink and stretch so it uses whatever width its row has,
        # rather than pinning the row wide to its longest advantage name.
        self._advantage_combo.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self._advantage_combo.setMinimumWidth(0)

        # The subject input for an advantage that needs one (a skill, an attack, a
        # foe type, ...). Its shape is data-driven per advantage (see ParameterSpec):
        # a combo for a "choice" parameter, a line edit for a free-text one. Both are
        # created once and shown/populated per advantage by _sync_parameter.
        self._advantage_param = QComboBox()
        self._advantage_param.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self._advantage_param.setVisible(False)
        self._advantage_param_text = QLineEdit()
        self._advantage_param_text.setVisible(False)
        self._advantage_rank = make_spin_box(RANK_MIN, RANK_MAX, guarded=False)
        self._advantage_add_button = QPushButton("Add")
        self._advantage_add_button.clicked.connect(self._add_advantage)

        # A long subject must never push Add beyond the edge of a narrow panel.
        self._subject = QWidget()
        subject_row = QHBoxLayout(self._subject)
        subject_row.setContentsMargins(0, 0, 0, 0)
        subject_row.addWidget(self._advantage_param)
        subject_row.addWidget(self._advantage_param_text)
        self._subject.hide()
        self._advantage_controls = QWidget()
        controls_row = QHBoxLayout(self._advantage_controls)
        controls_row.setContentsMargins(0, 0, 0, 0)
        for widget in (
            self._advantage_rank,
            self._advantage_add_button,
        ):
            controls_row.addWidget(widget)

        # The picker is one row when there's room and wraps the controls onto a
        # second row when the block is too narrow, so the combo always has space to
        # show the advantage name (see resizeEvent / _apply_picker_mode).
        self._picker_widget = QWidget()
        picker_vbox = QVBoxLayout(self._picker_widget)
        picker_vbox.setContentsMargins(0, 0, 0, 0)
        picker_vbox.setSpacing(4)
        self._picker_row1 = QHBoxLayout()
        self._picker_row1.addWidget(self._advantage_combo, stretch=1)
        self._picker_row2 = QHBoxLayout()
        self._picker_subject = QHBoxLayout()
        picker_vbox.addLayout(self._picker_row1)
        picker_vbox.addLayout(self._picker_subject)
        picker_vbox.addLayout(self._picker_row2)
        picker_vbox.addWidget(self._advantage_about)
        self._picker_narrow: bool | None = None
        self._apply_picker_mode(False)
        outer.addWidget(self._picker_widget)

        # The shared Heroic-advantage budget, refreshed on every change and PL edit.
        self._heroic_label = QLabel()
        self._heroic_label.setWordWrap(True)
        outer.addWidget(self._heroic_label)

        # Sort control (hidden while locked). Hand ordering is the drag on the rows
        # themselves, so there is nothing beside it.
        controls = QHBoxLayout()
        self._sort = SortControl(
            [
                (SORT_MANUAL, "Manual"),
                (SORT_NAME, "Name (A–Z)"),
                (SORT_RANK, "Rank (high→low)"),
                (SORT_TYPE, "Type"),
            ]
        )
        self._sort.sortChanged.connect(self._on_sort_changed)
        # The combo itself, for anything that drives the block by picking a mode.
        self._sort_combo = self._sort.combo
        controls.addWidget(self._sort)
        controls.addStretch()
        # Removing is also on a row's right-click menu and the Delete key; the button
        # is what makes it findable.
        self._remove_button = QPushButton("Remove")
        self._remove_button.setToolTip("Remove the selected advantage (Delete)")
        self._remove_button.clicked.connect(self._remove_selected)
        self._remove_button.setEnabled(False)
        controls.addWidget(self._remove_button)
        outer.addLayout(controls)

        # Chosen advantages fan out across a variable number of side-by-side
        # panels; the count adapts to the block's width (see resizeEvent). Row →
        # model mapping is no longer positional, so each rendered row keeps a
        # reference back to its backing AdvantageSelection.
        self._sort_mode = SORT_MANUAL
        self._locked = False
        self._selected: AdvantageSelection | None = None
        self._syncing_selection = False
        self._row_refs = RowIndex()
        # Power-granted advantage rows, kept apart from _row_refs: they are not the
        # player's list, so nothing may reorder, edit or remove them — but the
        # Debilitated overlay still has to reach them.
        self._granted_refs: list[tuple[AutoHeightTable, int, AdvantageSelection]] = []
        self._granted_signature: tuple = ()
        # One controller for every panel: they are one ordered list split for
        # display, so a row has to be draggable from one into another.
        self._reorder = RowReorder(
            ROW_MIME,
            self._row_refs,
            lambda source, target, before: self.move_advantage(source.key, target.key, before),
            enabled=lambda: not self._locked and self._sort.reorder_enabled(),
        )
        # No stretch under the panels: when this block is stretched taller than its
        # content (sharing a row with the much taller Skills block, say) the extra
        # height goes into the panels' own row spacing. Which is still not "spread
        # between the rows above" — the tables share it out deliberately and evenly,
        # rather than the layout dropping it wherever an item happened to give.
        self._init_flow_panels(outer)
        self._details_below = False
        self._details = QLabel()
        self._details.setTextFormat(Qt.TextFormat.PlainText)
        self._details.setWordWrap(True)
        self._details.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse
            | Qt.TextInteractionFlag.TextSelectableByKeyboard
        )
        self._details.hide()
        outer.addWidget(self._details)

        self._advantage_combo.currentIndexChanged.connect(self._sync_rank_enabled)
        self._sync_rank_enabled()
        guard_wheel(
            self._advantage_combo,
            self._advantage_param,
            self._advantage_rank,
        )

        self._rebuild()
        self.refresh_cost()
        self.refresh_limits()

    def refresh_conditions(self) -> None:
        """Strike through (and redden) any advantage a Debilitated condition has lost.

        Display-only, mirroring the abilities/skills overlay: the row's own point cost is
        untouched — the advantage is just marked non-functional while debilitated. The
        sheet calls this whenever the applied conditions change.
        """

        lost = debilitated_traits(self._character, self._data)
        for table, row, selection in [*self._row_refs, *self._granted_refs]:
            item = table.item(row, 0)
            if item is None:
                continue
            struck = selection.name in lost
            font = item.font()
            font.setStrikeOut(struck)
            item.setFont(font)
            if struck:
                item.setForeground(QBrush(QColor(theme.color(CONDITION_TINT))))
                item.setToolTip(f"Debilitated — {selection.name} is effectively lost")
            else:
                item.setData(Qt.ItemDataRole.ForegroundRole, None)
                # Back to the name, not to nothing: the column is capped and the cell's
                # own tooltip is how a wrapped name is read in one piece.
                item.setToolTip(item.text())

    # -- panel construction / rebuild ---------------------------------------

    def _make_table(self) -> AutoHeightTable:
        # word_wrap: the Description column wraps, so its rows have to be
        # re-measured whenever the panel's width changes.
        table = AutoHeightTable(0, len(HEADERS), word_wrap=True)
        table.setHorizontalHeaderLabels(HEADERS)
        delete = QShortcut(QKeySequence.StandardKey.Delete, table, self._remove_selected)
        delete.setContext(Qt.ShortcutContext.WidgetShortcut)
        table.verticalHeader().setVisible(False)
        table.setWordWrap(True)
        # A block shows all of its content and lets the *page* scroll, and column 0
        # is a fixed width now, so a narrow panel must reflow rather than grow a bar.
        table.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        header = table.horizontalHeader()
        # The Advantage column is *given* a width rather than sized to its content:
        # a row's name carries the player's own typed subject ("Benefit 3 (Wealthy —
        # owns a controlling stake in a mega-corp)"), so ResizeToContents grew it
        # without limit, the stretching Description column paid for it, and the whole
        # block demanded that much room wherever it was put. _name_col_width()
        # instead, past which the name wraps and the row gets taller — see
        # wrapping_column_width. Fixed rather than Interactive: a drag on the handle
        # would be discarded by the next _rebuild, and a control that forgets what it
        # was told is worse than no control.
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Fixed)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(COL_USES, QHeaderView.ResizeMode.ResizeToContents)
        # Shed Type first. The description wraps until there is only room for
        # the name and uses, then the selected row's text goes below the list.
        #
        # The Uses dots never go. They are a play-time control, the block shares a
        # row with Skills by default and so is narrow on any ordinary window, and a
        # Luck that silently lost its dots there is a use nobody can spend. The
        # column is a few dots wide; the Description beside it wraps to pay for it.
        table.set_shed_order([COL_TYPE])
        table.setColumnWidth(0, self._name_column_for(table))
        table.itemSelectionChanged.connect(lambda t=table: self._on_selection_changed(t))
        table.cellClicked.connect(lambda row, _col, t=table: self._show_details(t, row))
        table.cellDoubleClicked.connect(lambda row, _col, t=table: self._edit_row(t, row))
        # A panel built later by _ensure_tables is wired here too, so every panel is
        # both a source of dragged rows and a target for them.
        self._reorder.attach(table)
        install_row_menu(table, remove_contributor(self._remove_label, self._remove_row))
        guard_wheel(table)
        return table

    def reseed(self) -> None:
        """Restate the whole block from the model — the sheet put an earlier state back."""
        self._rebuild()
        self.refresh_cost()
        self.refresh_limits()

    def _granted_entries(self) -> list[tuple[AdvantageSelection, str]]:
        """Advantages a power or item grants, as ``(selection, granting source)`` pairs.

        Not part of ``Character.advantages`` and never written back to it: the power paid
        for these, so they cost no advantage points and draw on no Heroic budget (see
        :func:`~mm_companion.core.rules.granted_advantages`). They are shown all the same
        — an Enhanced Advantage that left no mark on the sheet would read as a power that
        does nothing.

        Built in core (:func:`~mm_companion.core.rules.granted_advantage_selections`) so
        a granted advantage's *subject* — the attack an Enhanced Improved Critical names —
        is unpacked by the layer that keys it, and the row reads exactly as a bought one.
        """

        return list(granted_advantage_selections(self._character, self._data))

    def refresh_granted(self) -> None:
        """Re-render when the powers' granted advantages have changed.

        Wired to the sheet's enhancements signal, which is the same one the abilities and
        resistances enhancement columns listen to — a toggled-off power must drop its
        granted advantage exactly as it drops its Strength boost. Rebuilds only when the
        set actually moved, since a rebuild costs the block its selection.
        """

        signature = tuple((s.name, s.rank, source) for s, source in self._granted_entries())
        if signature == self._granted_signature:
            return
        self._granted_signature = signature
        self._rebuild()

    def _rebuild(self) -> None:
        """Re-render every panel from the ordered advantage list.

        Called on add/remove, on a sort or manual move, and when the panel count
        changes on resize.

        The bought advantages come first and the power-granted ones after, so the list
        the player controls reads as itself and the rest as what the build did to it.
        """

        self._row_refs.clear()
        self._granted_refs.clear()
        granted = self._granted_entries()
        self._granted_signature = tuple((s.name, s.rank, src) for s, src in granted)
        entries = [(selection, "") for selection in self._character.advantages] + granted
        count = self._flow_column_count()
        self._column_count = count
        self._ensure_tables(count)
        # Before the rows, not after: _render_row measures each row's wrapped height
        # straight away, and it can only get that right once the column it wraps
        # inside is at its final width. A panel built earlier may also have been
        # sized for a shorter set of names than the model now holds.
        buckets = even_split([1] * len(entries), count)
        for table, bucket in zip(self._tables, buckets, strict=True):
            table.setColumnWidth(0, self._name_column_for(table))
            table.setRowCount(0)
            for index in bucket:
                self._render_row(table, *entries[index])
            table.set_column_absent(COL_USES, not self._has_uses())
            table.updateGeometry()
        self.refresh_conditions()
        self._restore_selection()
        self._sync_details(refresh=True)

    def _render_row(
        self, table: AutoHeightTable, selection: AdvantageSelection, source: str = ""
    ) -> None:
        """Append one row for *selection*, recording its row → model mapping.

        ``source`` names the power or item that *granted* the advantage, for a row the
        player did not buy. Such a row is muted and not selectable — there is nothing to
        rank, reorder or remove about it, and offering the gesture would only promise an
        edit the block cannot make. It is kept out of ``_row_refs`` (which is what the
        reorder, remove and edit gestures address) and tracked in ``_granted_refs``
        instead, so the Debilitated overlay still reaches it.
        """

        advantage = self._advantages_by_name.get(selection.name)
        text = self._name_text(selection)
        types = ", ".join(advantage.types) if advantage else ""
        description = advantage.description if advantage else ""
        if source:
            description = f"From {source}. {description}".strip()
        row = table.rowCount()
        table.insertRow(row)
        name_item = QTableWidgetItem(text)
        # The column is capped, so a long name wraps — and a *very* long one still
        # wants reading in one piece. The same belt-to-the-braces the skills block's
        # indented rows carry, and refresh_conditions rewrites this tooltip when the
        # row is struck through, which is the more urgent thing to say about it.
        name_item.setToolTip(text if not source else f"{text} — granted by {source}")
        table.setItem(row, 0, name_item)
        table.setItem(row, 1, QTableWidgetItem(types))
        table.setItem(row, 2, QTableWidgetItem(description))
        table.setItem(row, COL_USES, QTableWidgetItem(""))
        total = advantage_uses(self._data, selection)
        if total and not source:
            # Only a bought advantage: a granted one is rebuilt from the power on every
            # refresh and has nowhere to keep a count.
            pips = UsePips(total, selection.used, name=selection.name)
            pips.usedChanged.connect(lambda used, s=selection: self.set_advantage_used(s, used))
            pips.resetRequested.connect(self.reset_advantage_uses)
            host = QWidget()
            line = QHBoxLayout(host)
            pad = int(theme.metric("space.sm"))
            line.setContentsMargins(pad, 0, pad, 0)
            line.addWidget(pips, alignment=Qt.AlignmentFlag.AlignVCenter)
            line.addStretch()
            table.setCellWidget(row, COL_USES, host)
        if source:
            muted = QBrush(QColor(theme.color("text.muted.rich")))
            for column in range(3):
                item = table.item(row, column)
                item.setForeground(muted)
                item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsSelectable)
        table.resizeRowToContents(row)
        if source:
            self._granted_refs.append((table, row, selection))
        else:
            self._row_refs.add(table, row, selection)

    # -- uses spent at the table ---------------------------------------------

    def _has_uses(self) -> bool:
        return any(advantage_uses(self._data, s) for s in self._character.advantages)

    def set_advantage_used(self, selection: AdvantageSelection, used: int) -> None:
        """Spend or give back uses of *selection*, write the history line, and redraw.

        The one funnel for a use, whichever sheet's dots were clicked — the simple
        sheet calls straight in here — so a use can never move without its note.
        """
        if not any(s is selection for s in self._character.advantages):
            return
        total = advantage_uses(self._data, selection)
        used = max(0, min(int(used), total))
        previous = selection.used
        if used == previous:
            return
        selection.used = used
        self.noteRequested.emit(
            advantage_use_note(selection.name, total - used, total, spent=used > previous)
        )
        self._sync_pips()
        self.edited.emit()

    def reset_advantage_uses(self) -> None:
        """Give every use back — a new adventure has begun."""
        names = [s.name for s in self._character.advantages if s.used]
        if not reset_advantage_uses(self._character):
            return
        self.noteRequested.emit(f"new adventure — uses of {', '.join(names)} restored")
        self._sync_pips()
        self.edited.emit()

    def _sync_pips(self) -> None:
        """Bring every row's dots into line with the model without a rebuild."""
        for table, row, selection in self._row_refs:
            host = table.cellWidget(row, COL_USES)
            pips = host.findChild(UsePips) if host is not None else None
            if pips is not None:
                pips.set_state(advantage_uses(self._data, selection), selection.used)

    # -- ordering / sorting --------------------------------------------------

    def _apply_sort(self) -> None:
        """Reorder the model list in place for the current preset sort mode.

        A preset is a *permanent* reorder — it rewrites ``Character.advantages``
        so the new order persists through ``to_dict``. Manual leaves the list
        untouched (it is the source of truth for hand ordering).
        """

        if self._sort_mode == SORT_NAME:
            self._character.advantages.sort(key=lambda s: s.name.lower())
        elif self._sort_mode == SORT_RANK:
            self._character.advantages.sort(key=lambda s: (-s.rank, s.name.lower()))
        elif self._sort_mode == SORT_TYPE:
            self._character.advantages.sort(key=lambda s: (self._type_key(s), s.name.lower()))

    def _type_key(self, selection: AdvantageSelection) -> str:
        advantage = self._advantages_by_name.get(selection.name)
        return ", ".join(advantage.types) if advantage else ""

    def _on_sort_changed(self, mode: str) -> None:
        self._sort_mode = mode
        # Only Manual mode offers hand reordering, which RowReorder asks about at
        # gesture time (see the `enabled` predicate it was built with).
        if mode == SORT_MANUAL:
            return  # nothing to reorder; the current order stands
        self._apply_sort()
        self._rebuild()
        self.changed.emit()  # a preset rewrites the saved order — mark it an edit

    def move_advantage(
        self, source: AdvantageSelection, target: AdvantageSelection, before: bool
    ) -> None:
        """Move *source* so it sits either side of *target* in the model list.

        The seam a dragged row lands on, and the headless-testable one: it takes
        the two model objects rather than a drop position, so a test states what it
        means without synthesising a drag. Mutates ``Character.advantages``, so the
        hand order persists through ``to_dict``.
        """

        advantages = self._character.advantages
        from_index = next((i for i, a in enumerate(advantages) if a is source), None)
        to_index = next((i for i, a in enumerate(advantages) if a is target), None)
        if from_index is None or to_index is None or source is target:
            return
        move_within(advantages, from_index, to_index if before else to_index + 1)
        self._rebuild()
        self.changed.emit()

    # -- selection tracking across panels ------------------------------------

    def _on_selection_changed(self, table: AutoHeightTable) -> None:
        if self._syncing_selection:
            return
        rows = {index.row() for index in table.selectedIndexes()}
        if not rows:
            return
        row = next(iter(rows))
        self._selected = self._selection_at(table, row)
        self._show_details(table, row)
        self._remove_button.setEnabled(self._selected is not None)
        # Only one row highlights at a time, so clear the sibling panels.
        self._syncing_selection = True
        for other in self._tables:
            if other is not table:
                other.clearSelection()
        self._syncing_selection = False

    def _selection_at(self, table: AutoHeightTable, row: int) -> AdvantageSelection | None:
        key = self._row_refs.key_at(table, row)
        return key if isinstance(key, AdvantageSelection) else None

    def _restore_selection(self) -> None:
        """Re-highlight the tracked advantage after a rebuild moved its row."""

        if self._selected is None:
            return
        entry = self._row_refs.find(self._selected)
        if entry is None:
            self._selected = None
            self._remove_button.setEnabled(False)
            return
        self._syncing_selection = True
        entry.table.selectRow(entry.row)
        self._syncing_selection = False

    # -- responsive panel count ---------------------------------------------

    def _flow_item_count(self) -> int:
        return len(self._character.advantages)

    def _name_text(self, selection: AdvantageSelection) -> str:
        """What the Advantage column reads for *selection*.

        The one place it is built, because it is both rendered
        (:meth:`_render_row`) and measured (:meth:`_name_col_width`), and a column
        sized for a different string than the one drawn in it is how a name gets
        clipped.
        """

        advantage = self._advantages_by_name.get(selection.name)
        ranked = bool(advantage and advantage.ranked)
        text = f"{selection.name} {selection.rank}" if ranked else selection.name
        subject = self._parameter_display(selection)
        return f"{text} ({subject})" if subject else text

    def _name_col_width(self) -> int:
        """The Advantage column's width: its content, capped, wrapping past that.

        Floored at the header's own caption so "Advantage" itself never clips.
        """

        fm = self.fontMetrics()
        return wrapping_column_width(
            fm,
            (
                self._name_text(selection)
                for selection in (
                    *self._character.advantages,
                    *(s for s, _source in self._granted_entries()),
                )
            ),
            padding=NAME_PADDING,
            cap=name_max_width(),
            floor=fm.horizontalAdvance("Advantage") + NAME_PADDING,
        )

    def _name_column_for(self, table: AutoHeightTable) -> int:
        """How wide the Advantage column is *in this panel*, which is not always
        how wide it would like to be.

        Column 0 is ``Fixed`` at a width measured from the names (see
        :meth:`_name_col_width`), and in a panel narrower than the block reads well
        at that is the whole panel: the stretching Description column was left with
        the remainder and broke one word to a line. So the name gives way once there
        is not room for both — it wraps, which is what its cap is for — and the
        description keeps at least its own header's worth.

        The clamp is continuous in the panel's width, which is not the same as being
        safe: narrowing this column shortens the wrapped rows, which shortens the
        block, which takes the block's own scrollbar away, which *widens* the panel
        by the bar's own extent and starts again. Measured going round at exactly
        twelve pixels a turn, forever. So the resize path applies a dead-band wider
        than a scrollbar (:meth:`_sync_name_columns`) — the same guard, for the same
        reason, as a table's shed order carries.
        """
        wanted = self._name_col_width()
        room = table.viewport().width() or table.width()
        if room <= 0:
            return wanted
        keep = self.fontMetrics().horizontalAdvance("Description") + NAME_PADDING
        return max(min(wanted, room - keep), 0) or wanted

    def _min_col_width(self) -> int:
        """Narrowest a panel may get before a row would clip.

        The Name column's capped share (a long name wraps rather than widening the
        panel), plus the widest Type text actually present, plus a readable
        Description minimum.
        """

        fm = self.fontMetrics()
        type_width = 0
        for selection in self._character.advantages:
            advantage = self._advantages_by_name.get(selection.name)
            types = ", ".join(advantage.types) if advantage else ""
            type_width = max(type_width, fm.horizontalAdvance(types))
        return (
            self._name_col_width()
            + type_width
            + TYPE_PADDING
            + min_desc_width()
            + self._uses_col_width()
            + FRAME_PADDING
        )

    def _uses_col_width(self) -> int:
        """The Uses column at its widest row, or nothing while no advantage has uses."""
        most = max((advantage_uses(self._data, s) for s in self._character.advantages), default=0)
        if not most:
            return 0
        dots = most * int(theme.metric("column.use-pip"))
        gaps = (most - 1) * int(theme.metric("space.xs"))
        caption = self.fontMetrics().horizontalAdvance(HEADERS[COL_USES])
        return max(dots + gaps + 2 * int(theme.metric("space.sm")), caption) + TYPE_PADDING

    def _panel_floor_width(self) -> int:
        """Only the name and use pips need to fit side by side."""
        fm = self.fontMetrics()
        captions = fm.horizontalAdvance("Advantage")
        uses = fm.horizontalAdvance(HEADERS[COL_USES]) + TYPE_PADDING if self._has_uses() else 0
        return captions + NAME_PADDING + FRAME_PADDING + uses

    def _show_details(self, table: AutoHeightTable, row: int) -> None:
        if not self._details_below:
            return
        name = table.item(row, COL_NAME)
        description = table.item(row, COL_DESCRIPTION)
        if name and description:
            self._details.setText(f"{name.text()}\n{description.text()}".strip())

    @no_reentry
    def _sync_details(self, *, refresh: bool = False) -> None:
        threshold = self._panel_floor_width() + min_desc_width()
        # A spare sheet loaded before its first show still has placeholder
        # geometry. Keep its current mode until Qt assigns the real viewport.
        narrow = self._details_below
        if self.isVisible() or not refresh:
            narrow = self._column_count == 1 and self._available_width() < (
                threshold + (SHED_HYSTERESIS if self._details_below else 0)
            )
        if not refresh and narrow == self._details_below:
            return
        self._details_below = narrow
        self._remove_button.setVisible(not narrow and not self._locked)
        self._details.setVisible(narrow and any(t.rowCount() for t in self._tables))
        for table in self._tables:
            if table.isColumnHidden(COL_DESCRIPTION) != narrow:
                table.set_column_absent(COL_DESCRIPTION, narrow)
                table.set_column_absent(COL_TYPE, narrow)
                mode = QHeaderView.ResizeMode
                table.horizontalHeader().setSectionResizeMode(
                    COL_NAME, mode.Stretch if narrow else mode.Fixed
                )
                if not narrow:
                    table.setColumnWidth(COL_NAME, self._name_column_for(table))
                table.remeasure_wrapped_rows()
        if narrow:
            entry = self._row_refs.find(self._selected)
            if entry:
                self._show_details(entry.table, entry.row)
            else:
                self._details.setText("Select an advantage to read its description.")

    def _apply_picker_mode(self, narrow: bool) -> None:
        """Stack the picker, optional subject and rank controls when squeezed.

        Search gets a full line in the narrow layout. A parameter, when
        present, goes between search and the row of buttons.
        """
        if narrow == self._picker_narrow:
            return
        self._picker_narrow = narrow
        self._picker_row1.removeWidget(self._subject)
        self._picker_subject.removeWidget(self._subject)
        self._picker_row1.removeWidget(self._advantage_controls)
        while self._picker_row2.count():
            self._picker_row2.takeAt(0)
        if narrow:
            self._picker_subject.addWidget(self._subject)
            self._picker_row2.addStretch(1)
            self._picker_row2.addWidget(self._advantage_controls)
        else:
            self._picker_row1.addWidget(self._subject, stretch=1)
            self._picker_row1.addWidget(self._advantage_controls)

    def _picker_prefers_narrow(self) -> bool:
        """Whether the combo would be squeezed below :func:`picker_combo_min` on one row."""
        needed = picker_combo_min() * (1 if self._subject.isHidden() else 2)
        needed += self._advantage_controls.sizeHint().width() + self._picker_row1.spacing()
        return self._available_width() < needed + (SHED_HYSTERESIS if self._picker_narrow else 0)

    def showEvent(self, event) -> None:  # noqa: N802 - Qt override
        super().showEvent(event)
        self._sync_details()

    @no_reentry
    def resizeEvent(self, event: QResizeEvent) -> None:  # noqa: N802 - Qt override
        super().resizeEvent(event)
        self._apply_picker_mode(self._picker_prefers_narrow())
        if not self._sync_column_count():
            self._sync_details()
            # Only when the panel *count* held: a rebuild sets these itself, and
            # setting them twice would re-measure every wrapped row for nothing.
            self._sync_name_columns()

    def _sync_name_columns(self) -> None:
        """Re-apply the Advantage column's width to each panel at this size.

        The width is clamped to the panel (:meth:`_name_column_for`), so unlike the
        rest of the table it has to be restated whenever the panel changes width and
        not only when the number of panels changes.

        Past a **dead-band**, and it is load-bearing rather than an optimisation:
        every write here re-measures the wrapped rows, which changes the block's
        height, which brings the block's scrollbar out or takes it away, which moves
        the panel's width by the bar's extent and asks again. The band is the shared
        one, which is at least a scrollbar wide for exactly this reason.
        """
        if self._details_below:
            return
        for table in self._tables:
            wanted = self._name_column_for(table)
            if abs(table.columnWidth(0) - wanted) > SHED_HYSTERESIS:
                table.setColumnWidth(0, wanted)

    def _rank_ceiling(self, advantage: Advantage) -> int:
        """The highest rank the picker may offer for *advantage* right now.

        Its own cap (:func:`advantage_rank_cap`, falling back to ``RANK_MAX`` when
        uncapped), further limited for a Heroic advantage by the ranks still free in
        the shared budget — but never below ``RANK_MIN`` so the control stays usable
        (an over-budget add is refused in :meth:`_add_advantage`).
        """

        cap = advantage_rank_cap(advantage, self._character.power_level)
        ceiling = RANK_MAX if cap is None else cap
        if HEROIC_TYPE in advantage.types:
            remaining = heroic_advantage_ranks_free(self._character, self._data)
            ceiling = min(ceiling, max(RANK_MIN, remaining))
        return ceiling

    def _sync_rank_enabled(self) -> None:
        advantage = self._advantage_combo.currentData()
        ranked = bool(advantage and advantage.ranked)
        self._advantage_rank.setEnabled(ranked)
        self._advantage_add_button.setEnabled(advantage is not None)
        about = advantage.description if advantage is not None else ""
        self._advantage_about.setText(about)
        self._advantage_about.setVisible(bool(about) and not self._locked)
        self._sync_parameter(advantage)
        if advantage is None:
            return
        if ranked:
            self._advantage_rank.setMaximum(self._rank_ceiling(advantage))
        else:
            self._advantage_rank.setMaximum(RANK_MAX)
            self._advantage_rank.setValue(RANK_MIN)

    def _sync_parameter(self, advantage: Advantage | None) -> None:
        """Show and populate the subject input for the picker's current advantage.

        Data-driven from the advantage's :class:`ParameterSpec`: a ``"choice"`` shows
        the combo (populated from the spec's options), a ``"text"`` shows the line
        edit, and an advantage that takes no subject hides both. No-op while locked —
        :meth:`set_locked` owns visibility then.
        """

        if self._locked:
            return
        spec = advantage.parameter if advantage else None
        self._subject.setVisible(spec is not None)
        self._apply_picker_mode(self._picker_prefers_narrow())
        if spec is None:
            self._advantage_param.setVisible(False)
            self._advantage_param_text.setVisible(False)
            return
        if spec.kind == "choice":
            self._populate_choice_combo(self._advantage_param, spec)
            self._advantage_param.setVisible(True)
            self._advantage_param_text.setVisible(False)
        else:
            self._advantage_param_text.setPlaceholderText(spec.label)
            self._advantage_param_text.setVisible(True)
            self._advantage_param.setVisible(False)

    def _parameter_options(self, spec: ParameterSpec) -> list[tuple[str, str]]:
        """This block's view of :func:`~mm_companion.ui.advantage_parameters.parameter_options`.

        Shared with the Power Constructor's trait picker, so an Enhanced Trait granting
        Skill Mastery offers the same skills the block does when it is bought.
        """

        return parameter_options(spec, self._data, self._character)

    def _populate_choice_combo(self, combo: QComboBox, spec: ParameterSpec) -> None:
        combo.clear()
        for value, label in self._parameter_options(spec):
            combo.addItem(label, value)

    def _read_parameter_value(
        self, spec: ParameterSpec, combo: QComboBox | None, line: QLineEdit | None
    ) -> str:
        """The chosen subject from whichever widget the spec uses (``""`` if none)."""

        if spec.kind == "choice" and combo is not None:
            data = combo.currentData()
            return data if data is not None else ""
        if line is not None:
            return line.text().strip()
        return ""

    def _apply_parameter_value(
        self, spec: ParameterSpec, combo: QComboBox | None, line: QLineEdit | None, value: str
    ) -> None:
        """Preselect *value* in the spec's widget (for the edit dialog's initial state)."""

        if spec.kind == "choice" and combo is not None:
            index = combo.findData(value)
            combo.setCurrentIndex(index if index >= 0 else 0)
        elif line is not None:
            line.setText(value)

    def _parameter_display(self, selection: AdvantageSelection) -> str:
        """The subject as shown in a row — an ability key resolves to its name."""

        advantage = self._advantages_by_name.get(selection.name)
        spec = advantage.parameter if advantage else None
        return parameter_display(spec, selection.parameter, self._data)

    def refresh_power_options(self) -> None:
        """Re-populate the picker combo when it lists the character's powers.

        Subscribed to the powers block's change topic so a newly built (or removed)
        power shows up in a ``optionsFrom: "powers"`` advantage's dropdown. A no-op
        for any other advantage or while locked.
        """

        if self._locked:
            return
        advantage = self._advantage_combo.currentData()
        spec = advantage.parameter if advantage else None
        if spec is None or spec.kind != "choice" or spec.options_from != "powers":
            return
        current = self._advantage_param.currentData()
        self._populate_choice_combo(self._advantage_param, spec)
        index = self._advantage_param.findData(current)
        if index >= 0:
            self._advantage_param.setCurrentIndex(index)

    def _edit_row(self, table: AutoHeightTable, row: int) -> None:
        """Open the edit dialog for the double-clicked row's advantage."""

        selection = self._selection_at(table, row)
        if selection is not None:
            self._edit_advantage(selection)

    def _edit_advantage(self, selection: AdvantageSelection) -> None:
        """Edit an existing advantage's rank and/or subject in place via a small dialog.

        Reuses the same parameter widgets as the picker (built fresh for the dialog).
        Disabled while locked. On accept, writes back to the ``AdvantageSelection`` and
        refreshes the panels, cost, and limits.
        """

        if self._locked:
            return
        advantage = self._advantages_by_name.get(selection.name)
        if advantage is None:
            return
        spec = advantage.parameter

        dialog = QDialog(self)
        dialog.setWindowTitle(f"Edit {selection.name}")
        form = QFormLayout(dialog)

        rank_spin = None
        if advantage.ranked:
            ceiling = max(self._rank_ceiling(advantage), selection.rank)
            rank_spin = make_spin_box(RANK_MIN, ceiling, guarded=False)
            rank_spin.setValue(selection.rank)
            form.addRow("Rank", rank_spin)

        param_combo: QComboBox | None = None
        param_line: QLineEdit | None = None
        if spec is not None:
            if spec.kind == "choice":
                param_combo = QComboBox()
                guard_wheel(param_combo)
                self._populate_choice_combo(param_combo, spec)
                self._apply_parameter_value(spec, param_combo, None, selection.parameter)
                form.addRow(spec.label or "Subject", param_combo)
            else:
                param_line = QLineEdit(selection.parameter)
                form.addRow(spec.label or "Subject", param_line)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        form.addRow(buttons)

        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        if rank_spin is not None:
            selection.rank = rank_spin.value()
        if spec is not None:
            selection.parameter = self._read_parameter_value(spec, param_combo, param_line)
        self._rebuild()
        self.refresh_cost()
        self.refresh_limits()
        self.changed.emit()

    def _add_advantage(self) -> None:
        advantage = self._advantage_combo.currentData()
        if advantage is None:
            return
        rank = self._advantage_rank.value() if advantage.ranked else 1
        spec = advantage.parameter
        parameter = (
            self._read_parameter_value(spec, self._advantage_param, self._advantage_param_text)
            if spec is not None
            else ""
        )
        # Enforce the shared Heroic-advantage budget as a hard limit on the add.
        if HEROIC_TYPE in advantage.types and rank > heroic_advantage_ranks_free(
            self._character, self._data
        ):
            spent = heroic_advantage_ranks(self._character, self._data)
            self._show_heroic_budget(
                spent, heroic_advantage_budget(self._character.power_level), blocked=True
            )
            return
        self._character.advantages.append(AdvantageSelection(advantage.name, rank, parameter))
        self._rebuild()
        self.refresh_cost()
        self.refresh_limits()
        # Back to an empty search, ready for the next one.
        self._advantage_combo.setCurrentIndex(-1)
        self._advantage_combo.clearEditText()
        self._sync_rank_enabled()
        self.changed.emit()

    def _remove_selected(self) -> None:
        """Remove the highlighted row's advantage (the Remove button, the Delete key)."""
        if self._locked or self._selected is None:
            return
        self.remove_advantage(self._selected)

    def _remove_label(self, table: AutoHeightTable, row: int) -> str | None:
        """How the row menu words its Remove entry — ``None`` while locked."""

        if self._locked:
            return None
        selection = self._selection_at(table, row)
        return None if selection is None else f"Remove {selection.name}"

    def _remove_row(self, table: AutoHeightTable, row: int) -> None:
        selection = self._selection_at(table, row)
        if selection is not None:
            self.remove_advantage(selection)

    def remove_advantage(self, selection: AdvantageSelection) -> None:
        """Take *selection* off the character. The seam the row menu lands on.

        By identity, not by name: the same advantage can be bought twice (two
        Benefits, two Equipment ranks), and the row that was right-clicked means
        that one.
        """

        remaining = [a for a in self._character.advantages if a is not selection]
        if len(remaining) == len(self._character.advantages):
            return
        self._character.advantages = remaining
        if self._selected is selection:
            self._selected = None
            self._remove_button.setEnabled(False)
        self._rebuild()
        self.refresh_cost()
        self.refresh_limits()
        self._sync_rank_enabled()
        self.changed.emit()

    def refresh_cost(self) -> None:
        """Re-title the block with its current PP subtotal (also driven by a homebrew
        cost-rate change, via ``cost-rates-changed``)."""
        self.set_priced_title("Advantages", advantage_points_spent(self._character, self._data))

    def refresh_limits(self) -> None:
        """Recompute the Heroic-advantage budget display and the rank ceiling.

        Called after any advantage change and when the Power Level changes (the
        budget is ``floor(PL/2)``), so the label and the picker's rank cap stay in
        step with the current build.
        """

        used = heroic_advantage_ranks(self._character, self._data)
        budget = heroic_advantage_budget(self._character.power_level)
        self._show_heroic_budget(used, budget, blocked=used > budget)
        self._sync_rank_enabled()

    def _show_heroic_budget(self, used: int, budget: int, *, blocked: bool) -> None:
        """Render the Heroic-advantage budget label, tinting it red when at/over cap."""

        suffix = "  — budget reached" if blocked else ""
        self._heroic_label.setText(f"Heroic advantages: {used} / {budget}{suffix}")
        self._heroic_label.setStyleSheet(
            tinted_style(CONDITION_TINT, bold=False) if blocked else ""
        )

    def set_locked(self, locked: bool) -> None:
        """Hide the advantage picker and the sort control while locked.

        The panels are already read-only (double-click editing is gated), and the
        two row gestures ask ``_locked`` themselves: the drag through the predicate
        :class:`RowReorder` was built with, the Remove entry through
        :meth:`_remove_label`, which words nothing while locked.
        """
        self._locked = locked
        for widget in (
            self._advantage_combo,
            self._advantage_rank,
            self._advantage_add_button,
            self._sort,
            self._remove_button,
        ):
            widget.setVisible(not locked)
        if locked:
            self._subject.hide()
            self._advantage_param.setVisible(False)
            self._advantage_param_text.setVisible(False)
            self._advantage_about.setVisible(False)
        else:
            # Restore the right subject input for the current advantage.
            self._sync_parameter(self._advantage_combo.currentData())
            self._advantage_about.setVisible(bool(self._advantage_about.text()))
        self._sync_details(refresh=True)
