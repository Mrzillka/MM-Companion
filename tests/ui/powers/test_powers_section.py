"""The Powers section's drag-to-group tree mutations.

Real drag-and-drop events are unreliable headless, so these drive the public mutation
seams the drop handlers delegate to (``_on_combine`` / ``_on_move`` / ``_ungroup``)
and assert on the resulting ``Character.powers`` tree.
"""

from __future__ import annotations

import pytest
from PySide6.QtCore import QEvent, QPointF, Qt, QVariantAnimation
from PySide6.QtGui import QEnterEvent, QFont, QFontMetrics
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QGridLayout, QLabel, QPushButton

from mm_companion.core import library, storage
from mm_companion.core.character import Character
from mm_companion.core.data_loader import load_game_data
from mm_companion.core.powers import (
    STRUCTURE_ARRAY,
    STRUCTURE_INDEPENDENT,
    STRUCTURE_LINKED,
    ModifierSelection,
    Power,
    PowerEffectInstance,
    PowerGroup,
)
from mm_companion.core.rules import (
    counter_rolls,
    dynamic_member_cost,
    effect_current_rank,
    effect_readout_rows,
    effect_roll_numbers,
    effect_total_cost,
    effective_size,
    ground_speed_rank,
    live_powers,
    node_cost,
    power_trait_bonuses,
)
from mm_companion.ui import theme
from mm_companion.ui.character_sheet import CharacterSheet
from mm_companion.ui.power_constructor.canvas import MODE_ARRAY_DYNAMIC
from mm_companion.ui.sections.power_parts.helpers import _share_index
from mm_companion.ui.sections.power_parts.widgets import _RankDial
from mm_companion.ui.sections.powers import (
    PowersSection,
    _DraggableCard,
    _ModeToggle,
    _RollLine,
)


def _sheet_with(*names: str) -> tuple[CharacterSheet, Character]:
    data = load_game_data()
    char = Character.new_default(data)
    for name in names:
        char.powers.append(Power(name=name, effects=[PowerEffectInstance("damage", rank=4)]))
    return CharacterSheet(data, char), char


def _names(nodes: list[object]) -> list[object]:
    """A nested list of names mirroring the tree, groups shown as ``[mode, [...]]``."""
    out: list[object] = []
    for node in nodes:
        if isinstance(node, PowerGroup):
            out.append([node.mode, _names(node.children)])
        else:
            out.append(node.name)
    return out


def test_combine_wraps_two_cards_into_a_group(qapp: QApplication) -> None:
    sheet, char = _sheet_with("Alpha", "Beta", "Gamma")
    alpha, beta = char.powers[0], char.powers[1]

    # Drop Beta onto Alpha → a new Independent group [Alpha, Beta] in Alpha's slot.
    sheet.powers._on_combine(beta.id, alpha.id)
    assert _names(char.powers) == [["independent", ["Alpha", "Beta"]], "Gamma"]


def test_combine_nests_a_group_inside_a_group(qapp: QApplication) -> None:
    sheet, char = _sheet_with("E1", "E2", "E3")
    e1, e2, e3 = char.powers
    sheet.powers._on_combine(e2.id, e1.id)  # group (E1, E2)
    group = char.powers[0]
    sheet.powers._set_group_mode(group, STRUCTURE_LINKED)

    # Drop E3 onto the whole linked group's title bar → array(linked(E1,E2), E3).
    sheet.powers._on_combine(e3.id, group.id)
    assert _names(char.powers) == [["independent", [["linked", ["E1", "E2"]], "E3"]]]


def test_move_into_a_group_adds_a_member(qapp: QApplication) -> None:
    sheet, char = _sheet_with("A", "B", "C")
    a, b, c = char.powers
    sheet.powers._on_combine(b.id, a.id)  # group [A, B]
    group = char.powers[0]

    # Drop C into the group's body (a gap at the end of its children) → it joins.
    sheet.powers._on_move(c.id, group.id, 2)
    assert _names(char.powers) == [["independent", ["A", "B", "C"]]]


def test_move_out_of_a_group_collapses_a_singleton(qapp: QApplication) -> None:
    sheet, char = _sheet_with("A", "B", "C")
    a, b, c = char.powers
    sheet.powers._on_combine(b.id, a.id)  # group [A, B]

    # Pull B back out to the top level; the group is left with one child and dissolves.
    sheet.powers._on_move(b.id, "", 2)
    assert _names(char.powers) == ["A", "C", "B"]


def test_ungroup_dissolves_but_keeps_members(qapp: QApplication) -> None:
    sheet, char = _sheet_with("A", "B", "C")
    a, b = char.powers[0], char.powers[1]
    sheet.powers._on_combine(b.id, a.id)  # group [A, B] at index 0
    group = char.powers[0]

    sheet.powers._ungroup(group)
    assert _names(char.powers) == ["A", "B", "C"]


def test_combining_a_node_into_its_own_descendant_is_rejected(qapp: QApplication) -> None:
    sheet, char = _sheet_with("A", "B")
    a, b = char.powers
    sheet.powers._on_combine(b.id, a.id)  # group [A, B]
    group = char.powers[0]
    before = _names(char.powers)

    # Dropping the whole group onto its own child A must be a no-op (no cycle).
    sheet.powers._on_combine(group.id, a.id)
    assert _names(char.powers) == before


def test_array_group_active_member_normalizes(qapp: QApplication) -> None:
    sheet, char = _sheet_with("A", "B")
    a, b = char.powers
    sheet.powers._on_combine(b.id, a.id)
    group = char.powers[0]
    sheet.powers._set_group_mode(group, STRUCTURE_ARRAY)
    # An array always has a valid active child after a structural change.
    assert group.active_child_id in {a.id, b.id}
    sheet.powers._set_array_active(group, b.id)
    assert group.active_child_id == b.id


def test_dynamic_is_the_mode_toggles_fourth_segment_not_a_per_card_switch(
    qapp: QApplication,
) -> None:
    from PySide6.QtWidgets import QCheckBox

    sheet, char = _sheet_with("A", "B")
    a, b = char.powers
    sheet.powers._on_combine(b.id, a.id)
    group = char.powers[0]

    def boxes() -> list[QCheckBox]:
        return [
            box
            for box in sheet.powers._list_host.findChildren(QCheckBox)
            if box.text() == "Dynamic"
        ]

    # No card carries a Dynamic box any more - the question is asked once, by the strip.
    sheet.powers._set_group_mode(group, STRUCTURE_ARRAY)
    assert boxes() == []
    assert not any(child.dynamic for child in group.children)

    # The fourth segment fans the flag out over every member, and Array takes it back off.
    sheet.powers._set_group_mode(group, MODE_ARRAY_DYNAMIC)
    assert group.mode == STRUCTURE_ARRAY
    assert all(child.dynamic for child in group.children)
    assert boxes() == []
    sheet.powers._set_group_mode(group, STRUCTURE_ARRAY)
    assert not any(child.dynamic for child in group.children)


def test_the_dynamic_segment_lights_for_an_array_with_any_dynamic_member(
    qapp: QApplication,
) -> None:
    """A mixed array saved while Dynamic was per-member reads as what it is."""

    sheet, char = _sheet_with("A", "B")
    a, b = char.powers
    sheet.powers._on_combine(b.id, a.id)
    group = char.powers[0]
    sheet.powers._set_group_mode(group, STRUCTURE_ARRAY)

    group.children[1].dynamic = True
    sheet.powers._rebuild_list()
    toggle = _mode_toggle(sheet.powers)
    assert [b.text() for b in toggle.findChildren(QPushButton) if b.isChecked()] == [
        "Dynamic array"
    ]


def test_the_dynamic_segment_reprices_the_array(qapp: QApplication) -> None:
    sheet, char = _sheet_with("Base", "Alt")
    base, alt = char.powers
    sheet.powers._on_combine(alt.id, base.id)
    group = char.powers[0]
    sheet.powers._set_group_mode(group, STRUCTURE_ARRAY)
    data = load_game_data()
    before = node_cost(group, data)

    # A 1-point alternate becomes a 2-point one, and the base pays an Alternate Effect
    # rank on top of its own full cost.
    sheet.powers._set_group_mode(group, MODE_ARRAY_DYNAMIC)
    assert all(child.dynamic for child in group.children)
    assert node_cost(group, data) == before + 2


def test_the_counter_menu_is_offered_only_where_something_could_be_readied(
    qapp: QApplication,
) -> None:
    data = load_game_data()
    char = Character.new_default(data)
    blast = Power(name="Blast", effects=[PowerEffectInstance("damage", rank=6)])
    armor = Power(name="Armor", effects=[PowerEffectInstance("protection", rank=6)])
    char.powers.extend([blast, armor])
    sec = _sheet_for(char).powers
    cards = {card.node_id: card for card in sec.findChildren(_DraggableCard)}

    # Countering costs no space on the card: it is a right-click menu, not a footer line.
    assert cards[blast.id].contextMenuPolicy() == Qt.ContextMenuPolicy.CustomContextMenu
    # An always-on Protection is never readied, so its card gets no menu rather than an
    # empty one.
    assert cards[armor.id].contextMenuPolicy() != Qt.ContextMenuPolicy.CustomContextMenu


def test_the_counter_menu_asks_the_roller_rather_than_rolling(qapp: QApplication) -> None:
    data = load_game_data()
    char = Character.new_default(data)
    blast = Power(
        name="Blast",
        effects=[
            PowerEffectInstance("damage", rank=6),
            PowerEffectInstance("affliction", rank=4),
        ],
    )
    char.powers.append(blast)
    sec = _sheet_for(char).powers
    card = next(c for c in sec.findChildren(_DraggableCard) if c.node_id == blast.id)

    menu = sec.card_menu(card, blast)
    # One entry per effect that could be readied, each naming which one it is — below
    # the separator that divides them from the card's Extra Effort entries.
    actions = menu.actions()
    separators = [i for i, a in enumerate(actions) if a.isSeparator()]
    # Between the Extra Effort entries and the area switch the card ends on.
    counters = actions[separators[0] + 1 : separators[1]]
    assert actions[-1].text() == "Use as an area attack"
    labels = [action.text() for action in counters]
    assert len(labels) == len(counter_rolls(blast, char, data)) == 2
    assert "Damage" in labels[0] and "+6" in labels[0]
    assert "Affliction" in labels[1] and "+4" in labels[1]

    seen: list = []
    sec.rollRequested.connect(seen.append)
    counters[0].trigger()
    # The section asks the roller, exactly as its footer lines do; it never rolls.
    assert len(seen) == 1 and seen[0].modifier == 6 and seen[0].dc is None


def _sheet_for(char: Character) -> CharacterSheet:
    return CharacterSheet(load_game_data(), char)


def test_all_instant_array_cards_are_not_clickable(qapp: QApplication) -> None:
    char = Character.new_default(load_game_data())
    a = Power(name="Bolt", effects=[PowerEffectInstance("damage", rank=6)])
    b = Power(name="Beam", effects=[PowerEffectInstance("damage", rank=4)])
    group = PowerGroup(mode=STRUCTURE_ARRAY, children=[a, b])
    char.powers.append(group)
    sec = _sheet_for(char).powers
    # Nothing in the array stands on the sheet, so there is no live member to pick.
    assert sec._activation_role(a, group) == ""
    assert sec._activation_role(b, group) == ""


def test_mixed_array_members_select_the_live_alternate(qapp: QApplication) -> None:
    char = Character.new_default(load_game_data())
    field = Power(name="Field", effects=[PowerEffectInstance("protection", rank=6)])
    bolt = Power(name="Bolt", effects=[PowerEffectInstance("damage", rank=8)])
    group = PowerGroup(mode=STRUCTURE_ARRAY, children=[field, bolt])
    char.powers.append(group)
    sec = _sheet_for(char).powers
    # Clicking either member makes it the array's live alternate — the continuous one
    # to switch it on, the instant one to use it (which drops the field).
    assert sec._activation_role(field, group) == "select"
    assert sec._activation_role(bolt, group) == "select"

    sec._on_card_clicked(bolt, group, "select")
    assert group.active_child_id == bolt.id
    # Clicking the live member again is a no-op: an array always keeps one member live.
    sec._on_card_clicked(bolt, group, "select")
    assert group.active_child_id == bolt.id


def test_clicking_a_gated_power_card_round_trips(qapp: QApplication) -> None:
    char = Character.new_default(load_game_data())
    armor = Power(
        name="Armor",
        effects=[PowerEffectInstance("protection", rank=6, flaws=[ModifierSelection("removable")])],
    )
    char.powers.append(armor)
    sec = _sheet_for(char).powers
    assert sec._activation_role(armor, None) == "toggle"
    assert sec._power_is_active(armor) is True

    sec._on_card_clicked(armor, None, "toggle")
    assert sec._power_is_active(armor) is False
    sec._on_card_clicked(armor, None, "toggle")
    assert sec._power_is_active(armor) is True


def test_a_switched_off_card_is_dimmed(qapp: QApplication) -> None:
    char = Character.new_default(load_game_data())
    armor = Power(
        name="Armor",
        effects=[PowerEffectInstance("protection", rank=6, flaws=[ModifierSelection("removable")])],
    )
    char.powers.append(armor)
    sec = _sheet_for(char).powers

    on_card = sec._render_node(armor, None)  # kept referenced so Qt doesn't free it
    assert on_card.is_clickable() is True
    assert on_card.graphicsEffect() is None  # active: full strength

    sec._set_power_active(armor, False)
    off_card = sec._render_node(armor, None)
    assert off_card.graphicsEffect() is not None  # switched off: dimmed, still readable
    assert off_card.is_clickable() is True  # ...and still the way back on

    # Back on again: the effect is dropped rather than left sitting at full opacity, so
    # a live card never pays for painting its whole subtree through an offscreen buffer.
    sec._set_power_active(armor, True)
    assert sec._render_node(armor, None).graphicsEffect() is None


def _gated_power_section() -> tuple[CharacterSheet, PowersSection, Power]:
    """A sheet holding one gated, standing power, with a real transition duration.

    The sheet is returned alongside the section because a section is only a child
    widget: drop the sheet and Python collects it, taking the cards down with it.
    """
    char = Character.new_default(load_game_data())
    armor = Power(
        name="Armor",
        effects=[PowerEffectInstance("protection", rank=6, flaws=[ModifierSelection("removable")])],
    )
    char.powers.append(armor)
    sheet = _sheet_for(char)
    sheet.powers.TRANSITION_MS = 400  # the conftest fixture zeroes it for other tests
    return sheet, sheet.powers, armor


def _transition_of(sec: PowersSection) -> QVariantAnimation:
    """The animation easing the section's one card, driven by hand.

    Stepped with ``setCurrentTime`` rather than by waiting on Qt's animation timer:
    a wait is both slow and unreliable here — under the full suite the timer can go a
    whole second without delivering a frame — while stepping is exact and immediate.
    """
    animation = sec.findChild(_DraggableCard).findChild(QVariantAnimation)
    assert animation is not None
    return animation


def test_flipping_a_card_eases_between_the_two_looks(qapp: QApplication) -> None:
    sheet, sec, armor = _gated_power_section()

    sec._set_power_active(armor, False)
    card = sec.findChild(_DraggableCard)
    # The replacement card picks up the live look its predecessor was showing, rather
    # than cutting straight to dimmed.
    assert card.off_progress() == pytest.approx(0.0)
    assert card.graphicsEffect() is None

    ease = _transition_of(sec)
    assert ease.duration() == 400
    ease.setCurrentTime(200)
    # Genuinely part-way: dimmer than live, not yet as dim as off.
    assert 0.0 < card.off_progress() < 1.0
    assert theme.metric("opacity.inactive") < card.graphicsEffect().opacity() < 1.0

    ease.setCurrentTime(ease.duration())
    assert card.off_progress() == pytest.approx(1.0)
    assert card.graphicsEffect().opacity() == pytest.approx(theme.metric("opacity.inactive"))


def test_a_toggle_mid_transition_resumes_from_what_is_on_screen(qapp: QApplication) -> None:
    sheet, sec, armor = _gated_power_section()

    sec._set_power_active(armor, False)
    _transition_of(sec).setCurrentTime(150)  # part-way out
    partial = sec.findChild(_DraggableCard).off_progress()
    assert 0.0 < partial < 1.0

    # Clicking again rebuilds the card, which must resume from where the eye left it —
    # not snap back to the look the interrupted transition was heading for.
    sec._set_power_active(armor, True)
    assert sec.findChild(_DraggableCard).off_progress() == pytest.approx(partial)


def test_only_a_switchable_card_advertises_itself(qapp: QApplication) -> None:
    char = Character.new_default(load_game_data())
    armor = Power(  # gated + standing: clickable
        name="Armor",
        effects=[PowerEffectInstance("protection", rank=6, flaws=[ModifierSelection("removable")])],
    )
    blast = Power(name="Blast", effects=[PowerEffectInstance("damage", rank=6)])  # instant: inert
    char.powers.extend([armor, blast])
    sec = _sheet_for(char).powers
    cards = {card.node_id: card for card in sec.findChildren(_DraggableCard)}

    assert "border-left" in cards[armor.id].styleSheet()
    assert "border-left" not in cards[blast.id].styleSheet()

    # Hovering confirms the target under the pointer — on a switch, and only there.
    for card in (cards[armor.id], cards[blast.id]):
        card.enterEvent(QEnterEvent(QPointF(), QPointF(), QPointF()))
    assert "background" in cards[armor.id].styleSheet()
    assert "background" not in cards[blast.id].styleSheet()

    cards[armor.id].leaveEvent(QEvent(QEvent.Type.Leave))
    assert "background" not in cards[armor.id].styleSheet()


def _enter(card: _DraggableCard) -> None:
    card.enterEvent(QEnterEvent(QPointF(), QPointF(), QPointF()))


def test_hovering_a_member_stands_its_group_down(qapp: QApplication) -> None:
    char = Character.new_default(load_game_data())
    field = Power(name="Field", effects=[PowerEffectInstance("protection", rank=6)])
    bolt = Power(name="Bolt", effects=[PowerEffectInstance("damage", rank=6)])
    array = PowerGroup(mode=STRUCTURE_ARRAY, name="Force", children=[field, bolt])
    linked = PowerGroup(
        mode=STRUCTURE_LINKED,
        name="Rig",
        children=[
            Power(
                name="Wings",
                effects=[
                    PowerEffectInstance("flight", rank=3, flaws=[ModifierSelection("removable")])
                ],
            ),
            array,
        ],
    )
    char.powers.append(linked)
    sec = _sheet_for(char).powers
    cards = {card.node_id: card for card in sec.findChildren(_DraggableCard)}

    # The Linked group is the switch, so hovering it lights it.
    _enter(cards[linked.id])
    assert cards[linked.id]._hovered is True
    # Qt sends no Leave to a widget the pointer merely moved *deeper* into, so the
    # member has to stand its ancestors down itself — otherwise the group would stay
    # lit and, being an ancestor, would light up half the block behind the member.
    _enter(cards[field.id])
    assert cards[field.id]._hovered is True
    assert cards[linked.id]._hovered is False


def test_hovering_an_inert_member_keeps_its_group_lit(qapp: QApplication) -> None:
    char = Character.new_default(load_game_data())
    wings = Power(
        name="Wings",
        effects=[PowerEffectInstance("flight", rank=3, flaws=[ModifierSelection("removable")])],
    )
    group = PowerGroup(mode=STRUCTURE_LINKED, name="Rig", children=[wings])
    char.powers.append(group)
    sec = _sheet_for(char).powers
    cards = {card.node_id: card for card in sec.findChildren(_DraggableCard)}

    # A Linked group's member has no switch of its own — its press bubbles up to the
    # group. So the highlight must stay on the group, or it would vanish exactly where
    # clicking still works.
    assert cards[wings.id].is_clickable() is False
    _enter(cards[group.id])
    _enter(cards[wings.id])
    assert cards[group.id]._hovered is True


def test_a_hovered_group_lights_its_outline_but_does_not_fill(qapp: QApplication) -> None:
    char = Character.new_default(load_game_data())
    group = PowerGroup(
        mode=STRUCTURE_LINKED,
        children=[
            Power(
                name="Wings",
                effects=[
                    PowerEffectInstance("flight", rank=3, flaws=[ModifierSelection("removable")])
                ],
            )
        ],
    )
    char.powers.append(group)
    sec = _sheet_for(char).powers
    card = next(c for c in sec.findChildren(_DraggableCard) if c.node_id == group.id)

    _enter(card)
    # A stylesheet background paints behind every child, so a filled group would wash
    # its whole subtree. Its outline carries the hover instead.
    assert "border" in card.styleSheet()
    assert "background" not in card.styleSheet()


@pytest.mark.parametrize("simple", [False, True])
def test_attack_and_area_dice_are_centred_in_their_buttons(qapp, simple):
    from mm_companion.core.rules import KIND_AREA, RollSpec
    from mm_companion.ui.cards import RollsFooter

    footer = RollsFooter(
        [
            RollSpec("+10 Attack vs. Defense", modifier=10),
            RollSpec("Area (free use): Sphere", kind=KIND_AREA),
        ],
        simple=simple,
    )
    footer.show()
    qapp.processEvents()
    dice = footer.findChildren(QLabel, "rollGlyph")
    assert len(dice) == 2
    for die in dice:
        assert die.alignment() == Qt.AlignmentFlag.AlignCenter
        assert abs(die.geometry().center().y() - die.parentWidget().rect().center().y()) <= 1
    footer.hide()


def test_a_power_that_rolls_nothing_has_no_dice_footer(qapp: QApplication) -> None:
    char = Character.new_default(load_game_data())
    armor = Power(name="Armor", effects=[PowerEffectInstance("protection", rank=6)])
    blast = Power(name="Blast", effects=[PowerEffectInstance("damage", rank=6)])
    char.powers.extend([armor, blast])
    sec = _sheet_for(char).powers
    cards = {card.node_id: card for card in sec.findChildren(_DraggableCard)}

    def rolled(card: _DraggableCard) -> list[str]:
        """The lines this card can be clicked to roll — the whole line is the target."""
        # The text label is the last of the line's own — a rollable line leads with 🎲.
        return [
            line.findChildren(QLabel, options=Qt.FindChildOption.FindDirectChildrenOnly)[-1].text()
            for line in card.findChildren(_RollLine)
            if line.is_rollable()
        ]

    # Nothing to roll, so nothing is said about it — no placeholder line, and no rule
    # above the footer that is not there.
    assert rolled(cards[armor.id]) == []
    assert sec._rolls_lines(armor) == []

    # An attack and the save it forces are two rolls, made by two people: a line each.
    attack, save = sec._rolls_lines(blast)
    assert attack == "Attack +0 vs. Defense"
    assert save.startswith("Toughness vs. ")

    # But only the attack is the wielder's to roll. The save is written down and left
    # inert — it reaches whoever makes it as a chip on the attack's history card.
    assert rolled(cards[blast.id]) == [attack]


def test_an_effects_terms_sit_beside_its_modifiers(qapp: QApplication) -> None:
    char = Character.new_default(load_game_data())
    char.powers.append(
        Power(
            name="Armor",
            effects=[
                PowerEffectInstance("protection", rank=6, flaws=[ModifierSelection("removable")])
            ],
        )
    )
    sec = _sheet_for(char).powers
    labels = {lb.text().split(":")[0]: lb for lb in sec.findChildren(QLabel)}

    # Side by side, not stacked: the modifiers column and the terms grid are the two
    # parts of one horizontal ShedBox, the modifiers first. Asserted structurally
    # rather than by geometry — nothing here is ever shown, so every widget would sit
    # at 0,0. The terms live in a TermsGridBox (it re-deals them into one column when
    # the card narrows) and the box is what drops one of the two when even that is not
    # enough — the terms first, since a rank bought with a flaw is a fact about the
    # build that appears nowhere else on the card.
    from mm_companion.ui.power_constructor.terms_grid import TermsGridBox
    from mm_companion.ui.reflow import ShedBox

    column = labels["Flaws"].parentWidget()
    body = column.parentWidget()
    terms = labels["Type"].parentWidget()
    assert isinstance(body, ShedBox)
    assert isinstance(terms, TermsGridBox)
    assert terms.parentWidget() is body

    row = body.layout()
    assert row.indexOf(column) == 0
    assert row.indexOf(terms) > 0
    assert isinstance(terms.grid, QGridLayout)
    assert body.parts == [column, terms]
    assert [body.parts[i] for i in body.shed_order] == [terms, column]


def test_card_type_sizes_ride_the_transition(qapp: QApplication) -> None:
    char = Character.new_default(load_game_data())
    char.powers.append(Power(name="Blast", effects=[PowerEffectInstance("damage", rank=6)]))
    sec = _sheet_for(char).powers
    card = sec.findChild(_DraggableCard)
    labels = {label.text(): label for label in card.findChildren(QLabel)}

    # The name and the game-term table carry their size on the QFont, never in the
    # stylesheet: a stylesheet font-size outranks the card's font and would sit the
    # switched-off transition out, leaving those two lines at full size.
    for text in ("Blast", "Type:"):
        assert "font-size" not in labels[text].styleSheet()

    before = {text: labels[text].font().pointSizeF() for text in ("Blast", "Type:")}
    card.set_off_progress(1.0)
    for text, size in before.items():
        assert labels[text].font().pointSizeF() == pytest.approx(size * 0.9)


def test_cards_still_toggle_in_the_locked_view(qapp: QApplication) -> None:
    char = Character.new_default(load_game_data())
    armor = Power(
        name="Armor",
        effects=[PowerEffectInstance("protection", rank=6, flaws=[ModifierSelection("removable")])],
    )
    char.powers.append(armor)
    sec = _sheet_for(char).powers
    sec.set_locked(True)

    # Switching a power on/off is a mid-play action, not an edit to the build, so the
    # read-only sheet keeps it — only the editing chrome goes away.
    card = sec.findChild(_DraggableCard)
    assert card is not None and card.is_clickable()
    card.clicked.emit()
    assert sec._power_is_active(armor) is False


def test_cards_show_their_game_terms_without_hovering(qapp: QApplication) -> None:
    char = Character.new_default(load_game_data())
    char.powers.append(Power(name="Blast", effects=[PowerEffectInstance("damage", rank=6)]))
    sheet = CharacterSheet(load_game_data(), char)

    labels = {label.text() for label in sheet.powers.findChildren(QLabel)}
    # The game-term table is part of the card itself, not a tooltip.
    assert {"Type:", "Range:", "Action:", "Duration:"} <= labels


def test_linked_group_one_toggle_drops_a_permanent_member(qapp: QApplication) -> None:
    data = load_game_data()
    char = Character.new_default(data)
    might = Power(  # permanent, ungated Enhanced Trait
        name="Might",
        effects=[PowerEffectInstance("enhanced_trait", rank=3, config={"target": "STR"})],
    )
    flight = Power(name="Flight", effects=[PowerEffectInstance("flight", rank=2)])  # sustained
    group = PowerGroup(mode=STRUCTURE_LINKED, children=[might, flight])
    char.powers.append(group)
    sec = _sheet_for(char).powers

    assert sec._node_is_gateable(group) is True  # the sustained member can be turned off
    assert sec._node_has_standing(group) is True
    assert sec._group_is_active(group) is True
    assert power_trait_bonuses(char, data)["ability"]["STR"].amount == 3

    sec._set_group_active(group, False)  # the one group toggle turns everything off
    assert sec._group_is_active(group) is False
    # Even the permanent member's boost drops when the linked group is switched off.
    assert power_trait_bonuses(char, data)["ability"].get("STR") is None

    sec._set_group_active(group, True)
    assert power_trait_bonuses(char, data)["ability"]["STR"].amount == 3


def test_inactive_linked_group_disables_nested_member_cards(qapp: QApplication) -> None:
    data = load_game_data()
    char = Character.new_default(data)
    # A linked group holding a mixed array (so its members are clickable selectors) plus
    # a sustained power that makes the group gateable.
    field = Power(name="Field", effects=[PowerEffectInstance("protection", rank=6)])
    bolt = Power(name="Bolt", effects=[PowerEffectInstance("damage", rank=8)])
    arr = PowerGroup(mode=STRUCTURE_ARRAY, children=[field, bolt])
    flight = Power(name="Flight", effects=[PowerEffectInstance("flight", rank=2)])
    linked = PowerGroup(mode=STRUCTURE_LINKED, children=[arr, flight])
    char.powers.append(linked)
    sec = _sheet_for(char).powers

    def nested_member_cards(card: object) -> list[object]:
        cards = [c for c in card.findChildren(_DraggableCard) if c.node_id in (field.id, bolt.id)]
        assert len(cards) == 2  # both array members are rendered inside the group
        return cards

    on_card = sec._render_node(linked, None)  # kept referenced so Qt doesn't free it
    assert all(c.is_clickable() for c in nested_member_cards(on_card))

    sec._set_group_active(linked, False)
    off_card = sec._render_node(linked, None)
    # With the group switched off the nested members can no longer be re-activated.
    assert not any(c.is_clickable() for c in nested_member_cards(off_card))


def _effect_array_sheet(qapp: QApplication):
    from mm_companion.ui.character_sheet import CharacterSheet as _Sheet

    data = load_game_data()
    char = Character.new_default(data)
    power = Power(
        name="Elemental Command",
        structure=STRUCTURE_ARRAY,
        effects=[
            PowerEffectInstance("protection", rank=10),
            PowerEffectInstance("flight", rank=6),
        ],
    )
    char.powers.append(power)
    return _Sheet(data, char), char, power


def test_an_array_power_gets_a_picker_for_the_effect_it_is_using(qapp: QApplication) -> None:
    from mm_companion.ui.sections.power_parts.widgets import _EffectSelector

    sheet, _char, power = _effect_array_sheet(qapp)
    (selector,) = sheet.powers.findChildren(_EffectSelector)
    # Seeded on the base — Flight 6 costs 12 to the Protection's 10 — not on the first
    # effect that happens to have been dropped on the canvas.
    assert selector._combo.currentText() == "Flight 6"
    assert [selector._combo.itemText(i) for i in range(selector._combo.count())] == [
        "Protection 10",
        "Flight 6",
    ]


def test_picking_an_effect_is_runtime_not_a_build_change(qapp: QApplication) -> None:
    from mm_companion.ui.sections.power_parts.widgets import _EffectSelector

    sheet, _char, power = _effect_array_sheet(qapp)
    runtime: list[int] = []
    changed: list[int] = []
    sheet.powers.runtimeChanged.connect(lambda: runtime.append(1))
    sheet.powers.changed.connect(lambda: changed.append(1))

    sheet.powers.findChildren(_EffectSelector)[0]._combo.setCurrentIndex(0)
    assert power.active_effect == 0
    # Which alternate you are using is a play action, so it never marks the *build* as
    # having moved — the same bargain the rank dial and the array-member click strike.
    assert runtime and not changed


def test_only_an_array_power_gets_the_picker(qapp: QApplication) -> None:
    from mm_companion.ui.sections.power_parts.widgets import _EffectSelector

    sheet, _char, power = _effect_array_sheet(qapp)
    power.structure = STRUCTURE_INDEPENDENT
    sheet.powers.refresh()
    assert not sheet.powers.findChildren(_EffectSelector)

    # ...and neither does an array of one, which pools nothing.
    power.structure = STRUCTURE_ARRAY
    del power.effects[1]
    sheet.powers.refresh()
    assert not sheet.powers.findChildren(_EffectSelector)


def test_the_effect_picker_survives_the_lock(qapp: QApplication) -> None:
    from mm_companion.ui.sections.power_parts.widgets import _EffectSelector

    sheet, _char, _power = _effect_array_sheet(qapp)
    sheet.set_locked(True)
    (selector,) = sheet.powers.findChildren(_EffectSelector)
    assert not selector._combo.testAttribute(
        Qt.WidgetAttribute.WA_TransparentForMouseEvents
    ), "choosing an alternate mid-play is not a build edit"


def test_a_power_stunt_is_refused_a_group(qapp: QApplication) -> None:
    data = load_game_data()
    char = Character.new_default(data)
    blast = Power(name="Fire Blast", effects=[PowerEffectInstance("damage", rank=10)])
    bolt = Power(name="Ice Bolt", effects=[PowerEffectInstance("damage", rank=6)])
    stunt = Power(name="Flame Shield", effects=[PowerEffectInstance("protection", rank=8)])
    stunt.stunt_of = blast.id
    char.powers.extend([blast, bolt, stunt])
    sheet = CharacterSheet(data, char)
    sec = sheet.powers

    # A stunt costs 0, which inside an array makes it the cheapest member by definition
    # — moving the base, the pool and every other member's flat price. And it is never
    # saved, so the group would come back a member short.
    sec._on_combine(stunt.id, blast.id)
    assert [node.id for node in char.powers] == [blast.id, bolt.id, stunt.id]
    # Neither direction: grouping something *onto* a stunt is the same drop.
    sec._on_combine(bolt.id, stunt.id)
    assert [node.id for node in char.powers] == [blast.id, bolt.id, stunt.id]

    # An ordinary pair still groups, and the stunt is refused the group that results.
    sec._on_combine(bolt.id, blast.id)
    group = next(node for node in char.powers if isinstance(node, PowerGroup))
    sec._on_move(stunt.id, group.id, 0)
    assert [child.id for child in group.children] == [blast.id, bolt.id]
    assert stunt in char.powers

    # Reordering it at the top level is untouched — that is where a stunt belongs.
    sec._on_move(stunt.id, "", 0)
    assert char.powers[0] is stunt


def test_the_group_list_shows_the_refusal_rather_than_swallowing_it(
    qapp: QApplication,
) -> None:
    data = load_game_data()
    char = Character.new_default(data)
    blast = Power(name="Fire Blast", effects=[PowerEffectInstance("damage", rank=10)])
    stunt = Power(name="Flame Shield", effects=[PowerEffectInstance("protection", rank=8)])
    stunt.stunt_of = blast.id
    char.powers.append(PowerGroup(mode=STRUCTURE_INDEPENDENT, children=[blast]))
    char.powers.append(stunt)
    sec = CharacterSheet(data, char).powers

    # The admission rule a group's NodeList is built with, so a refused drag is washed
    # red instead of accepted and quietly dropped on the floor.
    assert sec._groupable(blast.id)
    assert not sec._groupable(stunt.id)
    assert not sec._groupable("no such node")


def test_a_broken_build_warns_on_its_card_not_only_in_the_constructor(
    qapp: QApplication,
) -> None:
    from PySide6.QtWidgets import QPushButton

    data = load_game_data()
    char = Character.new_default(data)
    # A Concealment 2 that has spent six of its ranks on senses, and an Affliction whose
    # Transformed condition imposes an effect four times dearer than the Affliction is.
    # Both are constructor-only checks: before the shared POWER_CHECKS registry the card
    # showed Power Level breaches and a stunt's ceiling and nothing else, so a character
    # built under a different ruleset carried these with no marker on the sheet at all.
    hidden = PowerEffectInstance(
        "concealment",
        rank=2,
        config={"senses": [{"id": "sight", "tier": 2}, {"id": "hearing", "tier": 2}]},
    )
    curse = PowerEffectInstance(
        "affliction",
        rank=2,
        config={
            "resistance": "Will",
            "degree3": "transformed",
            "imposedEffect": "flight",
            "imposedRank": 20,
        },
    )
    char.powers.append(Power(name="Vanish", effects=[hidden]))
    char.powers.append(Power(name="Hex", effects=[curse]))

    sheet = CharacterSheet(data, char)
    warnings = [
        lbl for lbl in sheet.powers.findChildren(QPushButton) if lbl.text() == "Power warning"
    ]
    assert len(warnings) == 2
    tips = " ".join(w.toolTip() for w in warnings)
    # A Concealment saved at 2 when its senses buy 6 (as the old budget allowed).
    assert "come to 6 ranks but it is saved at 2" in tips
    assert "imposed" in tips.lower()  # the unaffordable Transformed effect


def test_the_card_and_the_constructor_read_the_same_checks(qapp: QApplication) -> None:
    from PySide6.QtWidgets import QPushButton

    from mm_companion.ui.power_constructor import PowerConstructorWindow

    data = load_game_data()
    char = Character.new_default(data)
    # An Affliction nobody has finished: no resistance, no conditions.
    effect = PowerEffectInstance("affliction", rank=4)
    power = Power(name="Hex", effects=[effect])
    char.powers.append(power)

    sheet = CharacterSheet(data, char)
    (warning,) = [
        lbl for lbl in sheet.powers.findChildren(QPushButton) if lbl.text() == "Power warning"
    ]

    window = PowerConstructorWindow(data, character=char, power=power)
    # The card lists every sentence; the constructor puts the same ones behind a headline
    # naming which checks failed. Neither can gain or lose one without the other.
    assert window._warning.isVisible() or window._warning.toolTip()
    assert window._warning.toolTip() == warning.toolTip()
    assert "Unfinished" in window._warning.text()
    window.close()


def test_homerule_power_shows_the_badge(qapp: QApplication) -> None:
    from PySide6.QtWidgets import QLabel

    data = load_game_data()
    char = Character.new_default(data)
    plain = Power(name="Blast", effects=[PowerEffectInstance("damage", rank=4)])
    effect = PowerEffectInstance("damage", rank=4)
    effect.overrides["range"] = {"value": "Planetary", "order": "after"}
    homebrew = Power(name="Homebrew", effects=[effect])
    char.powers.extend([plain, homebrew])

    sheet = CharacterSheet(data, char)
    badges = [lbl for lbl in sheet.powers.findChildren(QLabel) if lbl.text() == "⌂"]
    # Exactly one card (the homerule one) carries the badge.
    assert len(badges) == 1
    assert "homerule" in badges[0].toolTip().lower()


def test_linked_group_drives_members_through_an_intervening_subgroup(
    qapp: QApplication,
) -> None:
    """Dragging one card onto another always makes an *Independent* group, so a Linked
    group's members are routinely one level deeper than the group. They must still
    switch as one rather than sprouting their own switches."""
    from mm_companion.core.powers import STRUCTURE_INDEPENDENT

    data = load_game_data()
    char = Character.new_default(data)
    flight = Power(name="Flight", effects=[PowerEffectInstance("flight", rank=4)])
    shield = Power(name="Shield", effects=[PowerEffectInstance("protection", rank=6)])
    inner = PowerGroup(mode=STRUCTURE_INDEPENDENT, children=[flight, shield])
    glow = Power(name="Glow", effects=[PowerEffectInstance("protection", rank=2)])
    linked = PowerGroup(mode=STRUCTURE_LINKED, children=[inner, glow])
    char.powers.append(linked)
    sec = _sheet_for(char).powers

    # The group owns the switch; nothing beneath it does — not the sub-group and not
    # the leaves inside the sub-group.
    assert sec._activation_role(linked, None) == "toggle"
    assert sec._activation_role(inner, linked) == ""
    assert sec._activation_role(flight, inner) == ""
    assert sec._activation_role(glow, linked) == ""

    # And a nested leaf's activation set is every leaf under the linked group.
    assert sorted(p.name for p in sec._linked_activation_set(flight)) == [
        "Flight",
        "Glow",
        "Shield",
    ]

    # Flipping the group takes the nested members with it.
    sec._set_group_active(linked, False)
    assert not any(p.activated for p in (flight, shield, glow))


def test_a_linked_group_nested_in_another_switches_from_the_outermost(
    qapp: QApplication,
) -> None:
    data = load_game_data()
    char = Character.new_default(data)
    # Flight is sustained, so it carries a runtime gate and the group is switchable.
    a = Power(name="A", effects=[PowerEffectInstance("flight", rank=2)])
    b = Power(name="B", effects=[PowerEffectInstance("flight", rank=2)])
    inner = PowerGroup(mode=STRUCTURE_LINKED, children=[a, b])
    c = Power(name="C", effects=[PowerEffectInstance("flight", rank=2)])
    outer = PowerGroup(mode=STRUCTURE_LINKED, children=[inner, c])
    char.powers.append(outer)
    sec = _sheet_for(char).powers

    assert sec._activation_role(outer, None) == "toggle"
    assert sec._activation_role(inner, outer) == ""  # the inner group defers outward
    assert sorted(p.name for p in sec._linked_activation_set(a)) == ["A", "B", "C"]


def test_a_top_level_power_keeps_its_own_switch(qapp: QApplication) -> None:
    """The ancestor walk must not make an ungrouped power inert."""
    data = load_game_data()
    char = Character.new_default(data)
    flight = Power(name="Flight", effects=[PowerEffectInstance("flight", rank=4)])
    char.powers.append(flight)
    sec = _sheet_for(char).powers

    assert sec._activation_role(flight, None) == "toggle"
    assert sec._linked_activation_set(flight) == [flight]


# -- a group's mode is readable ------------------------------------------------


def _grouped_sheet(mode: str) -> tuple[CharacterSheet, PowerGroup]:
    """A sheet holding one group of two powers, in *mode*."""
    sheet, char = _sheet_with("A", "B")
    first, second = char.powers
    sheet.powers._on_combine(second.id, first.id)
    group = char.powers[0]
    sheet.powers._set_group_mode(group, mode)
    return sheet, group


def _mode_toggle(sec: PowersSection) -> _ModeToggle:
    toggle = sec.findChild(_ModeToggle)
    assert toggle is not None
    return toggle


def test_group_header_does_not_hold_every_power_card_open(qapp: QApplication) -> None:
    sheet, _ = _grouped_sheet(STRUCTURE_ARRAY)
    sheet.float_block("powers")
    window = sheet._canvas.block_window("powers")
    try:
        for width in (420, 240, 800):
            window.resize(width, 320)
            for _ in range(10):
                qapp.processEvents()
            section = sheet.powers
            assert section.width() <= section.parentWidget().width()
            toggle = _mode_toggle(section)
            buttons = toggle.findChildren(QPushButton)
            assert all(toggle.rect().contains(button.geometry()) for button in buttons)
            assert toggle.parentWidget().rect().contains(toggle.geometry())
            if width == 800:
                assert len({button.y() for button in buttons}) == 1
    finally:
        sheet.hide_block("powers")


@pytest.mark.parametrize("preset", ["classic", "slate-dark", "parchment-light", "crimson-gold"])
def test_a_group_card_states_which_mode_is_lit(qapp: QApplication, preset: str) -> None:
    """The regression: the lit segment painted exactly like its two neighbours.

    A styled preset states ``QPushButton``'s box in the application sheet, which
    makes ``QStyleSheetStyle`` take the box over and stop painting the platform's
    checked panel — and no ``:checked`` rule replaced it. Classic states no widget
    chrome at all, so an app-level rule could not fix it for every preset either.
    The switch therefore says what "lit" looks like itself, under all of them.
    """
    theme.set_active_theme(preset)
    sheet, _group = _grouped_sheet(STRUCTURE_ARRAY)

    toggle = _mode_toggle(sheet.powers)
    assert [b.text() for b in toggle.findChildren(QPushButton) if b.isChecked()] == ["Array"]
    lit = toggle.styleSheet().split("QPushButton:checked")
    assert len(lit) == 2, "the widget must state its own checked look"
    assert "background:" in lit[1]


def test_a_lit_segment_has_room_for_its_bolder_label(qapp: QApplication) -> None:
    """ "Independent" came out as "Independen" the moment it was the mode in force.

    The lit segment is bold and the rest are not, so a width taken from the resting
    font is a few pixels short of the label it has to hold. Every segment carries
    the same allowance, which also stops the strip re-widthing as the mode changes.
    """
    sheet, group = _grouped_sheet(STRUCTURE_INDEPENDENT)
    toggle = _mode_toggle(sheet.powers)

    for button in toggle.findChildren(QPushButton):
        bold = QFont(button.font())
        bold.setBold(True)
        assert button.minimumWidth() > QFontMetrics(bold).horizontalAdvance(button.text())

    widths = {}
    for mode in (STRUCTURE_INDEPENDENT, STRUCTURE_ARRAY, STRUCTURE_LINKED):
        sheet.powers._set_group_mode(group, mode)
        toggle = _mode_toggle(sheet.powers)
        widths[mode] = [b.minimumWidth() for b in toggle.findChildren(QPushButton)]
    assert len(set(map(tuple, widths.values()))) == 1


def test_the_locked_group_card_keeps_the_mode_and_drops_the_switch(qapp: QApplication) -> None:
    """Locking is not ``setEnabled(False)`` — a greyed strip of three reads as nothing.

    The unlit segments go instead, leaving the lit one as a static chip naming the
    mode, transparent to the mouse so the click falls through to the group card,
    which is the switch.
    """
    sheet, _group = _grouped_sheet(STRUCTURE_LINKED)

    sheet.powers.set_locked(True)
    toggle = _mode_toggle(sheet.powers)
    shown = [b for b in toggle.findChildren(QPushButton) if not b.isHidden()]
    assert [b.text() for b in shown] == ["Linked"]
    assert shown[0].isEnabled()
    assert shown[0].testAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)

    sheet.powers.set_locked(False)
    toggle = _mode_toggle(sheet.powers)
    shown = [b for b in toggle.findChildren(QPushButton) if not b.isHidden()]
    assert [b.text() for b in shown] == [
        "Independent",
        "Array",
        "Dynamic array",
        "Linked",
    ]
    assert not shown[0].testAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)


# -- the size ladder -----------------------------------------------------------


def _size_sheet(rank: int = 3, *, effect: str = "growth", size: str = "Medium"):
    """A sheet holding one size power, and that power."""
    data = load_game_data()
    char = Character.new_default(data)
    char.characteristics["size"] = size
    power = Power(name="Giant Form", effects=[PowerEffectInstance(effect, rank=rank)])
    char.powers.append(power)
    return CharacterSheet(data, char), char, power


def _dial(sec: PowersSection) -> _RankDial:
    dial = sec.findChild(_RankDial)
    assert dial is not None
    return dial


def _dial_state(sec: PowersSection) -> tuple[int, int, str]:
    """``(value, maximum, label)`` — where the dial is, how far it goes, what that is."""
    dial = _dial(sec)
    return dial.value(), dial.ceiling(), dial._label_for(dial.value())


def _dial_labels(sec: PowersSection) -> list[str]:
    """What every notch of the dial reads, from Off upwards."""
    dial = _dial(sec)
    return [dial._label_for(rank) for rank in range(dial.ceiling() + 1)]


def _turn(sec: PowersSection, rank: int) -> None:
    """Pick a notch the way a click on its pip (or the Off chip, at zero) does."""
    _dial(sec).pick(rank)


def test_a_growth_card_carries_a_dial_named_by_size(qapp: QApplication) -> None:
    """Notched by the size reached, not the rank paid — and standing at the top."""
    sheet, _char, _power = _size_sheet(3)

    assert _dial_state(sheet.powers) == (3, 3, "Gargantuan")
    assert _dial_labels(sheet.powers) == ["Off", "Large", "Huge", "Gargantuan"]


def test_turning_the_dial_moves_the_sheet_and_the_card(qapp: QApplication) -> None:
    sheet, char, power = _size_sheet(3)
    data = load_game_data()

    _turn(sheet.powers, 2)

    assert power.effects[0].current_rank == 2
    assert effective_size(char, data) == "Huge"
    # The card is rebuilt from the model, so the new dial agrees with it.
    assert _dial_state(sheet.powers) == (2, 3, "Huge")


def test_the_dial_wakes_a_dormant_power_at_that_notch(qapp: QApplication) -> None:
    """One gesture from off to Huge, rather than on-at-full then down to Huge."""
    sheet, char, power = _size_sheet(3)
    data = load_game_data()
    sheet.powers._set_power_active(power, False)

    assert _dial_state(sheet.powers) == (0, 3, "Off")

    _turn(sheet.powers, 2)
    assert power.activated and power.effects[0].toggled_on
    assert effective_size(char, data) == "Huge"


def test_the_dial_is_a_runtime_change_that_still_marks_the_sheet_dirty(
    qapp: QApplication,
) -> None:
    """Like every other card switch — and, like them, saved with the build.

    It stays a *runtime* signal (``changed`` is for build edits, and the dial re-derives
    rather than re-costing), but where it stands is in the save now, so the sheet has to
    know it has something unwritten or closing the window would drop it.
    """
    sheet, _char, _power = _size_sheet(3)
    edits: list[int] = []
    runtime: list[int] = []
    dirtied: list[int] = []
    sheet.powers.changed.connect(lambda: edits.append(1))
    sheet.powers.runtimeChanged.connect(lambda: runtime.append(1))
    sheet.edited.connect(lambda: dirtied.append(1))

    _turn(sheet.powers, 1)

    assert edits == []
    assert runtime == [1]
    assert dirtied


def test_a_notch_picked_on_the_card_survives_a_save_and_a_reopen(
    qapp: QApplication, tmp_path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The reported bug, end to end: dial to Large, save, open the file again.

    The two halves are tested apart (the flag round-trips in ``tests/core/test_powers.py``,
    the gesture is above), and this is the one that says the user's actual sequence
    works — the sheet writes what the card is showing.
    """
    monkeypatch.setenv(storage.HOME_ENV_VAR, str(tmp_path))
    sheet, char, _power = _size_sheet(3)
    char.profile["hero_name"] = "Colossus"

    _turn(sheet.powers, 1)
    reopened = library.load_character(library.save_character(char))

    assert reopened.powers[0].effects[0].current_rank == 1
    assert effective_size(reopened, load_game_data()) == "Large"


def test_the_dial_stays_live_in_the_locked_sheet(qapp: QApplication) -> None:
    """How big you are standing there is a play action, not a build edit."""
    sheet, char, power = _size_sheet(3)
    data = load_game_data()
    sheet.set_locked(True)

    _turn(sheet.powers, 1)
    assert effective_size(char, data) == "Large"


def test_a_single_rank_size_power_gets_no_dial(qapp: QApplication) -> None:
    """A Growth 1's one notch *is* the card's own switch; a dial would be a second one."""
    sheet, _char, _power = _size_sheet(1)

    assert sheet.powers.findChild(_RankDial) is None


def test_a_power_that_changes_no_size_gets_no_dial_unless_it_asks(
    qapp: QApplication,
) -> None:
    sheet, _char = _sheet_with("Blast")

    assert sheet.powers.findChild(_RankDial) is None


def test_an_effect_that_asks_for_a_dial_gets_one_named_by_rank(qapp: QApplication) -> None:
    """The constructor's *Add a rank slider*: a Damage 10 can be fired at 5."""
    data = load_game_data()
    char = Character.new_default(data)
    power = Power(name="Blast", effects=[PowerEffectInstance("damage", rank=10, rank_dial=True)])
    char.powers.append(power)
    sec = _sheet_for(char).powers

    assert _dial_state(sec) == (10, 10, "Rank 10")
    _turn(sec, 5)
    assert power.effects[0].current_rank == 5
    assert _dial_state(sec) == (5, 10, "Rank 5")


def test_a_dialled_effect_forces_a_smaller_save(qapp: QApplication) -> None:
    """The point of the dial: pulling a punch really does land softer."""
    data = load_game_data()
    char = Character.new_default(data)
    power = Power(name="Blast", effects=[PowerEffectInstance("damage", rank=10, rank_dial=True)])
    char.powers.append(power)
    sec = _sheet_for(char).powers
    effect = power.effects[0]

    assert effect_roll_numbers(effect, data, char).dc == 20
    _turn(sec, 5)
    assert effect_roll_numbers(effect, data, char).dc == 15
    # And it is still worth what it was bought at — dialling down refunds nothing.
    assert effect_total_cost(effect, data, char) == 10


def test_the_card_readout_follows_the_dial(qapp: QApplication) -> None:
    """The card's Size row and the sheet's Size line must never name two sizes."""
    sheet, char, power = _size_sheet(3)
    data = load_game_data()

    _turn(sheet.powers, 1)

    row = next(r for r in effect_readout_rows(power.effects[0], data, char) if r.key == "size")
    assert row.value == "Large" == effective_size(char, data)


def test_a_dial_inside_a_switched_off_linked_group_is_a_read_out(qapp: QApplication) -> None:
    """Visible — it still says where the power is set — but not a control.

    Never ``setEnabled(False)``: nothing in this app greys a control out, so the slider
    goes transparent to the mouse and the click falls through to the card.
    """
    data = load_game_data()
    char = Character.new_default(data)
    growth = Power(name="Giant Form", effects=[PowerEffectInstance("growth", rank=3)])
    flight = Power(name="Flight", effects=[PowerEffectInstance("flight", rank=4)])
    char.powers.append(PowerGroup(mode=STRUCTURE_LINKED, children=[growth, flight]))
    sec = _sheet_for(char).powers
    sec._set_group_active(char.powers[0], False)

    dial = _dial(sec)
    assert _dial_labels(sec) == ["Off", "Large", "Huge", "Gargantuan"]
    assert dial._pips.isEnabled()
    assert dial._pips.testAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)


def test_the_dial_makes_an_array_member_the_live_alternate(qapp: QApplication) -> None:
    """Turning the dial does whatever clicking the card would, then lands on that notch."""
    data = load_game_data()
    char = Character.new_default(data)
    growth = Power(name="Giant Form", effects=[PowerEffectInstance("growth", rank=3)])
    flight = Power(name="Flight", effects=[PowerEffectInstance("flight", rank=4)])
    group = PowerGroup(mode=STRUCTURE_ARRAY, children=[flight, growth], active_child_id=flight.id)
    char.powers.append(group)
    sec = _sheet_for(char).powers

    assert _dial_state(sec) == (0, 3, "Off")
    _turn(sec, 2)

    assert group.active_child_id == growth.id
    assert effective_size(char, data) == "Huge"


def test_dialling_back_to_zero_switches_the_power_off(qapp: QApplication) -> None:
    """Zero is the card's own click — the dial is a whole control, not a one-way one."""
    sheet, char, power = _size_sheet(3)
    data = load_game_data()

    _turn(sheet.powers, 2)
    assert effective_size(char, data) == "Huge"

    _turn(sheet.powers, 0)
    assert effective_size(char, data) == "Medium"
    assert not power.activated
    assert _dial_state(sheet.powers) == (0, 3, "Off")

    # And the notch is remembered, so turning it up again comes back to Huge.
    _turn(sheet.powers, 2)
    assert effective_size(char, data) == "Huge"


def test_zeroing_an_array_alternate_is_a_no_op(qapp: QApplication) -> None:
    """An array always keeps exactly one live member, so its dial must not switch off."""
    data = load_game_data()
    char = Character.new_default(data)
    growth = Power(name="Giant Form", effects=[PowerEffectInstance("growth", rank=3)])
    flight = Power(name="Flight", effects=[PowerEffectInstance("flight", rank=4)])
    group = PowerGroup(mode=STRUCTURE_ARRAY, children=[growth, flight], active_child_id=growth.id)
    char.powers.append(group)
    sec = _sheet_for(char).powers

    _turn(sec, 0)

    assert group.active_child_id == growth.id
    assert effective_size(char, data) == "Gargantuan"


def test_ranks_the_size_table_clamps_repeat_their_category(qapp: QApplication) -> None:
    """A Growth 6 on a Gargantuan hero really does spend five ranks at Awesome.

    The dial has a notch per rank rather than per rung, so it can stop wherever the
    player puts it; the label simply repeats where the table ran out.
    """
    sheet, char, power = _size_sheet(6, size="Gargantuan")
    data = load_game_data()

    assert _dial_labels(sheet.powers) == ["Off", "Colossal"] + ["Awesome"] * 5
    assert power.effects[0].current_rank is None  # standing at full rank

    _turn(sheet.powers, 0)
    assert effective_size(char, data) == "Gargantuan"  # switched off, back to its own size


def test_turning_the_dial_leaves_the_page_where_it_was(qapp: QApplication) -> None:
    """The regression: the sheet jumped away from the card that was just used.

    Every runtime setter rebuilds the whole card tree, so the block is briefly empty —
    and whatever held focus inside it is destroyed, handing focus to a widget in some
    other block, which a ``QScrollArea`` then scrolls into view. Forced here, because
    the slider itself is ``NoFocus`` precisely so it cannot happen by hand.
    """
    from mm_companion.ui.main_window import MainWindow

    win = MainWindow(locked=False)
    char = win._sheet.character
    for index in range(8):
        char.powers.append(
            Power(name=f"Giant {index}", effects=[PowerEffectInstance("growth", rank=3)])
        )
    win._sheet.powers.refresh()
    win.resize(900, 700)
    win.show()
    for _ in range(12):
        qapp.processEvents()

    bar = win._sheet._scroll.verticalScrollBar()
    bar.setValue(bar.maximum() // 2)
    for _ in range(6):
        qapp.processEvents()
    before = bar.value()
    assert before > 0, "the page has to be scrollable for this to mean anything"

    win._sheet.powers.findChildren(_RankDial)[-1].pick(2)
    for _ in range(10):
        qapp.processEvents()

    assert bar.value() == before
    assert char.powers[-1].effects[0].current_rank == 2  # and the gesture still landed


def test_the_dial_never_takes_focus(qapp: QApplication) -> None:
    """The cause-level half: the slider is destroyed by its own commit, so focus on it
    could only ever be handed to another block — which is what moved the page."""
    sheet, _char, _power = _size_sheet(3)

    dial = _dial(sheet.powers)
    assert dial._pips.focusPolicy() == Qt.FocusPolicy.NoFocus


def test_hovering_a_pip_names_it_and_commits_nothing(qapp: QApplication) -> None:
    """Hover is a preview: the label reads the notch under the pointer, the model waits.

    Only a click reaches the section — which is what makes a rebuild-per-commit
    survivable — and leaving the scale puts the label back on the notch held.
    """
    sheet, _char, power = _size_sheet(3)
    dial = _dial(sheet.powers)
    committed: list[int] = []
    dial.rankPicked.connect(committed.append)

    dial._pips.hovered.emit(1)
    assert dial._value.text() == "Large"
    assert committed == []
    assert power.effects[0].current_rank is None  # nothing written

    dial._pips.hovered.emit(-1)
    assert dial._value.text() == "Gargantuan"


def _click_pip(sec: PowersSection, notch: int) -> None:
    """A real press and release on pip *notch* (1-based) of the section's first dial."""
    pips = _dial(sec)._pips
    pips.resize(pips.sizeHint())
    centre = pips._rects()[notch - 1].center().toPoint()
    QTest.mouseClick(pips, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, centre)


def test_clicking_a_pip_picks_that_notch(qapp: QApplication) -> None:
    """A click on the second pip holds the Growth at Huge."""
    sheet, _char, power = _size_sheet(3)
    _click_pip(sheet.powers, 2)

    assert power.effects[0].current_rank == 2
    assert _dial_state(sheet.powers) == (2, 3, "Huge")


def test_clicking_the_last_lit_pip_puts_it_out(qapp: QApplication) -> None:
    """There is no Off button: the last lit pip steps down a rank, and at 1 goes off."""
    sheet, _char, power = _size_sheet(3)
    _click_pip(sheet.powers, 3)  # standing at Gargantuan
    assert _dial_state(sheet.powers) == (2, 3, "Huge")

    _click_pip(sheet.powers, 1)
    _click_pip(sheet.powers, 1)
    assert _dial_state(sheet.powers) == (0, 3, "Off")
    assert not sheet.powers._power_is_active(power)


def test_hovering_the_last_lit_pip_names_the_rank_below(qapp: QApplication) -> None:
    sheet, _char, _power = _size_sheet(3)
    pips = _dial(sheet.powers)._pips
    hovered: list[int] = []
    pips.hovered.connect(hovered.append)
    pips._set_hover(3)
    pips._set_hover(1)

    assert hovered == [2, 1]


def test_a_scale_with_repeating_names_is_grouped_by_them(qapp: QApplication) -> None:
    """Groups split where a repeating name changes, and nowhere on a plain rank ladder."""
    from mm_companion.ui.rank_pips import RankPips

    sizes = RankPips(5, 0, {1: "Large", 2: "Large", 3: "Huge", 4: "Huge", 5: "Gargantuan"})
    assert sizes._breaks == {3, 5}
    ranks = RankPips(4, 0, {1: "Rank 1", 2: "Rank 2", 3: "Rank 3", 4: "Rank 4"})
    assert ranks._breaks == set()


# --- the Dynamic point pool -----------------------------------------------------------


def _pool_array(qapp: QApplication) -> tuple[CharacterSheet, Character, PowerGroup]:
    """A Dynamic Protection 8 (8 PP) beside a Dynamic Flight 3 (6 PP), so 8 is the pool."""

    char = Character.new_default(load_game_data())
    armour = Power(name="Force Field", effects=[PowerEffectInstance("protection", rank=8)])
    flight = Power(name="Flight", effects=[PowerEffectInstance("flight", rank=3)])
    group = PowerGroup(mode=STRUCTURE_ARRAY, children=[armour, flight])
    armour.dynamic = flight.dynamic = True
    char.powers.append(group)
    return _sheet_for(char), char, group


def _share_dials(sec: PowersSection) -> list[_RankDial]:
    """Every Dynamic-share slider on the board — the split's only control now.

    A share dial's label always prices the notch in points, whatever its caption says:
    a Dynamic member's slider *is* its rank slider, so it is captioned "Size" on a Growth
    and "Rank" on a Flight rather than announcing the machinery behind it.
    """

    return [
        d
        for d in sec._list_host.findChildren(_RankDial)
        if any("PP" in text for text in d._labels.values())
    ]


def test_a_share_dial_appears_only_on_a_dynamic_member_of_an_array(
    qapp: QApplication,
) -> None:
    sheet, _char, group = _pool_array(qapp)
    group.children[0].dynamic_points = 4
    group.children[1].dynamic_points = 2
    sheet.powers._rebuild_list()
    assert len(_share_dials(sheet.powers)) == 2

    # Nothing Dynamic, nothing to share.
    sheet.powers._set_group_mode(group, STRUCTURE_ARRAY)
    assert _share_dials(sheet.powers) == []

    # Nor outside an array: the pool is an array's, and only an array has one.
    sheet.powers._set_group_mode(group, MODE_ARRAY_DYNAMIC)
    sheet.powers._set_group_mode(group, STRUCTURE_LINKED)
    assert _share_dials(sheet.powers) == []


def test_the_share_dial_survives_the_lock_because_it_is_a_free_action(
    qapp: QApplication,
) -> None:
    """Deciding the split happens at the table (p101), so it is not build chrome."""

    sheet, _char, group = _pool_array(qapp)
    group.children[0].dynamic_points = 4
    group.children[1].dynamic_points = 2
    sheet.set_locked(True)
    assert len(_share_dials(sheet.powers)) == 2


def test_the_share_dials_groove_is_its_whole_ladder_however_little_is_left(
    qapp: QApplication,
) -> None:
    """The range is the member's own ranks; only the reachable ceiling follows the pool.

    Bounding the range instead made a member's groove a function of everyone else's
    allocation, so moving one member visibly jumped another's unchanged handle.
    """

    sheet, _char, group = _pool_array(qapp)
    armour, flight = group.children
    sec = sheet.powers

    # Protection 8 costs 8, so its ladder is a point a rank whatever the pool has left.
    assert sec._share_steps(armour, 8, 0) == [0, 1, 2, 3, 4, 5, 6, 7, 8]
    assert sec._share_steps(armour, 8, 0) == sec._share_steps(armour, 8, 0)

    # Flight 3 costs 6, so two points a rank — and the ceiling is what says how far up.
    assert sec._share_steps(flight, 6, 0) == [0, 2, 4, 6]
    assert _share_index([0, 2, 4, 6], 3) == 1  # 3 points can only pay for the 2 notch
    assert _share_index([0, 2, 4, 6], 0) == 0

    # A stored share that is not a notch is shown rather than rounded away, or the pool
    # would go on charging a point the card had stopped displaying.
    assert sec._share_steps(flight, 6, 3) == [0, 2, 3, 4, 6]


def test_a_member_whose_siblings_hold_the_pool_keeps_its_dial(
    qapp: QApplication,
) -> None:
    """It used to vanish outright — not disabled, absent — with no way back."""

    sheet, _char, group = _pool_array(qapp)
    armour, flight = group.children
    armour.dynamic_points = 8  # the whole pool
    sheet.powers._rebuild_list()

    dials = _share_dials(sheet.powers)
    assert len(dials) == 2
    # The one with nothing left is still there, ended at the single notch it can reach.
    starved = dials[1]
    assert starved.ceiling() == 0
    assert flight.dynamic_points is None

    # Hand a point back and the starved slider gains exactly one division; hand two back
    # and it gains another. The right-hand end of the groove is what the pool has left.
    armour.dynamic_points = 6
    sheet.powers._rebuild_list()
    assert _share_dials(sheet.powers)[1].ceiling() == 1
    armour.dynamic_points = 4
    sheet.powers._rebuild_list()
    assert _share_dials(sheet.powers)[1].ceiling() == 2


def test_moving_a_share_dial_moves_every_members_ranks(qapp: QApplication) -> None:
    data = load_game_data()
    sheet, char, group = _pool_array(qapp)
    armour, flight = group.children
    assert power_trait_bonuses(char, data)["resistance"]["TOUGHNESS"].amount == 8

    armour_ladder = sheet.powers._share_notches(armour, 8, 0)
    flight_ladder = sheet.powers._share_notches(flight, 6, 0)
    sheet.powers._on_share_dialled(armour, armour_ladder, armour_ladder.index((4, 4)))
    sheet.powers._on_share_dialled(flight, flight_ladder, flight_ladder.index((4, 2)))

    assert armour.dynamic_points == 4 and flight.dynamic_points == 4
    # Half the pool, half the Toughness - and the Flight is running at the same time.
    assert power_trait_bonuses(char, data)["resistance"]["TOUGHNESS"].amount == 4
    assert [p.name for p in live_powers(char.powers)] == ["Force Field", "Flight"]


def test_a_share_dialled_to_nothing_stores_nothing_at_all(qapp: QApplication) -> None:
    sheet, _char, group = _pool_array(qapp)
    group.children[0].dynamic_points = 4

    sheet.powers._on_share_dialled(
        group.children[0], sheet.powers._share_notches(group.children[0], 8, 4), 0
    )

    # A zero share and no share behave alike, so the file keeps the quieter one.
    assert group.children[0].dynamic_points is None
    assert "dynamic_points" not in group.children[0].to_dict()


def test_the_last_share_dialled_to_nothing_switches_its_member_off(
    qapp: QApplication,
) -> None:
    """A Growth parked on "Off" used to come straight back on, and grow the character.

    Handing back the *last* share returns the array to its selected alternate at full
    rank — which is what an array saved before the pool existed does on load — so the
    member the player had just dialled to zero was live again: a Diminutive character
    read as Medium under a slider saying the power was off. Zero is off on this dial as
    it is on the rank dial it replaces, whatever the array then does with the member.
    """

    data = load_game_data()
    char = Character.new_default(data)
    char.characteristics["size"] = "Diminutive"
    growth = Power(name="Giant Form", effects=[PowerEffectInstance("growth", rank=6)])
    reach = Power(name="Long Arms", effects=[PowerEffectInstance("elongation", rank=3)])
    growth.dynamic = reach.dynamic = True
    growth.dynamic_points = reach.dynamic_points = 3
    group = PowerGroup(mode=STRUCTURE_ARRAY, children=[growth, reach])
    char.powers.append(group)
    sec = _sheet_for(char).powers
    assert effective_size(char, data) == "Medium"  # Diminutive, plus the three ranks held

    size_dial, reach_dial = _share_dials(sec)
    assert size_dial.caption() == "Size"
    reach_dial.pick(0)
    _share_dials(sec)[0].pick(0)  # the card tree is rebuilt under each commit

    assert effective_size(char, data) == "Diminutive"
    assert not growth.activated
    assert growth.dynamic_points is None  # the file still keeps the quieter of the two
    # The card says so too, rather than being drawn as the array's live alternate.
    assert sec._node_is_inactive(growth, group, sec._activation_role(growth, group))

    # ...and the same handle pushed back up wakes it at the notch asked for.
    _share_dials(sec)[0].pick(4)
    assert growth.activated
    assert effective_size(char, data) == "Large"  # Diminutive, plus four ranks


def test_a_share_revives_every_switch_the_card_click_put_down(
    qapp: QApplication,
) -> None:
    """A member switched off by clicking its card came back dead when paid for.

    The card's own switch clears three flags together — ``activated``, ``item_present``
    and every effect's ``toggled_on`` — while the share dial used to raise only the
    first. So dialling points onto a member the player had clicked off spent the pool
    and lit the card while ``effect_is_active`` went on reading it as off: the Speed
    parked in this array bought its rank and the sheet never walked any faster.
    """

    data = load_game_data()
    char = Character.new_default(data)
    armour = Power(name="Force Field", effects=[PowerEffectInstance("protection", rank=8)])
    sprint = Power(name="Sprint", effects=[PowerEffectInstance("speed", rank=1)])
    armour.dynamic = sprint.dynamic = True
    group = PowerGroup(mode=STRUCTURE_ARRAY, children=[armour, sprint])
    char.powers.append(group)
    sec = _sheet_for(char).powers

    walking = ground_speed_rank(char, data)
    sec._set_power_active(sprint, False)  # the card click, which puts all three down
    assert not sprint.activated and not sprint.item_present
    assert not sprint.effects[0].toggled_on

    _share_dials(sec)[1].pick(1)  # ...and now pay for it again

    assert sprint.dynamic_points == 1
    assert sec._member_is_running(sprint)
    assert ground_speed_rank(char, data) == walking + 1


def test_an_unsplit_arrays_share_dial_seats_where_its_member_is_running(
    qapp: QApplication,
) -> None:
    """An array nobody has split still runs its selected alternate, so its slider says so.

    Every share handed back (or never assigned) is not a split at all: the array falls
    back to the selected member at the rank it stands at. Its slider read "Off" while it
    ran, which is the same lie the zero notch tells at the other end — and the pool has
    to go on being counted without those points, or the first split of an untouched
    array would find them already spent.
    """

    data = load_game_data()
    char = Character.new_default(data)
    char.characteristics["size"] = "Diminutive"
    growth = Power(name="Giant Form", effects=[PowerEffectInstance("growth", rank=6)])
    reach = Power(name="Long Arms", effects=[PowerEffectInstance("elongation", rank=3)])
    growth.dynamic = reach.dynamic = True
    char.powers.append(PowerGroup(mode=STRUCTURE_ARRAY, children=[growth, reach]))
    sec = _sheet_for(char).powers

    size_dial, reach_dial = _share_dials(sec)
    assert effective_size(char, data) == "Gargantuan"  # Diminutive, plus all six ranks
    # Named by the size it *is* (the rank dial's own words), and with no price on it:
    # this member was found running, not paid for, and the pool is not split.
    assert size_dial._labels[size_dial.value()] == "Gargantuan"
    assert size_dial._labels[3] == "3 PP · Medium"  # ...while every other notch is priced
    # The alternate nobody selected is off, and its groove still reaches the whole pool:
    # the seat above is a reading, not a claim on points anyone has assigned.
    assert reach_dial.value() == 0
    assert reach_dial.ceiling() == len(reach_dial._labels) - 1

    # Left where it was drawn, the array is still unsplit — a handle that has not moved
    # is not a decision.
    size_dial.pick(size_dial.value())
    assert growth.dynamic_points is None

    # A member dialled down mid-play is priced by the rank it is *standing* at.
    growth.effects[0].current_rank = 3
    sec._rebuild_list()
    dial = _share_dials(sec)[0]
    assert effective_size(char, data) == "Medium"
    assert dial._labels[dial.value()] == "Medium"


def test_a_share_dial_can_stop_at_a_rank_its_share_overshoots(qapp: QApplication) -> None:
    """A share buys a ceiling, not a rank, so the player still picks the rung.

    A Growth 6 discounted to 5 PP by a Quirk is rationed 6 ranks to 5 points: 4 PP buys
    four ranks and 5 PP buys all six, so *nothing* bought exactly five and a Diminutive
    wielder could be Large or Gargantuan but never Huge. Bigger is not better for a size
    effect — a Gargantuan character is easier to hit and impossible to hide — so every
    rank gets a notch, priced at the cheapest share that reaches it.
    """

    data = load_game_data()
    char = Character.new_default(data)
    char.characteristics["size"] = "Diminutive"
    effect = PowerEffectInstance("growth", rank=6)
    effect.flaws = [ModifierSelection(modifier_id="quirk")]  # 6 ranks for 5 points
    growth = Power(name="Giant Form", effects=[effect])
    reach = Power(name="Long Arms", effects=[PowerEffectInstance("elongation", rank=3)])
    growth.dynamic = reach.dynamic = True
    char.powers.append(PowerGroup(mode=STRUCTURE_ARRAY, children=[growth, reach]))
    sec = _sheet_for(char).powers
    assert dynamic_member_cost(growth, data) == 5

    # Two notches at one price, differing by where they stop.
    ladder = sec._share_notches(growth, 5, 0)
    assert ladder[-2:] == [(5, 5), (5, 6)]
    dial = _share_dials(sec)[0]
    assert dial._labels[5] == "5 PP · Huge"
    # Notch 6 is where this member was found running on nobody's points (the array is
    # unsplit), so it names the rung without quoting a price for it.
    assert dial._labels[6] == "Gargantuan"

    dial.pick(5)
    assert effective_size(char, data) == "Huge"
    # Now the points really are spoken for, so every notch quotes its price again.
    assert _share_dials(sec)[0]._labels[6] == "5 PP · Gargantuan"
    assert growth.dynamic_points == 5  # paid for six...
    assert effect.current_rank == 5  # ...and standing at five
    assert _share_dials(sec)[0].value() == 5  # and the handle comes back to that notch

    # The rung above spends the same points on the rank they actually buy, and stores
    # no hold at all, so only a member deliberately held below its ceiling carries one.
    _share_dials(sec)[0].pick(6)
    assert effective_size(char, data) == "Gargantuan"
    assert growth.dynamic_points == 5 and effect.current_rank is None


def test_a_rank_left_over_from_a_rank_dial_does_not_hold_a_share_down(
    qapp: QApplication,
) -> None:
    """A hold is the *pair* — the rank stored and the share that prices it.

    An effect dialled down before its power joined a pool keeps that rank, and reading
    it on its own would quietly cap a member nobody had touched: the share is what
    decides for everything but the notch the player actually stopped on.
    """

    data = load_game_data()
    char = Character.new_default(data)
    char.characteristics["size"] = "Diminutive"
    effect = PowerEffectInstance("growth", rank=6)
    effect.flaws = [ModifierSelection(modifier_id="quirk")]
    effect.current_rank = 3  # left behind by the rank dial it had before the pool
    growth = Power(name="Giant Form", effects=[effect])
    reach = Power(name="Long Arms", effects=[PowerEffectInstance("elongation", rank=3)])
    growth.dynamic = reach.dynamic = True
    growth.dynamic_points = 4  # ...which four points do not price
    char.powers.append(PowerGroup(mode=STRUCTURE_ARRAY, children=[growth, reach]))
    sec = _sheet_for(char).powers

    assert effect_current_rank(effect, data, char) == 4  # the share decides
    assert effective_size(char, data) == "Large"
    assert _share_dials(sec)[0].value() == 4
    # ...and the first commit clears the leftover rather than leaving it to bite later.
    ladder = sec._share_notches(growth, 5, 4)
    sec._on_share_dialled(growth, ladder, ladder.index((3, 3)))
    assert effect.current_rank is None and growth.dynamic_points == 3


def test_a_powers_own_dynamic_effects_get_share_dials_too(qapp: QApplication) -> None:
    """An array exists at two levels, and so does its pool — so the control does too."""

    char = Character.new_default(load_game_data())
    blast = PowerEffectInstance("damage", rank=10)
    fly = PowerEffectInstance("flight", rank=5)
    power = Power(name="Fire Control", structure=STRUCTURE_ARRAY, effects=[blast, fly])
    char.powers.append(power)
    sheet = _sheet_for(char)
    assert _share_dials(sheet.powers) == []

    blast.dynamic = fly.dynamic = True
    blast.dynamic_points = 6
    fly.dynamic_points = 4
    sheet.powers._rebuild_list()
    assert len(_share_dials(sheet.powers)) == 2

    # The share is written to the effect, not to its dialled rank.
    sheet.powers._on_share_dialled(fly, sheet.powers._share_notches(fly, 10, 4), 1)
    assert fly.dynamic_points == 2
    assert fly.current_rank is None
    # The book's own worked example: a Flight 5 costing 10, given 2, runs at 1 rank.
    assert effect_current_rank(fly, load_game_data(), char) == 1


def test_a_split_array_dims_the_members_that_are_not_running(qapp: QApplication) -> None:
    sheet, char, group = _pool_array(qapp)
    armour, flight = group.children
    sec = sheet.powers

    # Untouched: the selected member is lit and its sibling is dimmed.
    assert sec._node_is_inactive(armour, group, "select") is False
    assert sec._node_is_inactive(flight, group, "select") is True

    armour.dynamic_points = 4
    flight.dynamic_points = 4
    assert sec._node_is_inactive(armour, group, "select") is False
    assert sec._node_is_inactive(flight, group, "select") is False


def test_a_split_array_stops_arming_a_click_that_would_do_nothing(qapp: QApplication) -> None:
    sheet, _char, group = _pool_array(qapp)
    sec = sheet.powers
    armour = group.children[0]

    # Unsplit, a member is the array's selector and says so.
    assert sec._activation_role(armour, group) == "select"
    card = sec._render_node(armour, group)
    assert card.is_clickable()
    assert "others switch off" in card._hint_target.toolTip()

    # Split, the pool decides who is running: the click is not armed at all — it used to
    # move active_child_id silently with nothing visible happening — but the card still
    # explains why it has stopped being a control.
    armour.dynamic_points = 4
    assert sec._activation_role(armour, group) == ""
    card = sec._render_node(armour, group)
    assert not card.is_clickable()
    assert "all run at once" in card._hint_target.toolTip()
    assert "others switch off" not in card._hint_target.toolTip()


def test_a_split_array_still_dims_by_what_is_running_with_no_role_left(
    qapp: QApplication,
) -> None:
    sheet, _char, group = _pool_array(qapp)
    sec = sheet.powers
    armour, flight = group.children

    # Taking the click away must not take the dimming with it: an ordinary member of a
    # split array is off, and has to look it.
    flight.dynamic_points = 4
    assert sec._activation_role(armour, group) == ""
    assert sec._node_is_inactive(armour, group, "") is True
    assert sec._node_is_inactive(flight, group, "") is False


# -- a Dynamic array's edges: joining it, leaving it, and getting back out of it ------


def _pool_label(sec: PowersSection, node_id: str) -> str:
    """What the pool readout for one host currently says."""
    return sec._pool_labels[node_id].text()


def test_a_card_dragged_into_a_dynamic_array_joins_it(qapp: QApplication) -> None:
    """``dynamic`` is a fact about a node's place, and a drag changes its place.

    A card dropped into a Dynamic array used to join as a plain 1-point alternate: no
    share dial, mutually exclusive with siblings that were not, and mispriced — while
    the group's switch went on reading *Dynamic array*, which lights on any member.
    """

    sheet, char, group = _pool_array(qapp)
    sec = sheet.powers
    stray = Power(name="Ice Blast", effects=[PowerEffectInstance("damage", rank=4)])
    char.powers.append(stray)
    assert not stray.dynamic

    sec._on_move(stray.id, group.id, len(group.children))

    assert stray in group.children
    assert stray.dynamic  # ...and so it is priced as one, and gets a share dial
    assert len(_share_dials(sec)) == 3


def test_a_card_dragged_out_of_an_array_stops_claiming_a_share(qapp: QApplication) -> None:
    """Leaving takes the flag *and* the share, so it cannot revive somewhere else."""

    sheet, char, group = _pool_array(qapp)
    sec = sheet.powers
    armour = group.children[0]
    armour.dynamic_points = 4

    sec._on_move(armour.id, "", 0)  # dropped at the top level

    assert armour in char.powers
    assert not armour.dynamic
    assert armour.dynamic_points is None


def test_a_mode_round_trip_does_not_revive_the_old_split(qapp: QApplication) -> None:
    """Dynamic array -> Linked -> Dynamic array is not a way to get the split back.

    The shares used to be cleared only on the way to a *plain* array, so a group sent to
    Linked kept every one of them — dead in the file, and instantly live again the moment
    anyone chose Dynamic array a second time.
    """

    sheet, _char, group = _pool_array(qapp)
    sec = sheet.powers
    armour, flight = group.children
    armour.dynamic_points = 5

    sec._set_group_mode(group, STRUCTURE_LINKED)
    assert [c.dynamic for c in group.children] == [False, False]
    assert [c.dynamic_points for c in group.children] == [None, None]

    sec._set_group_mode(group, MODE_ARRAY_DYNAMIC)
    assert [c.dynamic for c in group.children] == [True, True]
    assert [c.dynamic_points for c in group.children] == [None, None]
    assert flight.dynamic_points is None


def test_the_pool_readout_is_there_before_the_first_split(qapp: QApplication) -> None:
    """The pool has to be visible for the gesture that spends it, not only after it.

    It used to appear only once something had been assigned, so a player could not see
    how many points there were to spread until they had already spread some — and the
    line that says the array is still running one alternate at a time was missing too.
    """

    sheet, _char, group = _pool_array(qapp)
    sec = sheet.powers

    assert _pool_label(sec, group.id) == "Pool: 8 PP — not split"

    _share_dials(sec)[1].pick(1)  # give the Flight its first notch
    assert "PP split" in _pool_label(sec, group.id)


def test_the_hand_back_button_clears_a_split_in_one_gesture(qapp: QApplication) -> None:
    """Sliding every member to nothing was the only way out, and a split array's cards
    are not clickable — so the way *back* was the one thing the array had no control for.
    """

    sheet, char, group = _pool_array(qapp)
    sec = sheet.powers
    armour, flight = group.children

    assert sec._pool_release(group) is None  # nothing split: nothing to hand back
    _share_dials(sec)[1].pick(1)
    assert flight.dynamic_points

    button = sec._pool_release(group)
    assert button is not None
    sec._release_pool(group)

    assert [c.dynamic_points for c in group.children] == [None, None]
    assert group.active_child_id == armour.id
    assert sec._power_is_active(armour)  # the selected alternate is running again
    assert sec._activation_role(armour, group) == "select"  # and the cards click again
    assert _pool_label(sec, group.id) == "Pool: 8 PP — not split"


def test_a_powers_own_split_states_its_pool_on_the_card(qapp: QApplication) -> None:
    """An array exists at two levels and so does its pool; only one of them said so.

    A power whose own effects were split coordinated their sliders live and stated the
    pool nowhere, which is the one number no single slider can show.
    """

    char = Character.new_default(load_game_data())
    bolt = PowerEffectInstance("damage", rank=8)
    beam = PowerEffectInstance("damage", rank=4)
    bolt.dynamic = beam.dynamic = True
    power = Power(name="Cosmic Power", effects=[bolt, beam], structure=STRUCTURE_ARRAY)
    char.powers.append(power)
    sec = _sheet_for(char).powers

    assert _pool_label(sec, power.id) == "Pool: 8 PP — not split"

    _share_dials(sec)[0].pick(2)
    assert "PP split" in _pool_label(sec, power.id)

    sec._release_effect_pool(power)
    assert [e.dynamic_points for e in power.effects] == [None, None]
    assert _pool_label(sec, power.id) == "Pool: 8 PP — not split"


def test_a_member_with_no_share_dial_keeps_its_rank_dial(qapp: QApplication) -> None:
    """Standing the rank dial down is only right where a share dial takes its place.

    ``_rank_is_shared`` said yes for every Dynamic member, but the share dial declines a
    member that costs nothing to ration — which left that card with neither control and
    no way to turn the power up at all.
    """

    char = Character.new_default(load_game_data())
    char.characteristics["size"] = "Medium"
    growth = Power(name="Giant Form", effects=[PowerEffectInstance("growth", rank=4)])
    growth.cost_override = 0  # a member the pool cannot ration
    flight = Power(name="Flight", effects=[PowerEffectInstance("flight", rank=3)])
    growth.dynamic = flight.dynamic = True
    char.powers.append(PowerGroup(mode=STRUCTURE_ARRAY, children=[growth, flight]))
    sec = _sheet_for(char).powers

    assert sec._share_dial(growth, sec._character.powers[0], True) is None
    assert sec._rank_dials(growth, sec._character.powers[0], True, shared=False)


def test_a_receded_card_keeps_its_dial_at_full_strength(qapp: QApplication) -> None:
    """A dial is the one live control on a card that is showing itself switched off.

    Zero is off and sliding up wakes the power, so greying the dial out with the rest of
    the card told the player the only usable thing on it was dead — and on a Dynamic
    member parked at "Off" by its own share dial, that dial is the *only* way back:
    a split array's cards are not clickable.
    """

    sheet, _char, group = _pool_array(qapp)
    sec = sheet.powers
    armour, flight = group.children
    _share_dials(sec)[1].pick(1)  # split the pool onto the Flight alone

    card = next(c for c in sec._list_host.findChildren(_DraggableCard) if c.node_id == armour.id)
    assert card.off_progress() == pytest.approx(1.0)  # the Force Field has receded...
    # ...and it is its layout's children that carry the dimming, never the dial.
    dial = card.findChild(_RankDial)
    assert dial is not None
    assert dial.graphicsEffect() is None
    assert card.graphicsEffect() is None  # not the card either, or the dial would go too
    name = next(label for label in card.findChildren(QLabel) if label.text() == "Force Field")
    from mm_companion.ui.cards.card import CardHeader

    header = name.parentWidget().parentWidget()
    assert isinstance(header, CardHeader) and header.graphicsEffect() is not None


def test_an_inert_dial_recedes_with_the_group_it_cannot_control(qapp: QApplication) -> None:
    """A Linked group that is off drives its whole subtree, so nothing under it is live.

    The members' dials go transparent to the mouse there, and a control that cannot be
    used has no business staying lit — so nothing is exempted, and the group card's own
    dimming covers them like everything else it holds.
    """

    char = Character.new_default(load_game_data())
    growth = Power(name="Giant Form", effects=[PowerEffectInstance("growth", rank=4)])
    flight = Power(name="Flight", effects=[PowerEffectInstance("flight", rank=3)])
    group = PowerGroup(mode=STRUCTURE_LINKED, children=[growth, flight])
    char.powers.append(group)
    sec = _sheet_for(char).powers
    sec._set_group_active(group, False)

    cards = {c.node_id: c for c in sec._list_host.findChildren(_DraggableCard)}
    assert cards[group.id].graphicsEffect() is not None  # dimmed whole, nothing exempted
    assert cards[growth.id]._lit == []  # the member kept nothing lit under it
