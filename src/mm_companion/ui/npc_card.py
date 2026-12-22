"""One NPC, as a card on the GM's window.

Unlike a :class:`~mm_companion.ui.player_card.PlayerCard` — which shows a *remote*
player's live sheet and can only *ask* their app to change it — an NPC is the
GM's own, held locally as an ordinary :class:`~mm_companion.core.character.Character`
saved in the workspace ``gm_characters/`` dir. So this card acts on the model
directly: conditions apply straight onto it (persisted like any sheet edit), the
damage ladder lands on it, and the whole thing can be copied. The card is keyed
by its file name, which is the stable identity a session's cast
(:attr:`~mm_companion.core.session.model.SessionState.npc_paths`) records.

**This card is a cast list, not a turn order.** It carries no initiative and no
👁, and it does not sort itself: a creature reaches the shared board by being
dragged onto the **Scene**, its place in the order is read and set on its scene
card, and its initiative belongs to the window that owns the number. Both used to
be here, which meant a GM read one turn order off two boards and watched the cast
re-arrange itself under their hands every time a mook rolled.

The card body's press-drag reorders it in the GM's own arrangement of the cast, or
seats it on the Scene — a real :class:`~PySide6.QtGui.QDrag`, which scrolls the page
under it (:class:`~mm_companion.ui.card_chips.DragAutoScroll`); the **portrait** is
what opens its sheet (see :mod:`~mm_companion.ui.card_summary`).

**One shape, two sizes.** Top to bottom, in both states: a header (the picture, the
name, the Power Level, the controls), the **pinned tiles**, the conditions, and the
damage row. Collapsing shrinks the picture to a thumbnail and folds the labelled
buttons into icons beside the caret — it never moves anything else, so a GM's eye
finds the same number in the same place on a shut card and an open one. The picture
is the creature's own in both (a collapsed card used to show a "?" in its place).

The pins are a **grid of tiles** under the header, not a strip down the card's
side (:meth:`~mm_companion.ui.pin_panel.PinPanel._build_grid`). The strip was capped
at four chips on a collapsed card and scrolled the rest out of sight, which made the
default six unreadable on exactly the card a GM collapses for a fight; tiles show all
of them in two rows. Which tiles roll and which are only read is the pin's own
answer — a Defense or an effect rank is read, never thrown.

A card's **width is not its own**. It reports what its contents need
(:meth:`NPCCard.body_width_hint`, :meth:`NPCCard.pin_width_hint`) and the window
gives every card in the grid the widest of those, so the cards line up in columns of
a wrapping flow and the tiles line up across cards.

**Right-click means "take that away"** wherever it lands on this card: on a
condition chip it sheds the condition, and on the card itself it offers to remove
or delete the NPC. The chip consumes the event, so the general answer never fires
over the specific one. A condition that is *rolled* off carries a 🎲 on its chip
(:meth:`~mm_companion.ui.card_chips._ConditionChip.arm_recovery`): the GM throws the
creature's recovery check and a success takes the condition away.
"""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QMenu,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from mm_companion.core import library
from mm_companion.core.character import Character
from mm_companion.core.data_loader import Condition, GameData
from mm_companion.core.library import CharacterSummary
from mm_companion.core.rules import (
    DEFEAT_NONE,
    MinionRules,
    area_capable_builds,
    character_defeat_state,
    condition_check_hint,
    condition_check_offered,
    power_area_uses,
)
from mm_companion.ui import theme
from mm_companion.ui.attack_targets import add_target_actions
from mm_companion.ui.card_chips import _ConditionChip, clear_temporary_button, start_card_drag
from mm_companion.ui.card_summary import PortraitButton, character_summary_html
from mm_companion.ui.control_icons import IconButton
from mm_companion.ui.damage_row import DamageRow
from mm_companion.ui.defeat_look import apply_defeat_look, defeated_pixmap
from mm_companion.ui.flow_layout import FlowContainer, FlowLayout
from mm_companion.ui.pin_panel import PinPanel
from mm_companion.ui.sections.conditions import (
    build_condition_menu,
    condition_display_name,
    condition_tone_token,
    condition_tooltip,
)
from mm_companion.ui.widgets import discard_widget, help_markup, muted_style

#: How far the pointer must move with the button down to count as a drag rather
#: than a click, in pixels.
DRAG_THRESHOLD = 8
#: How many pinned tiles a card's width is measured to hold side by side. Three,
#: because the shipped six then read as two even rows — the defences over what it
#: hits with — and a card three tiles wide is about what the damage row needs anyway.
TILE_COLUMNS = 3
#: What the collapse toggle reads: the caret points the way the card will go.
EXPANDED_GLYPH = "▾"
COLLAPSED_GLYPH = "▸"
#: How this card names itself in a drag. The kind matters: a file name and a
#: player id are not distinguishable by looking at them, so the drop target
#: would not know which roster a bare one came from.
SCENE_KIND = "npc"
#: The minion toggle's caption, and what the Power Level line adds for one.
MINION_CAPTION = "Minion"
MINION_MARK = "minion"
#: What the Power Level line adds for a creature the GM tagged as summoned.
SUMMONED_MARK = "summoned"
SUMMONED_HINT = (
    "**Summoned:** a creature called up by a power, an advantage or a spell. Just a tag for now: "
    "the table sees it on the Scene."
)
MINION_HINT = (
    "**Minion:** a minor character (thugs, bystanders, a horde).\n- A failed save is its worst "
    "outcome.\n- Its natural 20 is not a critical hit.\n- Heroes may take 10 against it.\n\nWhich "
    "of these apply is set per session: Settings ▸ Session settings."
)


def _small_button(text: str = "") -> QToolButton:
    """A square tool button the size of one damage button.

    Left to itself a ``QToolButton`` claims some forty pixels for a single glyph,
    and four of those across a narrow card leave the name a stub. Sized to
    ``gm.damage-button`` so every small control on a GM card is the same square,
    with the glyph's size on the font — never in a stylesheet, which would outrank
    it.
    """
    button = QToolButton()
    button.setText(text)
    button.setAutoRaise(True)
    button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
    side = int(theme.metric("gm.damage-button"))
    button.setFixedSize(side, side)
    font = button.font()
    font.setPointSizeF(theme.font_size("size.terms"))
    button.setFont(font)
    return button


class NPCCard(QFrame):
    """A GM's NPC: portrait, name, Power Level, pinned numbers — acted on locally."""

    #: The NPC's file name — the GM asked to open its sheet.
    openRequested = Signal(str)
    #: The NPC's file name — take it out of this session (the file stays).
    removeRequested = Signal(str)
    #: The NPC's file name — delete the file for good.
    deleteRequested = Signal(str)
    #: ``(file_name, condition_id, parameter, amount)`` — put this condition on the
    #: NPC. The parameter and the amount ride as ``object`` (each may be ``None``).
    applyConditionRequested = Signal(str, str, object, object)
    #: The NPC's file name — take every temporary condition off it.
    clearTemporaryRequested = Signal(str)
    #: ``(file_name, condition_id, parameter)`` — take it off again.
    removeConditionRequested = Signal(str, str, object)
    #: ``(file_name, condition_id, parameter)`` — roll this condition's recovery check.
    recoveryRequested = Signal(str, str, object)
    #: ``(file name, on)`` — the GM asked, from the card's own menu, to put this
    #: creature on the shared board or take it off.
    sceneToggled = Signal(str, bool)
    #: The NPC's file name — duplicate it into a new NPC (Goon → Goon-2).
    copyRequested = Signal(str)
    #: ``(file_name, refs)`` — this card's pinned parameters changed.
    pinsChanged = Signal(str, object)
    #: A ``RollSpec`` — the GM clicked a pinned tile and wants it in the roller.
    loadRequested = Signal(object)
    #: The same, double-clicked — throw it.
    rollRequested = Signal(object)
    #: The NPC's file name — the GM asked to pin something to this card.
    pinPickerRequested = Signal(str)
    #: ``(file_name, collapsed)`` — the GM shrank or reopened this card. Emitted only
    #: for a click on the caret; :meth:`set_collapsed` is silent, being a *load*.
    collapsedChanged = Signal(str, bool)
    #: ``(file_name, step_index)`` — a rung of the damage ladder was clicked. The
    #: index, not the conditions: what a degree of failure *means* is the rules
    #: layer's answer, and it depends on what the creature already carries.
    damageRequested = Signal(str, int)
    #: ``(file_name, area key)`` — use that power (that area effect of it) on an area.
    areaRequested = Signal(str, str)
    #: The NPC's file name — this creature impresses somebody.
    impressRequested = Signal(str)
    #: ``(file_name, minion)`` — the GM made this creature a minion, or a full NPC again.
    minionToggled = Signal(str, bool)
    #: ``(file_name, summoned)`` — the GM tagged this creature as summoned, or untagged it.
    summonedToggled = Signal(str, bool)
    #: The NPC's file name — take it out of its group (a row's menu only).
    leaveGroupRequested = Signal(str)
    #: The creature went down, died, or got up (``rules.defeat_state``'s answer).
    defeatChanged = Signal(str)
    #: ``(file_name, (RollSpec, SceneTarget))`` — a pinned attack tile's right-click
    #: aimed it at someone on the Scene (``ui/attack_targets.py``).
    attackRequested = Signal(str, object)

    def __init__(
        self,
        character: Character,
        summary: CharacterSummary,
        data: GameData,
        parent: QWidget | None = None,
        *,
        collapsed: bool = False,
        row: bool = False,
    ) -> None:
        super().__init__(parent)
        #: A **row** of a group card (``ui/npc_group.py``): the same creature, the same
        #: controls and signals, laid out along one line that wraps — picture and name,
        #: then the damage row, then the pinned tiles — and never expanded, since a
        #: squad is what a GM collapses cards for. Its frame is the group's.
        self.row = row
        if row:
            collapsed = True
        self.setFrameShape(QFrame.Shape.NoFrame if row else QFrame.Shape.StyledPanel)

        self._data = data
        self._character = character
        self._summary = summary
        self._conditions_by_id: dict[str, Condition] = {c.id: c for c in data.conditions}
        #: The file name, this card's stable identity across a refresh.
        self.name_key = summary.path.name if summary.path is not None else ""
        #: Where a left-button press landed, to tell a drag from a click.
        self._press_pos = None
        #: Whether this creature is on the shared board. Not drawn — the card has
        #: no 👁 — but the right-click menu is a different question in each state.
        self._in_scene = False
        self._collapsed = collapsed
        #: Out of the fight or not (see :meth:`_refresh_defeat`), and the picture as
        #: loaded, kept so a creature that gets up again shows it in colour.
        self._defeat = DEFEAT_NONE
        self._portrait_pixmap: QPixmap | None = None

        layout = QVBoxLayout(self)
        margins = theme.box("card.margins")
        layout.setContentsMargins(*margins)
        layout.setSpacing(int(theme.metric("space.xs")))
        spacing = int(theme.metric("space.sm"))

        # -- the header: picture | who it is and its buttons | caret ------------
        header = QHBoxLayout()
        header.setContentsMargins(0, 0, 0, 0)
        header.setSpacing(spacing)

        # Two pictures for the two sizes, exactly one showing, both the creature's
        # own image. Either opens the sheet — it is the only thing on the card that
        # does, so a press anywhere else is free to start a drag.
        self._thumb = PortraitButton(size=int(theme.metric("gm.thumb")), placeholder="?")
        self._thumb.clicked.connect(lambda: self.openRequested.emit(self.name_key))
        header.addWidget(self._thumb, alignment=Qt.AlignmentFlag.AlignTop)
        self._portrait = PortraitButton(size=int(theme.metric("gm.portrait")))
        self._portrait.clicked.connect(lambda: self.openRequested.emit(self.name_key))
        header.addWidget(self._portrait, alignment=Qt.AlignmentFlag.AlignTop)

        info = QVBoxLayout()
        info.setContentsMargins(0, 0, 0, 0)
        info.setSpacing(0)
        name_row = QHBoxLayout()
        name_row.setContentsMargins(0, 0, 0, 0)
        name_row.setSpacing(int(theme.metric("space.xs")))
        # The name has the top row to itself, bar the caret, and **wraps** in both
        # states rather than eliding: a creature called "Mechanised Siege Golem" read
        # as "Mechanised Sieg…" on a collapsed card, where the icons used to share its
        # row. A long name costs the header a line; a cropped one costs the GM the name.
        self._name_label = QLabel(summary.name)
        self._name_label.setWordWrap(True)
        font = self._name_label.font()
        font.setBold(True)
        self._name_label.setFont(font)
        name_row.addWidget(self._name_label, stretch=1)
        #: The same label under its old name — there used to be a second, eliding one
        #: for the collapsed card.
        self._header_name = self._name_label
        self._collapse_button = _small_button()
        self._collapse_button.clicked.connect(self._toggle_collapsed)
        name_row.addWidget(self._collapse_button, alignment=Qt.AlignmentFlag.AlignTop)
        info.addLayout(name_row)
        self._summary_line = QLabel()
        self._summary_line.setWordWrap(True)
        self._summary_line.hide()
        info.addWidget(self._summary_line)
        self._scene_initiative = None

        # The Power Level, and the small controls after it on the same line: the
        # actions against other characters as icons on a collapsed card (labelled
        # buttons on an open one, below), and the 📌 that pins another number. Only
        # ever hidden here: showing a button before the card's layout is installed
        # would show it as a window of its own — set_collapsed settles them.
        pl_row = QHBoxLayout()
        pl_row.setContentsMargins(0, 0, 0, 0)
        pl_row.setSpacing(int(theme.metric("space.xs")))
        self._pl_label = QLabel(f"PL {summary.power_level}")
        self._pl_label.setStyleSheet(muted_style())
        pl_font = self._pl_label.font()
        pl_font.setPointSizeF(theme.font_size("size.terms"))
        self._pl_label.setFont(pl_font)
        pl_row.addWidget(self._pl_label)
        pl_row.addStretch()
        self._impress_icon = IconButton()
        self._impress_icon.describe(
            "impress", "Impress", "Impress — this creature uses an interaction skill"
        )
        self._impress_icon.clicked.connect(lambda: self.impressRequested.emit(self.name_key))
        self._impress_icon.hide()
        pl_row.addWidget(self._impress_icon)
        self._area_icon = IconButton()
        self._area_icon.describe(
            "area", "Area", "Area — use one of this creature's attacks on an area"
        )
        self._area_icon.clicked.connect(lambda: self._show_area_menu(self._area_icon))
        self._area_icon.hide()
        pl_row.addWidget(self._area_icon)
        # Pinning another number, rather than a tile after the last pin, where it took
        # a row of the card to itself under a full grid.
        self._pin_button = IconButton()
        self._pin_button.describe(
            "pin", "Pin a parameter", "Pin a parameter from this creature to its card"
        )
        self._pin_button.clicked.connect(lambda: self.pinPickerRequested.emit(self.name_key))
        pl_row.addWidget(self._pin_button)
        if row:
            actions = QToolButton()
            actions.setText("Actions")
            actions.clicked.connect(
                lambda: self.build_context_menu().exec(
                    actions.mapToGlobal(actions.rect().bottomLeft())
                )
            )
            pl_row.addWidget(actions)
        info.addLayout(pl_row)

        # A flow, not a row: Copy and the two actions wrap onto a second line on a
        # narrow card rather than widen it.
        self._buttons_host = FlowContainer()
        buttons_row = FlowLayout(self._buttons_host, spacing=int(theme.metric("space.xs")))
        buttons_row.setContentsMargins(0, 0, 0, 0)
        self._copy_button = QToolButton()
        self._copy_button.setText("Copy")
        self._copy_button.setToolTip("Duplicate this NPC (Goon → Goon-2)")
        self._copy_button.clicked.connect(lambda: self.copyRequested.emit(self.name_key))
        buttons_row.addWidget(self._copy_button)
        self._impress_button = QToolButton()
        self._impress_button.setText("Impress…")
        self._impress_button.setToolTip("This creature uses an interaction skill on someone")
        self._impress_button.clicked.connect(lambda: self.impressRequested.emit(self.name_key))
        self._impress_button.hide()
        buttons_row.addWidget(self._impress_button)
        self._area_button = QToolButton()
        self._area_button.setText("Area…")
        self._area_button.setToolTip("Use one of this creature's attacks on an area")
        self._area_button.clicked.connect(lambda: self._show_area_menu(self._area_button))
        self._area_button.hide()
        buttons_row.addWidget(self._area_button)
        self._minion_button = QToolButton()
        self._minion_button.setText(MINION_CAPTION)
        self._minion_button.setCheckable(True)
        self._minion_button.setChecked(character.minion)
        self._minion_button.setToolTip(help_markup(MINION_HINT))
        self._minion_button.toggled.connect(
            lambda on: self.minionToggled.emit(self.name_key, bool(on))
        )
        buttons_row.addWidget(self._minion_button)
        info.addSpacing(int(theme.metric("space.xs")))
        info.addWidget(self._buttons_host)
        if not row:
            info.addStretch()
        header.addLayout(info, stretch=1)
        if row:
            # The picture and the name are one piece of the row, which wraps as a whole.
            self._ident = QWidget()
            self._ident.setLayout(header)
        else:
            self._ident = None
            layout.addLayout(header)

        # -- the pinned numbers -------------------------------------------------
        self.pins = PinPanel(data, self, grid=True)
        self.pins.set_character(character)
        self.pins.pinsChanged.connect(lambda refs: self.pinsChanged.emit(self.name_key, refs))
        self.pins.loadRequested.connect(self.loadRequested)
        self.pins.rollRequested.connect(self.rollRequested)
        self.pins.pickRequested.connect(lambda: self.pinPickerRequested.emit(self.name_key))
        #: Who this creature's attacks can be aimed at — set by the GM window, which
        #: owns the Scene; ``None`` until it is.
        self.aim_targets = None
        self.pins.extend_menu = self._extend_tile_menu
        if not row:
            layout.addWidget(self.pins)

        # -- what is on it --------------------------------------------------------
        self._chips = FlowContainer()
        self._chip_flow = FlowLayout(self._chips, spacing=int(theme.metric("space.xs")))
        self._chip_flow.setContentsMargins(0, 0, 0, 0)
        # "Clear temporary", on a line of its own under the chips (never in their flow,
        # which is read as the list of conditions), shown only while one is temporary.
        self._clear_temporary = clear_temporary_button(
            lambda: self.clearTemporaryRequested.emit(self.name_key), compact=True
        )
        if row:
            # A row's conditions read under its name, part of who it is right now.
            info.addWidget(self._chips)
            info.addWidget(self._clear_temporary, alignment=Qt.AlignmentFlag.AlignLeft)
        else:
            layout.addWidget(self._chips)
            layout.addWidget(self._clear_temporary, alignment=Qt.AlignmentFlag.AlignLeft)

        # The two ways to put something on this creature, side by side and in both
        # states: pick a condition by hand, or take a rung of the damage ladder.
        # Hosted in a widget rather than added as a bare layout, so the card can ask
        # it how wide it needs to be: a ruleset with more rungs needs more room.
        self._action_host = QWidget()
        action_row = QHBoxLayout(self._action_host)
        action_row.setContentsMargins(0, 0, 0, 0)
        action_row.setSpacing(int(theme.metric("space.xs")))
        self._condition_button = _small_button("+")
        self._condition_button.setToolTip("Apply a condition to this NPC")
        self._condition_button.clicked.connect(self._show_condition_menu)
        action_row.addWidget(self._condition_button)
        self._damage = DamageRow(data)
        self._damage.set_character(character)
        self._damage.stepChosen.connect(
            lambda index: self.damageRequested.emit(self.name_key, index)
        )
        action_row.addWidget(self._damage, stretch=1)
        if row:
            # One wrapping line: who, what to do to them, and their numbers. A narrow
            # group stacks the pieces rather than squeezing them (width adapts).
            self._row_host = FlowContainer()
            row_flow = FlowLayout(self._row_host, spacing=spacing)
            row_flow.setContentsMargins(0, 0, 0, 0)
            row_flow.addWidget(self._ident)
            row_flow.addWidget(self._action_host)
            row_flow.addWidget(self.pins)
            layout.addWidget(self._row_host)
            # A row is never opened out, so its caret has nothing to do.
            self._collapse_button.hide()
        else:
            self._row_host = None
            layout.addWidget(self._action_host)
        layout.addStretch()

        #: The widgets only the full card shows.
        self._expanded_only = (self._portrait, self._buttons_host)
        #: And their collapsed counterparts.
        self._collapsed_only = (self._thumb,)

        self._set_portrait(summary.image_path)
        self.refresh_minion()
        self.set_collapsed(collapsed)
        # A width of its own until the window measures the block and hands every
        # card the widest. A card built for a test, or the first of a fresh grid,
        # is then never zero-width.
        self.apply_width(self.body_width_hint(), self.pins.natural_width())
        self._refresh_tooltip()

    # -- what the card is showing -----------------------------------------

    @property
    def character(self) -> Character:
        """The NPC's model — the GM edits this directly."""
        return self._character

    def set_in_scene(self, on: bool) -> None:
        """Record whether this creature is on the board. Silent, like
        :meth:`set_collapsed`: the window telling a card what it already decided
        must not come back as a fresh request."""
        self._in_scene = on

    @property
    def in_scene(self) -> bool:
        """Whether the window last said this creature was on the board."""
        return self._in_scene

    def display_name(self) -> str:
        """The NPC's name, as its summary gives it."""
        return self._summary.name

    # -- minion ------------------------------------------------------------

    def refresh_minion(self) -> None:
        """Restate everything that says whether this creature is a minion.

        The Power Level line carries the mark, so a collapsed card shows it too; the
        toggle follows the model without announcing it (the window telling the card
        what it already decided), and the damage row collapses to a minion's two.
        """
        minion = self._character.minion
        summoned = self._character.summoned
        tags = [(MINION_MARK, MINION_HINT, minion), (SUMMONED_MARK, SUMMONED_HINT, summoned)]
        mark = "".join(f" · {m}" for m, _hint, on in tags if on)
        self._pl_label.setText(f"PL {self._summary.power_level}{mark}")
        self._pl_label.setToolTip("\n\n".join(hint for _m, hint, on in tags if on))
        self._minion_button.blockSignals(True)
        self._minion_button.setChecked(minion)
        self._minion_button.blockSignals(False)
        self._damage.refresh()

    def set_minion_rules(self, rules: MinionRules) -> None:
        """The session's minion rules — the damage row's shape depends on them."""
        self._damage.set_minion_rules(rules)

    @property
    def damage_row(self) -> DamageRow:
        """The card's quick-damage control (for the window's tests)."""
        return self._damage

    # -- how wide the card is ----------------------------------------------

    def body_width_hint(self) -> int:
        """The narrowest this card can be and still show its controls.

        Measured off the widgets rather than named as a constant, because what is
        on a card is the *ruleset's* answer: the damage ladder is one button per
        degree of failure, so a ruleset with five rungs needs a wider card than one
        with three. An open card also wants its portrait beside a name column.
        """
        needs = [int(theme.metric("gm.card.min")), self._action_host.sizeHint().width()]
        if not self._collapsed:
            needs.append(
                int(theme.metric("gm.portrait"))
                + int(theme.metric("space.sm"))
                + int(theme.metric("gm.card.min")) // 2
            )
        return max(needs)

    def pin_width_hint(self) -> int:
        """How wide one of this card's pinned tiles wants to be."""
        return self.pins.natural_width()

    def card_width(self, body: int, tile: int) -> int:
        """The card's whole width for a *body* and a *tile* width: room for the body,
        or for :data:`TILE_COLUMNS` tiles abreast, whichever is wider."""
        gap = int(theme.metric("space.xs"))
        tiles = TILE_COLUMNS * tile + (TILE_COLUMNS - 1) * gap
        left, _top, right, _bottom = theme.box("card.margins")
        return max(body, tiles) + left + right + 2 * self.frameWidth()

    def _extend_tile_menu(self, menu, spec) -> bool:
        """A pinned tile's right-click: an attack offers the Scene's creatures."""
        targets = self.aim_targets() if callable(self.aim_targets) else None
        return add_target_actions(
            menu, spec, targets, lambda s, t: self.attackRequested.emit(self.name_key, (s, t))
        )

    def row_width_hint(self, strip: int) -> int:
        """How wide a row wants to be to keep its pieces on one line, tiles *strip* wide."""
        spacing = int(theme.metric("space.sm"))
        ident = int(theme.metric("gm.card.min"))
        if self._ident is not None:
            ident = max(ident, self._ident.sizeHint().width())
        return (
            ident
            + spacing
            + self._action_host.sizeHint().width()
            + spacing
            + self._row_tiles_width(strip)
        )

    def _row_tiles_width(self, strip: int) -> int:
        """The pinned tiles' width in a row: up to :data:`TILE_COLUMNS` abreast."""
        gap = int(theme.metric("space.xs"))
        columns = max(1, min(TILE_COLUMNS, len(self.pins.pins)))
        return columns * strip + (columns - 1) * gap

    def apply_row_width(self, width: int, strip: int) -> None:
        """Wear *width* as a row of a group, its tiles *strip* wide.

        The pieces keep their own widths, capped at the row's, and the row's flow
        wraps whatever does not fit onto the next line — so a narrow group stacks a
        row's tiles under its name instead of clipping them.
        """
        width = max(1, width)
        if self._ident is not None:
            # As wide as the name and the Power Level line ask (a "· minion" mark and the
            # action icons share that line), never wider than the row.
            ident = max(int(theme.metric("gm.card.min")), self._ident.sizeHint().width())
            self._ident.setFixedWidth(min(width, ident))
        self.pins.set_width(strip)
        self.pins.setFixedWidth(min(width, self._row_tiles_width(strip)))
        self.setFixedWidth(width)

    def apply_width(self, body: int, strip: int, room: int = 0) -> None:
        """Wear *body* and the tile width *strip* — the block's widest, not this
        card's own — shrunk to *room* when the block is narrower than that.

        Told rather than decided, so every card in the grid is one width and the
        wrapping flow lays them out in columns. Past *room*, the tiles wrap into
        fewer columns and the card stays the width it was given — see
        :meth:`~mm_companion.ui.gm_window.GMWindow._sync_card_widths`.
        """
        width = self.card_width(body, strip)
        if room > 0 and width > room:
            width = max(int(theme.metric("gm.card.min")), room)
            # Narrower tiles before fewer of them: a block a few pixels short of three
            # tiles abreast would otherwise drop a whole row of card height — and those
            # few pixels come and go with the page's own scroll bar. Only once a tile
            # is down to its minimum do the tiles wrap into fewer columns.
            left, _top, right, _bottom = theme.box("card.margins")
            gap = int(theme.metric("space.xs"))
            inner = width - left - right - 2 * self.frameWidth()
            fit = (inner - (TILE_COLUMNS - 1) * gap) // TILE_COLUMNS
            strip = max(int(theme.metric("gm.pin-tile.min")), min(strip, fit))
        self.pins.set_width(strip)
        self.setFixedWidth(width)

    @property
    def collapsed(self) -> bool:
        """Whether the card is showing its short form."""
        return self._collapsed

    # -- collapsing --------------------------------------------------------

    def set_collapsed(self, collapsed: bool) -> None:
        """Show the short form (or the full card) — without announcing it.

        Silent, like :meth:`~mm_companion.ui.pin_panel.PinPanel.set_pins`: this is
        the owner telling the card what it already decided, and echoing that back
        would have the window save what it just read. The caret emits instead.
        """
        # A row is the short form for good: "Collapse all" and its undoing pass it by.
        collapsed = collapsed or self.row
        self._collapsed = collapsed
        for widget in self._expanded_only:
            widget.setVisible(not collapsed)
        for widget in self._collapsed_only:
            widget.setVisible(collapsed)
        self._collapse_button.setText(COLLAPSED_GLYPH if collapsed else EXPANDED_GLYPH)
        self._collapse_button.setToolTip("Show the whole card" if collapsed else "Shrink this card")
        # The chips are built at one size or the other, so they are rebuilt rather
        # than restyled — which the card does on every condition change anyway.
        self.refresh_conditions()
        self.updateGeometry()

    def _toggle_collapsed(self) -> None:
        """The caret: flip the state *and* say so, so the window can remember it."""
        self.set_collapsed(not self._collapsed)
        self.collapsedChanged.emit(self.name_key, self._collapsed)

    def _set_portrait(self, image_path: str | None) -> None:
        """Show the NPC's picture on both sizes (a local file, so it resolves normally)."""
        resolved = library.resolve_image_path(image_path)
        self._portrait_pixmap = QPixmap(resolved) if resolved else None
        self._show_portrait()

    def _show_portrait(self) -> None:
        """Put the picture up as the creature now is: grey once it is down or dead."""
        pixmap = defeated_pixmap(self._portrait_pixmap, self._defeat)
        self._portrait.set_image(pixmap)
        self._thumb.set_image(pixmap)

    @property
    def defeat(self) -> str:
        """Whether the creature is out of the fight (``rules.defeat_state``'s answer)."""
        return self._defeat

    def set_scene_initiative(self, value: int | None):
        self._scene_initiative = value
        parts = [] if value is None else [f"Initiative {value}"]
        if self._defeat != DEFEAT_NONE:
            parts.append(self._defeat.title())
        self._summary_line.setText(" · ".join(parts))
        self._summary_line.setVisible(bool(parts))

    def _refresh_defeat(self) -> None:
        """Fade the card, and grey its picture, while the creature is down or dead."""
        state = character_defeat_state(self._character, self._data)
        if state == self._defeat:
            return
        self._defeat = state
        self.set_scene_initiative(self._scene_initiative)
        apply_defeat_look(self, state)
        self._show_portrait()
        self.defeatChanged.emit(state)

    # -- hover summary -----------------------------------------------------

    def _refresh_tooltip(self) -> None:
        """Put the hover summary on the **name**, from the current model.

        Not on the card, where a tooltip fires wherever the pointer rests — over the
        tile or the degree button a GM was lining up. The name is the part of the
        card that *is* the creature, so it is the part that describes it.
        """
        self._name_label.setToolTip(self.summary_html())

    def summary_html(self) -> str:
        """A compact abilities / resistances / powers summary, as tooltip HTML."""
        return character_summary_html(self._character, self._data, self._summary.name)

    # -- conditions --------------------------------------------------------

    def refresh_conditions(self) -> None:
        """Rebuild the condition chips from the (possibly just-changed) model."""
        while self._chip_flow.count():
            item = self._chip_flow.takeAt(0)
            widget = item.widget() if item is not None else None
            if widget is not None:
                discard_widget(widget)
        for applied in self._character.conditions:
            record = self._conditions_by_id.get(applied.condition_id)
            chip = _ConditionChip(
                condition_display_name(applied, record),
                tooltip=condition_tooltip(applied, record, self._conditions_by_id, self._data),
                compact=self._collapsed,
                tone=condition_tone_token(record),
                temporary=applied.temporary,
            )
            chip.arm_removal(
                lambda cid=applied.condition_id, param=applied.parameter: (
                    self.removeConditionRequested.emit(self.name_key, cid, param)
                )
            )
            # Its recovery check, or the shake-off against what put it on — either way
            # no Recover action (core.rules.condition_check).
            if condition_check_offered(self._character, self._data, applied):
                chip.arm_recovery(
                    lambda cid=applied.condition_id, param=applied.parameter: (
                        self.recoveryRequested.emit(self.name_key, cid, param)
                    ),
                    condition_check_hint(self._data, applied),
                )
            self._chip_flow.addWidget(chip)
        self._chips.setVisible(bool(self._character.conditions))
        self._clear_temporary.setVisible(any(c.temporary for c in self._character.conditions))
        # What a damage button will do depends on what is already on the creature,
        # so the row's tooltips are re-derived whenever the conditions move.
        self._damage.refresh()
        self._sync_area_button()
        self._refresh_tooltip()
        self._refresh_defeat()

    def condition_names(self) -> list[str]:
        """The chip captions, in order — the readable form of the NPC's conditions."""
        return [
            self._chip_flow.itemAt(i).widget().text()  # type: ignore[union-attr]
            for i in range(self._chip_flow.count())
        ]

    def condition_chips(self) -> list[_ConditionChip]:
        """The chips themselves, in order."""
        return [
            self._chip_flow.itemAt(i).widget()  # type: ignore[misc]
            for i in range(self._chip_flow.count())
        ]

    def _show_condition_menu(self) -> None:
        """The same catalog, split the same way, the sheet's own "+" offers."""
        menu = build_condition_menu(self, self._data, self._choose_condition)
        button = self._condition_button
        menu.exec(button.mapToGlobal(button.rect().bottomLeft()))

    def _choose_condition(self, condition: Condition) -> None:
        """Ask for the condition's subject if it needs one, then request it.

        The dialog reads the NPC's own character for its "a specific advantage /
        power" choices, so the GM picks from what the NPC actually has.
        """
        from mm_companion.ui.sections.condition_dialog import (
            prompt_condition_amount,
            prompt_condition_parameter,
        )

        go_ahead, parameter = prompt_condition_parameter(
            condition, self._data, self._character, self
        )
        if not go_ahead:
            return
        go_ahead, amount = prompt_condition_amount(condition, self)
        if go_ahead:
            self.applyConditionRequested.emit(self.name_key, condition.id, parameter, amount)

    # -- actions -----------------------------------------------------------

    def area_builds(self) -> list:
        """This creature's builds that could be used on an area."""
        if not self._data.area.available:
            return []
        return area_capable_builds(self._character, self._data)

    def _sync_area_button(self) -> None:
        """Show the actions this creature has, in the form its state shows them."""
        impress = self._data.impress.available
        area = bool(self.area_builds())
        collapsed = self._collapsed
        self._impress_button.setVisible(impress and not collapsed)
        self._area_button.setVisible(area and not collapsed)
        self._impress_icon.setVisible(impress and collapsed)
        self._area_icon.setVisible(area and collapsed)

    def area_choices(self) -> list[tuple[str, str]]:
        """``(area key, caption)`` for each area this creature could make.

        One per area effect of each build: a build of several areas (Linked) is used as
        one area per effect, each its own entry.
        """
        choices: list[tuple[str, str]] = []
        for build in self.area_builds():
            uses = power_area_uses(build, self._character, self._data, npc=True, free_use=True)
            for use in uses:
                caption = build.name or use.power_name or "Power"
                if len(uses) > 1:
                    caption = f"{caption} — {use.effects[0].name}"
                choices.append((use.key, caption))
        return choices

    def _show_area_menu(self, button: QToolButton | None = None) -> None:
        """One area goes straight to the area window; several are offered first."""
        choices = self.area_choices()
        if len(choices) == 1:
            self.areaRequested.emit(self.name_key, choices[0][0])
            return
        if not choices:
            return
        menu = self.area_menu(choices)
        button = button or self._area_button
        menu.exec(button.mapToGlobal(button.rect().bottomLeft()))

    def area_menu(self, choices: list[tuple[str, str]] | None = None) -> QMenu:
        """The menu of this creature's areas to use, built but not shown."""
        menu = QMenu(self)
        for key, caption in choices if choices is not None else self.area_choices():
            menu.addAction(caption, lambda k=key: self.areaRequested.emit(self.name_key, k))
        return menu

    # -- interaction -------------------------------------------------------

    def mousePressEvent(self, event) -> None:  # noqa: N802 (Qt override)
        if event.button() == Qt.MouseButton.LeftButton:
            self._press_pos = event.position().toPoint()
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:  # noqa: N802 (Qt override)
        """Past the threshold, hand the gesture to Qt as a real drag."""
        if self._press_pos is None or not (event.buttons() & Qt.MouseButton.LeftButton):
            super().mouseMoveEvent(event)
            return
        if (event.position().toPoint() - self._press_pos).manhattanLength() < DRAG_THRESHOLD:
            super().mouseMoveEvent(event)
            return
        self._press_pos = None
        start_card_drag(self, f"{SCENE_KIND}:{self.name_key}")

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802 (Qt override)
        self._press_pos = None
        super().mouseReleaseEvent(event)

    def contextMenuEvent(self, event) -> None:  # noqa: N802 (Qt override)
        """The card's own menu — and the one way onto the Scene that is not a drag.

        The drag is the quick answer, but it needs a mouse and a steady hand, cannot
        be reached from a keyboard, and is impossible outright when the Scene block
        is hidden from the View menu. This is the one that always works.
        """
        self.build_context_menu().exec(event.globalPos())

    def build_context_menu(self) -> QMenu:
        """The right-click menu, built but not shown — see the note on
        :meth:`~mm_companion.ui.scene_card.SceneCard.build_context_menu`."""
        menu = QMenu(self)
        menu.addAction(
            "Take off the Scene" if self._in_scene else "Put on the Scene",
            lambda: self.sceneToggled.emit(self.name_key, not self._in_scene),
        )
        menu.addSeparator()
        if self._data.impress.available:
            menu.addAction("Impress…", lambda: self.impressRequested.emit(self.name_key))
        builds = self.area_builds()
        if builds:
            area = menu.addMenu("Area attack")
            for build in builds:
                area.addAction(
                    build.name or "Power",
                    lambda b=build.id: self.areaRequested.emit(self.name_key, b),
                )
        if self._data.impress.available or builds:
            menu.addSeparator()
        minion = self._character.minion
        menu.addAction(
            "Make a full NPC" if minion else "Make a minion",
            lambda: self.minionToggled.emit(self.name_key, not minion),
        )
        summoned = self._character.summoned
        menu.addAction(
            "Untag as summoned" if summoned else "Tag as summoned",
            lambda: self.summonedToggled.emit(self.name_key, not summoned),
        ).setToolTip(help_markup(SUMMONED_HINT))
        menu.addAction("Pin a parameter…", lambda: self.pinPickerRequested.emit(self.name_key))
        if self.row:
            menu.addAction(
                "Leave the group", lambda: self.leaveGroupRequested.emit(self.name_key)
            ).setToolTip("Make this a card of its own again (or drag the row out of the group)")
        menu.addSeparator()
        menu.addAction(
            "Remove from this session",
            lambda: self.removeRequested.emit(self.name_key),
        )
        menu.addAction(
            f"Delete {self._summary.name}",
            lambda: self.deleteRequested.emit(self.name_key),
        )
        return menu
