"""The conditions block: the character's applied conditions as removable chips.

Conditions are a runtime state-tracker, not part of the point build: the "+"
menu applies a condition (prompting a :class:`ConditionParameterDialog` first
when it needs a subject) and the section renders one chip per
:class:`~mm_companion.core.character.AppliedCondition`, split into titled
category groups (General / Damage). Applying or removing a condition writes the
change through :func:`~mm_companion.core.rules.apply_condition` /
:func:`~mm_companion.core.rules.decrement_condition` on the shared
:class:`Character` and emits :attr:`conditionsChanged`, so the sheet repaints the
stat rows a condition's penalty overlays.

Conditions stay editable in both view modes — they change constantly during play,
unlike the rest of the build — so :meth:`set_locked` is a deliberate no-op.
"""

from __future__ import annotations

import html
from collections.abc import Callable

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QFrame,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QMenu,
    QPushButton,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from mm_companion.core.character import AppliedCondition, Character, ShakeOff
from mm_companion.core.components import MECH_RANDOM_ACTION, TONE_BENEFIT
from mm_companion.core.data_loader import Condition, GameData
from mm_companion.core.rules import (
    TurnEnd,
    applied_condition_name,
    apply_condition,
    apply_condition_requests,
    apply_damage_step,
    apply_recovery,
    apply_use_costs,
    clear_temporary,
    clear_temporary_note,
    condition_check,
    condition_check_hint,
    condition_check_offered,
    damage_steps,
    decrement_condition,
    has_temporary,
    roll_confused_action,
    shake_off_failed_on,
    shake_off_hint,
    shake_off_made,
    turn_end,
    waiting_text,
)
from mm_companion.ui import theme
from mm_companion.ui.control_icons import IconButton
from mm_companion.ui.flow_layout import FlowContainer, FlowLayout
from mm_companion.ui.reflow import SHED_HYSTERESIS
from mm_companion.ui.sections.titled_section import strip_groupbox_caption
from mm_companion.ui.widgets import (
    attach_context_removal,
    discard_widget,
    hline_separator,
    no_reentry,
)

CONDITIONS_ROW_HEIGHT = 44
# Reserve enough height for the "+" header plus one category section (title, rule,
# and a single row of chips) so applying the first condition fills pre-allocated
# space instead of growing the box. Only a second chip row makes it grow.
CONDITIONS_MIN_HEIGHT = 150


def addable_categories(data: GameData) -> tuple[str, ...]:
    """The catalog categories a "+" menu offers.

    Statuses that apply to a character — not the object-damage ladder or the
    ``normal`` bookkeeping marker. Read from ``conditions.json``'s ``sheetSections``,
    so a mod's own category is offered without a code change.
    """
    return tuple(c.category for c in data.condition_categories if c.addable)


def addable_conditions(data: GameData) -> list[Condition]:
    """The conditions a "+" menu may apply, in catalog order.

    Module-level because three menus offer the same list: this block's own "+",
    and the GM's fast-apply on a player card and on an NPC card. All three reach
    it through :func:`build_condition_menu`.
    """
    addable = addable_categories(data)
    return [c for c in data.conditions if c.category in addable]


def build_condition_menu(
    parent: QWidget,
    data: GameData,
    on_pick: Callable[[Condition], None],
) -> QMenu:
    """The "+" menu, split into one submenu per ``_meta.conditionGroups`` entry.

    Module-level because three menus offer the same catalog — this block's own
    "+", and the GM's fast-apply on a player card and on an NPC card — and a
    condition should be in the same place in all three.

    The split is a finding aid: 36 conditions in one alphabetical list is slow to
    search mid-round. A condition whose ``group`` no submenu claims is appended
    flat at the end rather than dropped, so a mod that adds one without tagging it
    is still playable; a ruleset that declares no groups at all gets the old flat
    menu back untouched.
    """
    menu = QMenu(parent)
    conditions = addable_conditions(data)
    by_name = sorted(conditions, key=lambda c: c.name)

    def add_to(target: QMenu, items: list[Condition]) -> None:
        for condition in items:
            target.addAction(
                condition.name,
                lambda checked=False, c=condition: on_pick(c),
            )

    claimed: set[str] = set()
    for group in data.condition_groups:
        members = [c for c in by_name if c.group == group.group]
        if not members:
            continue
        claimed.add(group.group)
        # Constructed with *menu* as its parent, not through ``menu.addMenu(title)``:
        # that convenience overload hands ownership of the new menu back to the
        # caller, so a submenu with no Python reference is collected out from under
        # the open menu. Parenting it makes the menu keep it alive instead.
        submenu = QMenu(group.title, menu)
        menu.addMenu(submenu)
        add_to(submenu, members)
    leftovers = [c for c in by_name if c.group not in claimed]
    if leftovers:
        # Only ever a separator between real submenus and the stragglers; an
        # ungrouped ruleset produces the flat list with nothing above it.
        if claimed:
            menu.addSeparator()
        add_to(menu, leftovers)
    return menu


def matching_condition(
    character: Character, condition_id: str, parameter: str | None = None
) -> AppliedCondition | None:
    """The applied condition a by-id removal should shed, or ``None``.

    Matches on the parameter too, so removing "Attack Impaired" leaves "Dodge
    Impaired" alone, and prefers a directly applied instance over a bundled member
    — dropping the umbrella is what taking a condition off means. Module-level so
    the sheet's own chips and the GM's fast-apply on a card (player or NPC) shed
    a condition identically.
    """
    matches = [
        applied
        for applied in character.conditions
        if applied.condition_id == condition_id and applied.parameter == parameter
    ]
    if not matches:
        return None
    direct = [applied for applied in matches if applied.provenance is None]
    return direct[0] if direct else matches[0]


def condition_display_name(applied: AppliedCondition, record: Condition | None) -> str:
    """Fold the chosen parameter, stacking count and amount into the shown name (§6):
    ``Impaired`` + ``Attack`` → "Attack Impaired"; ``Hit`` ×3 → "Hit ×3"; an All-Out
    Attack at 3 → "All-Out Attack -3".

    Module-level because a condition reads the same wherever it is shown — this
    block's chips and the GM window's player cards both name them through here. The
    wording itself is :func:`~mm_companion.core.rules.applied_condition_name`'s, so the
    dots' tooltips (built in ``core``) name a condition exactly as its chip does.
    """
    return applied_condition_name(applied, record)


def condition_tone_token(record: Condition | None) -> str:
    """The tint a condition's chip is drawn in: the record's ``tone``.

    ``tint.better`` for a benefit (Defending, Aided), ``tint.worse`` for everything
    else — which is every condition there was before tones, so none changed colour.
    Module-level because every chip reads it: the sheet's, the simple sheet's and all
    three GM cards'.
    """
    return "tint.better" if record is not None and record.tone == TONE_BENEFIT else "tint.worse"


#: The tooltip line a temporary condition's chip carries.
TEMPORARY_HINT = "Temporary: it ends at the start of the next turn (Start turn)."
#: What "Clear temporary" says about itself, on the sheet and on every GM card.
CLEAR_TEMPORARY_TEXT = "Clear temporary"
CLEAR_TEMPORARY_TIP = (
    "Take off every temporary condition — do this at the start of the creature's turn."
)
#: The glyph on a temporary chip that takes just that one off.
DISMISS_GLYPH = "✕"

#: The turn's two buttons on a sheet's Conditions (the user's call, 2026-11-13). There
#: is no turn clock, so the player says when their turn starts and ends, and what comes
#: off then comes off — shaking a condition off is no action (see core.rules.turns).
START_TURN_TEXT = "Start turn"
START_TURN_TIP = (
    "Your turn starts: take off every temporary condition — they last until the start "
    "of your next turn."
)
END_TURN_TEXT = "End turn"
END_TURN_TIP = (
    "Your turn ends: roll every check that shakes a condition off as a turn ends — an "
    "impression or an Affliction resisted again, a Dazed or Stunned from damage — one "
    "after another; what clears with no roll comes off."
)
#: The history's line when a turn's end has nothing to shake off.
NOTHING_TO_SHAKE = "ends their turn — nothing to shake off"


def condition_tooltip(
    applied: AppliedCondition,
    record: Condition | None,
    conditions_by_id: dict[str, Condition],
    data: GameData | None = None,
) -> str:
    """The hover hint for one applied condition: origin, effect, and recovery.

    Module-level because a condition reads the same wherever it is shown — this
    block's chips and the GM window's player cards both hint through here. Given
    *data*, one an impression or an Affliction put on says how it comes off instead.
    """
    if record is None:
        return ""
    # Rich text, laid out the way a rule entry reads: the name in bold, where it came
    # from beside it, what it does, then how it ends.
    heading = f"<b>{html.escape(record.name)}</b>"
    if applied.provenance is not None:
        umbrella = conditions_by_id.get(applied.provenance)
        source = umbrella.name if umbrella else applied.provenance
        heading += f" <i>(from {html.escape(source)})</i>"
    parts = [heading]
    if record.effect:
        parts.append(html.escape(record.effect))
    if applied.shake_off is not None and data is not None:
        # Put on by an impression or an Affliction: it comes off with what put it there,
        # not by the damage-caused condition's recovery the record describes.
        parts.append(f"<i>Recovery:</i> {html.escape(shake_off_hint(data, applied.shake_off))}")
    elif record.recovery and record.recovery != "n/a":
        parts.append(f"<i>Recovery:</i> {html.escape(record.recovery)}")
    if applied.temporary:
        parts.append(f"<i>{html.escape(TEMPORARY_HINT)}</i>")
    return "<p>" + "</p><p>".join(parts) + "</p>"


class TurnControls(QWidget):
    """Keep the two turn actions together, even beside Simple Sheet's damage row."""

    def __init__(self, host: FlowContainer) -> None:
        super().__init__()
        self._host = host
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(int(theme.metric("space.sm")))
        self.start = QToolButton()
        self.end = QToolButton()
        self.more = QPushButton("Turn")
        self.more.setToolTip("Start or end your turn")
        menu = QMenu(self.more)
        for button, label, tip in (
            (self.start, START_TURN_TEXT, START_TURN_TIP),
            (self.end, END_TURN_TEXT, END_TURN_TIP),
        ):
            button.setText(label)
            button.setToolTip(tip)
            row.addWidget(button)
            action = menu.addAction(label)
            action.setToolTip(tip)
            action.triggered.connect(button.click)
        self.more.setMenu(menu)
        row.addWidget(self.more)
        self.more.hide()
        host.widthChanged.connect(self._fit)

    def minimumSizeHint(self):  # noqa: N802
        return self.more.sizeHint()

    @no_reentry
    def _fit(self) -> None:
        needed = (
            self.start.sizeHint().width() + self.end.sizeHint().width() + self.layout().spacing()
        )
        folded = not self.more.isHidden()
        narrow = self._host.width() < needed + (SHED_HYSTERESIS if folded else 0)
        if narrow != folded:
            self.more.setVisible(narrow)
            self.start.setVisible(not narrow)
            self.end.setVisible(not narrow)
            self._host.refresh_height()


class ConditionsSection(QGroupBox):
    """The character's applied conditions, added via a "+" button and shown as chips.

    Edits are written to the shared :class:`Character`. Emits :attr:`edited` for
    unsaved-change tracking and :attr:`conditionsChanged` so the sheet repaints
    the stat sections a condition's penalty overlays.
    """

    # Conditions never change the point build, so :attr:`changed` is declared only
    # so the sheet can treat every block uniformly; it is never emitted.
    changed = Signal()
    edited = Signal()
    conditionsChanged = Signal()
    #: A ``RollSpec`` — a chip's 🎲 asked for its recovery check to be rolled. Served
    #: by the Dice block (or, on an NPC sheet, the GM window's roller), which reports
    #: a made one back on ``recovery-requested`` (:meth:`recover_condition`).
    rollRequested = Signal(object)
    #: A line for the roll history — what a "Clear temporary" took off.
    noteRequested = Signal(str)
    #: Several ``RollSpec``s, rolled one after another — End turn's checks.
    rollsRequested = Signal(object)

    def __init__(self, data: GameData, character: Character, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        strip_groupbox_caption(self)

        # While seeding from a (possibly loaded) character, edits are programmatic,
        # not the user's, so they must not mark the sheet dirty.
        self._loading = True
        self._data = data
        self._character = character
        self._conditions_by_id: dict[str, Condition] = {c.id: c for c in data.conditions}
        self._condition_chips: list[QFrame] = []
        # Ephemeral last-rolled Confused action, keyed by (condition_id, parameter);
        # runtime combat state, not saved with the character.
        self._confused_rolls: dict[tuple[str, str | None], str] = {}

        self.setMinimumHeight(CONDITIONS_MIN_HEIGHT)
        outer = QVBoxLayout(self)

        controls = FlowContainer()
        header = FlowLayout(controls, spacing=outer.spacing(), trailing=1)
        header.setContentsMargins(0, 0, 0, 0)
        self._add_condition_button = QToolButton()
        self._add_condition_button.setText("+")
        self._add_condition_button.setToolTip("Add a condition")
        self._add_condition_button.clicked.connect(self._show_condition_menu)
        header.addWidget(self._add_condition_button)
        turns = TurnControls(controls)
        header.addWidget(turns)
        self._start_turn_button = turns.start
        self._end_turn_button = turns.end
        self._turn_menu = turns.more
        turns.start.clicked.connect(lambda: self.start_turn())
        turns.end.clicked.connect(lambda: self.end_turn())
        outer.addWidget(controls)

        # One titled sub-group of chips per category (General / Damage / …), each with
        # a header + rule, hidden until it holds a chip. The groups and their order come
        # from the data, so a mod's category gets one of its own.
        self._category_flows: dict[str, FlowLayout] = {}
        self._category_sections: dict[str, tuple[QLabel, QWidget, FlowContainer]] = {}
        self._fallback_category = (
            data.condition_categories[0].category if data.condition_categories else "condition"
        )
        for section in data.condition_categories:
            category, title = section.category, section.title
            head = QLabel(title)
            head.setStyleSheet(
                f"font-weight: bold; color: {theme.color('text.muted')};"
                f" padding-top: {int(theme.metric('space.sm'))}px;"
            )
            rule = hline_separator()
            container = FlowContainer()
            container.set_minimum_row_height(CONDITIONS_ROW_HEIGHT)
            self._category_flows[category] = FlowLayout(container)
            outer.addWidget(head)
            outer.addWidget(rule)
            outer.addWidget(container)
            self._category_sections[category] = (head, rule, container)
        outer.addStretch()

        # Reflect any conditions a loaded character already carries.
        self._render_conditions()
        self._loading = False

    def _emit_edited(self) -> None:
        """Signal a user edit, unless we're still seeding from the model."""
        if not self._loading:
            self.edited.emit()

    def _show_condition_menu(self) -> None:
        menu = build_condition_menu(self, self._data, self._choose_condition)
        button = self._add_condition_button
        menu.exec(button.mapToGlobal(button.rect().bottomLeft()))

    def _choose_condition(self, condition: Condition) -> None:
        """Apply a picked condition, prompting for its parameter first if it needs one."""
        # Imported lazily to avoid a construction-time cycle through the dialog.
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
            self.apply_condition_by_id(condition.id, parameter, amount=amount)

    def apply_condition_by_id(
        self,
        condition_id: str,
        parameter: str | None = None,
        *,
        amount: int | None = None,
        temporary: bool = False,
        shake_off: ShakeOff | None = None,
    ) -> bool:
        """Apply a condition by id, with no menu and no prompt.

        The seam a *remote* GM applies through (``ui/session_player.py``), so a
        condition the GM sends bundles, supersedes and stacks through the same
        resolver a locally applied one does — and marks the sheet dirty the same
        way. *amount* and *temporary* are the resolver's (All-Out Attack −3, a
        feint's temporary Vulnerable), and so is *shake_off* (how one an impression or
        an Affliction put on comes off). Returns whether the id was one the catalog
        knows.
        """
        if condition_id not in self._conditions_by_id:
            return False
        apply_condition(
            self._character,
            condition_id,
            self._data,
            parameter=parameter,
            amount=amount,
            temporary=temporary,
            shake_off=shake_off,
        )
        self._render_conditions()
        self._emit_conditions_changed()
        return True

    def clear_temporary_conditions(self, *, note: bool = True) -> bool:
        """Take off every temporary condition — the "Clear temporary" button.

        One edit, so one undo step, and a line in the history naming what went. Also
        the seam the GM's "Clear temporary" reaches a player's sheet (or an open NPC
        sheet) through; the GM's window writes its own line naming the creature, and
        passes *note* false so the history does not say it twice. Returns whether
        anything was temporary.
        """
        removed = clear_temporary(self._character)
        if not removed:
            return False
        self._render_conditions()
        self._emit_conditions_changed()
        text = clear_temporary_note(removed, self._data) if note else ""
        if text:
            self.noteRequested.emit(text)
        return True

    def has_temporary(self) -> bool:
        """Whether "Clear temporary" would take anything off."""
        return has_temporary(self._character)

    def start_turn(self) -> bool:
        """The turn starts: take off what lasts until then — the temporary conditions,
        with a line in the history. Returns whether anything came off."""
        removed = clear_temporary(self._character)
        if not removed:
            self.noteRequested.emit("starts their turn")
            return False
        self._render_conditions()
        self._emit_conditions_changed()
        text = clear_temporary_note(removed, self._data)
        self.noteRequested.emit(f"starts their turn — {text}" if text else "starts their turn")
        return True

    def end_turn(self) -> TurnEnd:
        """The turn ends: shake off what a turn's end shakes off
        (:func:`~mm_companion.core.rules.turn_end`).

        What clears with no roll (an Instant Recovery Affliction) comes off now; each
        check is handed to the roller, which throws them one after another, and a made
        one comes back on ``recovery-requested`` like a chip's 🎲. A check that is not
        the turn's (once a minute, once a scene) is only named in the history.
        """
        plan = turn_end(self._character, self._data)
        lines: list[str] = []
        changed = False
        for shake in plan.clears:
            if shake_off_made(self._character, shake):
                changed = True
                lines.append(f"{shake.name} clears by itself.")
        lines += [waiting_text(name, cadence) for name, cadence in plan.waiting]
        if plan.unrolled:
            lines.append(
                f"Nothing on the sheet to resist {', '.join(plan.unrolled)} with — roll it by hand."
            )
        if changed:
            self._render_conditions()
            self._emit_conditions_changed()
        if plan.checks:
            count = len(plan.checks)
            lines.insert(0, f"rolling {count} check{'s' if count != 1 else ''} to shake off.")
        if not lines:
            self.noteRequested.emit(NOTHING_TO_SHAKE)
        else:
            self.noteRequested.emit(f"ends their turn: {' '.join(lines)}")
        if plan.checks:
            self.rollsRequested.emit(plan.checks)
        return plan

    def remove_condition_by_id(self, condition_id: str, parameter: str | None = None) -> bool:
        """Shed one instance of a condition by id; the twin of
        :meth:`apply_condition_by_id`.

        Matches on the parameter too, so removing "Attack Impaired" leaves
        "Dodge Impaired" alone, and prefers a directly applied instance over a
        bundled member — dropping the umbrella is what the GM means by taking the
        condition off. Returns whether anything was on the character to remove.
        """
        applied = matching_condition(self._character, condition_id, parameter)
        if applied is None:
            return False
        self._shed_condition(applied)
        return True

    def _shed_condition(self, applied: AppliedCondition) -> None:
        """Remove-button handler: peel one Hit off its stack, else drop the condition."""
        decrement_condition(self._character, applied)
        self._render_conditions()
        self._emit_conditions_changed()

    # -- the funnels another view of this block spends through -----------------
    # The simple sheet draws its own chips (see mm_companion.ui.simple), but a
    # condition still has one way on and one way off the character: these.

    def choose_condition(self, condition: Condition) -> None:
        """Apply *condition* as the "+" menu would — prompting for its subject first."""
        self._choose_condition(condition)

    def shed_condition(self, applied: AppliedCondition) -> None:
        """Take one instance of *applied* off, as a right-click on its chip does."""
        self._shed_condition(applied)

    def apply_damage_step(self, index: int) -> bool:
        """Apply rung *index* of the damage ladder — a Toughness save's outcome.

        ``0`` is a save made (still a Hit), ``1..n`` are degrees of failure. The rung
        is resolved against this character's current conditions by the core resolver
        (:func:`~mm_companion.core.rules.apply_damage_step`), so an escalation ("already
        Dazed, so Stunned") happens here exactly as it does on a GM's card. Returns
        whether *index* was a rung the ladder has.
        """
        step = next((s for s in damage_steps(self._data) if s.index == index), None)
        if step is None:
            return False
        apply_damage_step(self._character, step, self._data)
        self._render_conditions()
        self._emit_conditions_changed()
        return True

    def roll_recovery(self, applied: AppliedCondition) -> bool:
        """Ask for *applied*'s check to be rolled — the chip's 🎲: its recovery check, or
        the shake-off against what put it on (an impression, an Affliction).

        Only asks: the roller throws it, and what a made check sheds comes back
        through :meth:`recover_condition`. It is no Recover action: shaking a condition
        off can happen several times a round. Returns whether there was a check.
        """
        spec = condition_check(self._character, self._data, applied)
        if spec is None:
            return False
        self.rollRequested.emit(spec)
        return True

    def recover_condition(self, payload: object) -> None:
        """A recovery check came back made — the ``recovery-requested`` handler.

        *payload* is ``(condition_id, parameter)``. Sheds one instance of it (a Hit
        stack loses one) or turns it into what it becomes (Dying stabilising), through
        the core resolver. A condition that has gone meanwhile is left alone.

        A :class:`~mm_companion.core.character.ShakeOff` instead is Recover's made check
        against an impression or an Affliction: everything carrying it comes off; and
        ``(ShakeOff, False)`` a failed one, which does what its modifiers say.
        """
        if isinstance(payload, ShakeOff):
            if shake_off_made(self._character, payload):
                self._render_conditions()
                self._emit_conditions_changed()
            return
        if (
            isinstance(payload, tuple)
            and len(payload) == 2
            and isinstance(payload[0], ShakeOff)
            and payload[1] is False
        ):
            # A failed one: what the Affliction's modifiers make of it (Fatal's Dying…).
            if shake_off_failed_on(self._character, self._data, payload[0]):
                self._render_conditions()
                self._emit_conditions_changed()
            return
        if not isinstance(payload, tuple) or len(payload) != 2:
            return
        condition_id, parameter = payload
        if not isinstance(condition_id, str):
            return
        removed, _added = apply_recovery(
            self._character, self._data, condition_id, parameter if parameter else None
        )
        if not removed:
            return
        self._render_conditions()
        self._emit_conditions_changed()

    def take_use_costs(self, payload: object) -> None:
        """A power was used and its flaws charge for it — the ``use-spent`` handler.

        *payload* is the roll thrown; its ``costs`` are condition ids, or the fatigue
        ladder's sentinel for Tiring, which climbs a rung the way Extra Effort does.
        """
        costs = getattr(payload, "costs", ())
        if not isinstance(costs, tuple) or not all(isinstance(c, str) for c in costs):
            return
        if not costs or not apply_use_costs(self._character, costs, self._data):
            return
        self._render_conditions()
        self._emit_conditions_changed()

    def take_conditions(self, payload: object) -> None:
        """The roller asks for conditions on this character — the
        ``condition-requested`` handler.

        *payload* is a tuple of requests, each either ``(condition_id, amount)`` — what an
        attack maneuver leaves until the start of the next turn (All-Out Attack −3 on
        Defense), put on **temporary**, replacing the amount (one All-Out a turn) — or a
        :class:`~mm_companion.core.data_loader.ConditionChange` from a self action
        (Defend's Defending, Drop Prone's Prone, Stand's Hindered and Prone off). Any
        other entry is ignored — a mod block publishes here too.
        """
        if not apply_condition_requests(self._character, payload, self._data):
            return
        self._render_conditions()
        self._emit_conditions_changed()

    def roll_confused(self, applied: AppliedCondition) -> None:
        """Roll this turn's random action for a Confused-style condition."""
        self._roll_confused(applied)

    def confused_roll(self, applied: AppliedCondition) -> str:
        """The last random action rolled for *applied*, or ``""``."""
        return self._confused_rolls.get(self._confused_key(applied), "")

    def _emit_conditions_changed(self) -> None:
        self._emit_edited()
        self.conditionsChanged.emit()

    @staticmethod
    def _clear_flow(flow: FlowLayout) -> None:
        """Empty a flow layout, discarding each chip properly on the way out.

        Through :func:`~mm_companion.ui.widgets.discard_widget`, which is what keeps a
        dropped chip from ghosting until ``deleteLater`` is serviced — or flashing up
        as a window of its own on the way there.
        """
        while flow.count():
            item = flow.takeAt(0)
            widget = item.widget()
            if widget is not None:
                discard_widget(widget)

    def reseed(self) -> None:
        """Restate the chips from the model — the sheet put an earlier state back."""
        self._render_conditions()

    def _render_conditions(self) -> None:
        """Rebuild the chip groups from the model so a directly-applied condition, its
        bundled members, supersession, and stacking all stay 1:1 with the state, sorted
        into their category groups (empty groups hide).
        """
        for flow in self._category_flows.values():
            self._clear_flow(flow)
        self._condition_chips = []
        used: set[str] = set()
        for applied in self._character.conditions:
            record = self._conditions_by_id.get(applied.condition_id)
            category = record.category if record else self._fallback_category
            if category not in self._category_flows:
                category = self._fallback_category
            chip = self._build_condition_chip(applied, record)
            self._condition_chips.append(chip)
            self._category_flows[category].addWidget(chip)
            used.add(category)
        for category, (head, rule, container) in self._category_sections.items():
            for widget in (head, rule, container):
                widget.setVisible(category in used)
        self._refit_containers()

    def _refit_containers(self) -> None:
        """Re-fit each chip container to its current content.

        ``FlowContainer`` re-pins its own height as chips come and go, but a group
        that was hidden while it changed had no width to measure at; re-pin here now
        that visibility has been settled, and let the geometry change bubble up so
        the enclosing ``BlockFrame`` re-queries its size hint.
        """
        for _head, _rule, container in self._category_sections.values():
            container.refresh_height()
        self.updateGeometry()

    def _build_condition_chip(self, applied: AppliedCondition, record: Condition | None) -> QFrame:
        name = self._condition_display_name(applied, record)

        chip = QFrame()
        chip.setFrameShape(QFrame.Shape.StyledPanel)
        chip.setToolTip(self._condition_tooltip(applied, record))
        # A benefit, or anything temporary, wears its tone — green or red — so the
        # borrowed numbers stand out from the conditions that simply are. A lasting
        # hindrance keeps the plain panel every chip had before tones.
        if applied.temporary or (record is not None and record.tone == TONE_BENEFIT):
            token = condition_tone_token(record)
            chip.setObjectName("conditionChip")
            chip.setStyleSheet(
                f"#conditionChip {{ border: {int(theme.metric('border.width'))}px solid"
                f" {theme.color(token)}; background: {theme.wash(token, 0.12)};"
                f" border-radius: {int(theme.metric('radius.chip'))}px; }}"
            )
        chip_layout = QHBoxLayout(chip)
        chip_layout.setContentsMargins(6, 1, 2, 1)
        chip_layout.setSpacing(2)

        label = QLabel(name)
        # A bundled member (granted by an umbrella) reads in italic so it's clearly
        # secondary to the directly applied conditions, while staying legible in both
        # light and dark themes (a muted colour vanished on the dark theme).
        if applied.provenance is not None:
            font = label.font()
            font.setItalic(True)
            label.setFont(font)
        chip_layout.addWidget(label)

        # A condition whose turn's action is rolled rather than chosen (Confused) gets
        # a die button, with the last outcome shown inline. Driven off the record's
        # declared mechanism, not its id, so a mod's own random-action condition works.
        if record is not None and MECH_RANDOM_ACTION in record.mechanisms:
            rolled = self._confused_rolls.get(self._confused_key(applied))
            if rolled:
                outcome = QLabel(f"— {rolled}")
                # Italic (not a muted colour, which vanished on the dark theme) so the
                # rolled action stays legible while reading as secondary to the name.
                font = outcome.font()
                font.setItalic(True)
                outcome.setFont(font)
                chip_layout.addWidget(outcome)
            roll_button = IconButton()
            roll_button.setText("🎲")
            roll_button.setAutoRaise(True)
            roll_button.describe("roll", "Roll this turn's random action")
            roll_button.clicked.connect(lambda checked=False, a=applied: self._roll_confused(a))
            chip_layout.addWidget(roll_button)

        # A condition that is *rolled off* (Dazed, a Hit, Dying) gets a die for its
        # recovery check: the roll goes to the roller, and a made one takes the
        # condition off again. Off the record's ``recoveryCheck``, so rest-only ones
        # (Fatigued) and bundled members (they go with their umbrella) get none.
        # And one an impression or an Affliction put on gets a die for resisting it
        # again — the same die, a different check (core.rules.condition_check).
        if condition_check_offered(self._character, self._data, applied):
            recover_button = IconButton()
            recover_button.setText("🎲")
            recover_button.setAutoRaise(True)
            recover_button.describe(
                "roll", f"Roll recovery for {name}", condition_check_hint(self._data, applied)
            )
            recover_button.clicked.connect(lambda checked=False, a=applied: self.roll_recovery(a))
            chip_layout.addWidget(recover_button)

        # A temporary chip gets a visible ✕ as well: it is the one kind of condition
        # that is taken off routinely, every turn, often one at a time.
        if applied.temporary:
            dismiss = IconButton()
            dismiss.setText(DISMISS_GLYPH)
            dismiss.setAutoRaise(True)
            dismiss.describe("close", f"Take off {name}")
            dismiss.clicked.connect(lambda checked=False, a=applied: self._shed_condition(a))
            chip_layout.addWidget(dismiss)

        # Right-click as well — the same gesture the GM cards' chips use, so shedding
        # a condition is one thing to learn wherever a chip appears.
        # Installed last so it wins over nothing: the die button above keeps its own
        # left-click, and the two do not collide.
        attach_context_removal(chip, lambda a=applied: self._shed_condition(a), what=name)
        return chip

    @staticmethod
    def _confused_key(applied: AppliedCondition) -> tuple[str, str | None]:
        return (applied.condition_id, applied.parameter)

    def _roll_confused(self, applied: AppliedCondition) -> None:
        die, row = roll_confused_action(self._character, self._data)
        outcome = row.outcome if row is not None else "no result"
        self._confused_rolls[self._confused_key(applied)] = f"{die}: {outcome}"
        self._render_conditions()

    def _condition_display_name(self, applied: AppliedCondition, record: Condition | None) -> str:
        return condition_display_name(applied, record)

    def _condition_tooltip(self, applied: AppliedCondition, record: Condition | None) -> str:
        return condition_tooltip(applied, record, self._conditions_by_id, self._data)

    def set_locked(self, locked: bool) -> None:
        """No-op: conditions stay editable in either view mode — they change
        constantly during play, unlike the rest of the build."""
