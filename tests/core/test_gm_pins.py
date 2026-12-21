"""The pinned-parameter model: what a GM card's chips resolve to.

Headless — no Qt, no window. That is the point of putting
:mod:`mm_companion.core.rules.pins` in ``core``: the interesting questions here
are "does a Weakened creature's chip show the weakened number" and "what happens
when the power a pin names is deleted", and neither needs a screen to answer.
"""

from __future__ import annotations

import pytest

from mm_companion.core.character import Character
from mm_companion.core.data_loader import GameData
from mm_companion.core.npc import quick_npc
from mm_companion.core.powers import ModifierSelection, Power, PowerEffectInstance
from mm_companion.core.rules import (
    MISSING_VALUE,
    PIN_ABILITY,
    PIN_DEFENSE_CLASS,
    PIN_EQUIPMENT,
    PIN_INITIATIVE,
    PIN_POWER,
    PIN_RESISTANCE,
    PIN_SKILL,
    SELECT_FIRST_DAMAGE,
    SELECT_FIRST_WEAPON,
    PinRef,
    apply_condition,
    attach_accessory,
    available_pins,
    build_item_from_entry,
    default_pin_choices,
    default_pins,
    parse_pins,
    pin_label,
    power_rolls,
    resolve_pin,
    resolve_pins,
)
from mm_companion.core.storage import DEFAULT_SETTINGS


@pytest.fixture
def goon(data: GameData) -> Character:
    """A quick NPC: Attack 6, a Damage and an Affliction at rank 6, Defense 6."""
    return quick_npc(data, name="Goon", attack=6, effect=6, defence=6, toughness=6)


# -- the reference round-trips ----------------------------------------------


def test_a_ref_round_trips_through_plain_json() -> None:
    ref = PinRef(PIN_POWER, key="abc123", index=1)
    assert PinRef.from_dict(ref.to_dict()) == ref


def test_a_ref_writes_only_what_differs_from_the_default() -> None:
    assert PinRef(PIN_INITIATIVE).to_dict() == {"kind": "initiative"}
    assert PinRef(PIN_RESISTANCE, "DEF").to_dict() == {"kind": "resistance", "key": "DEF"}


@pytest.mark.parametrize(
    "raw",
    [
        None,
        "resistance",
        {},
        {"kind": "nonsense"},
        {"key": "DEF"},
    ],
)
def test_an_unusable_ref_is_dropped_rather_than_raising(raw: object) -> None:
    """These parse a settings file a user may have edited; one bad entry costs one chip."""
    assert PinRef.from_dict(raw) is None


def test_parse_pins_keeps_the_readable_entries_and_their_order() -> None:
    refs = parse_pins(
        [{"kind": "resistance", "key": "DEF"}, {"kind": "junk"}, {"kind": "initiative"}]
    )
    assert refs == [PinRef(PIN_RESISTANCE, "DEF"), PinRef(PIN_INITIATIVE)]


# -- resolving each kind ------------------------------------------------------


def test_an_ability_pin_reads_signed(goon: Character, data: GameData) -> None:
    value = resolve_pin(goon, data, PinRef(PIN_ABILITY, "ATK"))
    assert (value.label, value.value) == ("ATK", "+6")
    assert value.spec is not None and value.spec.modifier == 6


def test_a_resistance_pin_reads_unsigned(goon: Character, data: GameData) -> None:
    """A defence is a number to beat, not a bonus to add — "+6" would invite the
    wrong side of an attack roll."""
    value = resolve_pin(goon, data, PinRef(PIN_RESISTANCE, "DEF"))
    assert (value.label, value.value) == ("DEF", "6")


def test_the_defence_dc_is_its_own_pin_ten_above_the_rank(goon: Character, data: GameData) -> None:
    """The number a GM types into the DC box, kept apart from the rank the sheet shows."""
    rank = resolve_pin(goon, data, PinRef(PIN_RESISTANCE, "DEF"))
    dc = resolve_pin(goon, data, PinRef(PIN_DEFENSE_CLASS))

    assert (dc.label, dc.value) == ("DEF DC", "16")
    assert int(dc.value) == int(rank.value) + 10
    # Nobody rolls a difficulty, so it carries no spec — but it is not *missing*.
    assert dc.spec is None
    assert dc.missing is False


def test_a_skill_pin_reads_its_row(goon: Character, data: GameData) -> None:
    goon.skill_ranks["Perception"] = 4
    value = resolve_pin(goon, data, PinRef(PIN_SKILL, "Perception"))
    assert value.label == "Perception"
    assert value.value == "+4"


def test_an_initiative_pin_is_labelled_from_the_ruleset(goon: Character, data: GameData) -> None:
    value = resolve_pin(goon, data, PinRef(PIN_INITIATIVE))
    assert value.label == "Initiative"
    assert value.spec is not None and value.spec.kind == "initiative"


def test_a_power_pin_reads_an_attack_as_a_bonus_and_a_save_as_a_dc(
    goon: Character, data: GameData
) -> None:
    damage = next(p for p in goon.powers if p.name == "Damage")

    attack = resolve_pin(goon, data, PinRef(PIN_POWER, damage.id, index=0))
    save = resolve_pin(goon, data, PinRef(PIN_POWER, damage.id, index=1))

    assert (attack.label, attack.value) == ("Damage", "+6")
    assert (save.label, save.value) == ("Damage", "DC 16")
    # The wielder rolls the attack; the *target* rolls the save, and it already
    # reaches them as the follow-up chip on the attack's history card. So the save
    # chip is read, not thrown — and is not "missing" either.
    assert attack.spec is not None
    assert save.spec is None
    assert save.missing is False


# -- the late-bound default ---------------------------------------------------


def test_the_first_damage_default_finds_the_damage_power(goon: Character, data: GameData) -> None:
    value = resolve_pin(goon, data, PinRef(PIN_POWER, select=SELECT_FIRST_DAMAGE))

    # The *attack roll*, which is the chip a GM clicks when the mook swings —
    # not the save it forces, which is the target's to roll.
    assert (value.label, value.value) == ("Damage", "+6")
    assert value.spec is not None and value.spec.kind == "power-check"
    # Resolving pins it down: the returned ref names the power outright, so a
    # picker can tell "already pinned" from "not yet".
    assert value.ref.key == next(p for p in goon.powers if p.name == "Damage").id
    assert value.ref.select == ""


def test_first_damage_skips_other_effects_and_prerequisite_checks(goon, data):
    damage = PowerEffectInstance(
        "damage",
        rank=8,
        flaws=[ModifierSelection("check_required", rank=3, config={"trait": "Acrobatics"})],
    )
    power = Power(name="Combo", effects=[PowerEffectInstance("affliction", rank=4), damage])
    goon.powers = [power]
    rolls = power_rolls(power, goon, data)
    pin = resolve_pin(goon, data, PinRef(PIN_POWER, select=SELECT_FIRST_DAMAGE))
    assert pin.spec == rolls[-2]
    assert pin.spec.follow_up.dc == 18
    assert pin.ref == PinRef(PIN_POWER, power.id, len(rolls) - 2)
    assert "Damage rank 8" in pin.hint and "Affliction rank" not in pin.hint


def test_auto_hit_damage_does_not_borrow_another_effects_attack(goon, data):
    damage = PowerEffectInstance("damage", rank=8, extras=[ModifierSelection("perception_range")])
    goon.powers = [Power(name="Combo", effects=[damage, PowerEffectInstance("affliction", rank=5)])]
    pin = resolve_pin(goon, data, PinRef(PIN_POWER, select=SELECT_FIRST_DAMAGE))
    assert pin.value == "DC 18"
    assert pin.spec is None


def test_linked_damage_uses_the_shared_check_and_lists_both_saves(goon, data):
    power = Power(
        name="Combo",
        structure="linked",
        effects=[PowerEffectInstance("affliction", rank=4), PowerEffectInstance("damage", rank=8)],
    )
    goon.powers = [power]
    pin = resolve_pin(goon, data, PinRef(PIN_POWER, select=SELECT_FIRST_DAMAGE))
    choices = next(g.values for g in available_pins(goon, data) if g.title == "Powers")
    assert choices == (pin,)
    assert "Damage rank 8" in pin.hint and "Affliction rank 4" in pin.hint
    assert len(pin.spec.follow_ups()) == 2
    assert all(save.label in pin.hint for save in pin.spec.follow_ups())


def test_picker_keeps_the_fixed_save_when_the_follow_up_depends_on_the_result(goon, data):
    goon.powers = [Power(name="Read", effects=[PowerEffectInstance("mind_reading", rank=8)])]
    choices = next(g.values for g in available_pins(goon, data) if g.title == "Powers")
    assert len(choices) == 2
    assert choices[0].spec.follow_up.dc_from_total
    assert choices[1].value == "DC 18" and choices[1].spec is None


def test_the_first_damage_default_follows_the_powers_the_npc_actually_has(
    data: GameData,
) -> None:
    """Late binding earns its keep here: the default was written before this NPC."""
    weak, strong = (
        quick_npc(data, name=n, attack=attack, effect=4, defence=4, toughness=4)
        for n, attack in (("Weak", 3), ("Strong", 11))
    )
    ref = PinRef(PIN_POWER, select=SELECT_FIRST_DAMAGE)

    assert resolve_pin(weak, data, ref).value == "+3"
    assert resolve_pin(strong, data, ref).value == "+11"


def test_the_first_weapon_default_finds_the_gear_a_powerless_mook_fights_with(
    data: GameData,
) -> None:
    """The power-side default resolved to a dash for exactly the creature it was for.

    A thug whose whole threat is the rifle it carries owns no powers at all, so
    ``first_damage`` found nothing. This is its equipment twin.
    """
    char = Character.new_default(data)
    char.abilities["ATK"] = 6
    catalog = data.equipment_catalog()
    char.equipment = [
        build_item_from_entry(catalog["leather_armor"], data),  # rolls nothing: skipped
        build_item_from_entry(catalog["assault_rifle"], data),
    ]

    value = resolve_pin(char, data, PinRef(PIN_EQUIPMENT, select=SELECT_FIRST_WEAPON))

    assert value.missing is False
    assert value.label == "Assault Rifle"
    assert value.spec is not None and value.spec.kind == "power-check"
    # Resolving names the *item*, never its build: gear lives on Character.equipment,
    # and a build id is not something the resolver can look up a second time.
    assert value.ref.key == char.equipment[1].id
    assert value.ref.select == ""


def test_first_weapon_does_not_load_a_prerequisite_in_place_of_the_attack(goon, data):
    gun = build_item_from_entry(data.equipment_catalog()["assault_rifle"], data)
    gun.build.effects[0].flaws.append(
        ModifierSelection("check_required", rank=3, config={"trait": "Acrobatics"})
    )
    goon.equipment = [gun]
    value = resolve_pin(goon, data, PinRef(PIN_EQUIPMENT, select=SELECT_FIRST_WEAPON))
    assert value.ref == PinRef(PIN_EQUIPMENT, gun.id, 1)
    assert value.spec is not None and value.spec.follow_up is not None


def test_the_first_weapon_default_is_captioned_before_it_resolves(data: GameData) -> None:
    """It is written into the defaults long before any NPC exists to bind it to."""
    assert pin_label(PinRef(PIN_EQUIPMENT, select=SELECT_FIRST_WEAPON), data) == "First Weapon"
    assert pin_label(PinRef(PIN_EQUIPMENT, "some-id"), data) == "Equipment"


def test_the_first_weapon_default_dashes_on_a_character_with_no_gear(data: GameData) -> None:
    ref = PinRef(PIN_EQUIPMENT, select=SELECT_FIRST_WEAPON)
    value = resolve_pin(Character.new_default(data), data, ref)

    assert value.missing is True


def test_the_first_weapon_default_reads_what_is_fitted_to_the_weapon(data: GameData) -> None:
    char = Character.new_default(data)
    char.abilities["ATK"] = 6
    catalog = data.equipment_catalog()
    gun = build_item_from_entry(catalog["assault_rifle"], data)
    sight = build_item_from_entry(catalog["laser_sight"], data)
    char.equipment = [gun, sight]
    ref = PinRef(PIN_EQUIPMENT, select=SELECT_FIRST_WEAPON)
    bare = resolve_pin(char, data, ref).value

    assert attach_accessory(char, gun, sight, data)

    assert resolve_pin(char, data, ref).value != bare


def test_npc_defaults_include_one_damage_pin(goon: Character, data: GameData) -> None:
    refs = default_pins("npc", DEFAULT_SETTINGS["gm_default_pins"])
    values = resolve_pins(goon, data, refs)

    assert [(v.label, v.value) for v in values] == [
        ("DEF", "6"),
        ("Toughness", "6"),
        ("Will", "0"),
        ("Fortitude", "0"),
        ("Damage", "+6"),
    ]
    assert [v.spec is not None for v in values] == [False, True, True, True, True]


def test_the_player_defaults_are_the_three_a_gm_asked_for(data: GameData) -> None:
    character = Character.new_default(data)
    character.skill_ranks["Perception"] = 3
    refs = default_pins("player", DEFAULT_SETTINGS["gm_default_pins"])

    labels = [v.label for v in resolve_pins(character, data, refs)]
    assert labels == ["DEF", "Toughness", "Initiative", "Perception"]


def test_defaults_for_an_unknown_card_kind_are_simply_empty() -> None:
    assert default_pins("dragon", DEFAULT_SETTINGS["gm_default_pins"]) == []
    assert default_pins("npc", None) == []


# -- what a default may name --------------------------------------------------


def test_the_defaults_picker_offers_no_concrete_power(data: GameData) -> None:
    """A power id is per-character, and a default is written before the card is.

    So the only power a default may name is the late-bound one — offering the
    concrete kind would be offering pins that resolve to nothing on every card but
    the one they were read off.
    """
    powers = [ref for group in default_pin_choices(data) for ref in _refs(group)]
    power_refs = [ref for ref in powers if ref.kind == PIN_POWER]

    assert power_refs == [PinRef(PIN_POWER, select=SELECT_FIRST_DAMAGE)]


def test_the_defaults_picker_covers_the_character_free_traits(data: GameData) -> None:
    groups = {group.title: [v.ref for v in group.values] for group in default_pin_choices(data)}

    assert set(groups) == {
        "Abilities",
        "Resistances",
        "Derived",
        "Skills",
        "Powers",
        "Equipment",
    }
    assert PinRef(PIN_ABILITY, "ATK") in groups["Abilities"]
    assert PinRef(PIN_RESISTANCE, "DEF") in groups["Resistances"]
    assert groups["Derived"] == [PinRef(PIN_INITIATIVE), PinRef(PIN_DEFENSE_CLASS)]
    assert PinRef(PIN_SKILL, "Perception") in groups["Skills"]


def test_every_offered_default_is_captioned_and_storable(data: GameData) -> None:
    for group in default_pin_choices(data):
        for value in group.values:
            assert value.label
            assert value.value == ""  # no character, so no reading
            assert PinRef.from_dict(value.ref.to_dict()) == value.ref


def test_the_late_bound_damage_pin_is_named_before_it_resolves(data: GameData) -> None:
    """It is the one power pin written down while unresolved, so "Power" won't do."""
    assert pin_label(PinRef(PIN_POWER, select=SELECT_FIRST_DAMAGE), data) == "First Damage"
    assert pin_label(PinRef(PIN_POWER, key="abc123"), data) == "Power"


def _refs(group) -> list[PinRef]:
    return [value.ref for value in group.values]


# -- conditions come through for free ----------------------------------------


def test_a_condition_moves_the_chip_and_says_why(goon: Character, data: GameData) -> None:
    """The reason values come off the roll builders rather than the derived ones.

    ``resistance_total`` is condition-free by design (the build math must be), so
    a chip reading it would show a number the GM must then adjust in their head.
    """
    before = resolve_pin(goon, data, PinRef(PIN_RESISTANCE, "DODGE"))
    apply_condition(goon, "vulnerable", data)
    after = resolve_pin(goon, data, PinRef(PIN_RESISTANCE, "DODGE"))

    assert int(after.value) < int(before.value)
    assert after.hint != before.hint and after.hint.strip()


# -- a pin that no longer resolves --------------------------------------------


def test_a_pin_to_a_deleted_power_reads_as_a_dash(goon: Character, data: GameData) -> None:
    """Shown, not dropped: a chip that vanishes leaves no way to remove it."""
    damage = next(p for p in goon.powers if p.name == "Damage")
    ref = PinRef(PIN_POWER, damage.id, index=1)
    goon.powers = [p for p in goon.powers if p.id != damage.id]

    value = resolve_pin(goon, data, ref)

    assert value.value == MISSING_VALUE
    assert value.missing is True
    assert value.spec is None
    assert value.ref == ref  # still removable


def test_the_first_damage_default_on_a_creature_with_no_powers(data: GameData) -> None:
    value = resolve_pin(
        Character.new_default(data), data, PinRef(PIN_POWER, select=SELECT_FIRST_DAMAGE)
    )
    assert value.missing is True


def test_an_unknown_trait_key_reads_as_a_dash(goon: Character, data: GameData) -> None:
    """A mod could be disabled between saving a pin and reading it back."""
    for ref in (PinRef(PIN_ABILITY, "PSI"), PinRef(PIN_RESISTANCE, "SANITY")):
        assert resolve_pin(goon, data, ref).missing is True


def test_a_skill_row_the_character_never_took_reads_as_a_dash(
    goon: Character, data: GameData
) -> None:
    """Rather than quietly reading as the bare ability, which looks like a real number."""
    assert resolve_pin(goon, data, PinRef(PIN_SKILL, "Expertise::Law")).missing is True

    goon.focuses["Expertise"] = ["Law"]
    goon.skill_ranks["Expertise::Law"] = 5
    assert resolve_pin(goon, data, PinRef(PIN_SKILL, "Expertise::Law")).missing is False


def test_there_is_nothing_to_resolve_before_a_player_pushes_a_sheet(data: GameData) -> None:
    assert resolve_pin(None, data, PinRef(PIN_RESISTANCE, "DEF")).missing is True


def test_a_pin_is_captioned_the_same_whether_or_not_it_resolves(data: GameData) -> None:
    """A player card exists before that player pushes a sheet, and a strip of raw
    keys ("initiative —") is a worse thing to show than a strip of proper names."""
    refs = [
        PinRef(PIN_RESISTANCE, "DEF"),
        PinRef(PIN_INITIATIVE),
        PinRef(PIN_SKILL, "Perception"),
        PinRef(PIN_DEFENSE_CLASS),
    ]
    character = Character.new_default(data)

    assert [resolve_pin(None, data, r).label for r in refs] == [
        resolve_pin(character, data, r).label for r in refs
    ]
    assert [pin_label(r, data) for r in refs] == ["DEF", "Initiative", "Perception", "DEF DC"]


# -- the picker's content -----------------------------------------------------


def test_available_pins_offers_one_rollable_row_per_quick_npc_power(
    goon: Character, data: GameData
) -> None:
    groups = {g.title: g.values for g in available_pins(goon, data)}

    assert set(groups) == {"Abilities", "Resistances", "Derived", "Skills", "Powers"}
    assert len(groups["Abilities"]) == len(data.abilities)
    assert len(groups["Resistances"]) == len(data.resistances)
    assert [v.label for v in groups["Powers"]] == ["Damage", "Affliction"]
    for value in groups["Powers"]:
        assert value.spec is not None and value.spec.modifier == 6
        assert value.spec.follow_up is not None and value.spec.follow_up.dc == 16
        assert f"{value.label} rank 6" in value.hint
    assert [v.label for v in groups["Derived"]] == ["Initiative", "DEF DC"]


def test_available_pins_offers_an_untrained_skill_and_a_taken_focus(
    goon: Character, data: GameData
) -> None:
    goon.focuses["Expertise"] = ["Law"]
    goon.skill_ranks["Expertise::Law"] = 5

    skills = next(g for g in available_pins(goon, data) if g.title == "Skills").values
    labels = [v.label for v in skills]

    assert "Perception" in labels  # anyone may try it
    assert "Expertise::Law" in labels  # only because this NPC took it
    assert all(not v.missing for v in skills)


def test_everything_offered_by_the_picker_resolves(goon: Character, data: GameData) -> None:
    """A picker row that pins to a dash would be a bug the GM discovers afterwards."""
    for group in available_pins(goon, data):
        for value in group.values:
            assert resolve_pin(goon, data, value.ref).missing is False, value.label


def test_the_same_pin_reads_two_ways_and_rolls_one(goon: Character, data: GameData) -> None:
    """The chip and the picker disagree about the number, and only the number.

    A chip is read mid-fight, so it shows what to actually use. The picker is a
    catalogue, so it shows what the creature is. The RollSpec is the same either
    way, which is what stops the split reaching anything that matters.
    """
    apply_condition(goon, "vulnerable", data)
    ref = PinRef(PIN_RESISTANCE, "DODGE")

    live = resolve_pin(goon, data, ref)
    base = resolve_pin(goon, data, ref, with_conditions=False)

    assert (live.value, base.value) == ("3", "6")
    assert live.spec == base.spec
    assert live.hint == base.hint  # the reason travels either way


def test_the_split_reaches_every_trait_kind(goon: Character, data: GameData) -> None:
    goon.skill_ranks["Perception"] = 4
    apply_condition(goon, "impaired", data, parameter="Perception")
    apply_condition(goon, "fatigued", data)

    for ref in (
        PinRef(PIN_ABILITY, "AGL"),
        PinRef(PIN_RESISTANCE, "DODGE"),
        PinRef(PIN_SKILL, "Perception"),
        PinRef(PIN_INITIATIVE),
    ):
        live = resolve_pin(goon, data, ref)
        base = resolve_pin(goon, data, ref, with_conditions=False)
        assert live.label == base.label
        assert live.spec == base.spec


def test_available_pins_can_be_asked_for_base_numbers(goon: Character, data: GameData) -> None:
    apply_condition(goon, "vulnerable", data)

    def dodge(**kwargs) -> str:
        groups = available_pins(goon, data, **kwargs)
        resistances = next(g for g in groups if g.title == "Resistances").values
        return next(v.value for v in resistances if v.label == "Dodge")

    assert dodge(with_conditions=False) == "6"
    assert dodge() == "3"


# -- every power, and what is only read --------------------------------------------


def test_every_power_offers_its_rank_even_one_with_nothing_to_roll(
    goon: Character, data: GameData
) -> None:
    """A Flight or a Protection calls for no die, and is still a number a GM reads."""
    goon.powers.append(Power(name="Flight", effects=[PowerEffectInstance("flight", rank=5)]))

    powers = {
        v.label: v for v in dict((g.title, g.values) for g in available_pins(goon, data))["Powers"]
    }

    assert powers["Flight rank"].value == "5"
    assert powers["Flight rank"].spec is None


def test_the_picker_keeps_a_standalone_save_and_a_passive_effect(
    goon: Character, data: GameData
) -> None:
    goon.powers = [
        Power(
            name="Perception Blast",
            effects=[
                PowerEffectInstance(
                    "damage", rank=8, extras=[ModifierSelection("perception_range")]
                ),
                PowerEffectInstance("flight", rank=5),
            ],
        )
    ]

    powers = next(group.values for group in available_pins(goon, data) if group.title == "Powers")

    assert [(pin.label, pin.value, pin.spec) for pin in powers] == [
        ("Perception Blast: Flight rank", "5", None),
        ("Perception Blast: Damage", "DC 18", None),
    ]


def test_a_saved_damage_rank_pin_shows_the_rank_and_rolls_the_attack(
    goon: Character, data: GameData
) -> None:
    from mm_companion.core.rules import PIN_EFFECT, SELECT_FIRST_DAMAGE

    value = resolve_pin(goon, data, PinRef(PIN_EFFECT, select=SELECT_FIRST_DAMAGE))

    assert (value.label, value.value) == ("Damage rank", "6")
    assert value.spec == resolve_pin(goon, data, PinRef(PIN_POWER, select=SELECT_FIRST_DAMAGE)).spec
    assert value.spec is not None
    # Resolved to the power it found, so the chip keeps naming it after an edit.
    assert value.ref.key == goon.powers[0].id and value.ref.select == ""

    rank = PinRef(PIN_EFFECT, select=SELECT_FIRST_DAMAGE)
    attack = PinRef(PIN_POWER, select=SELECT_FIRST_DAMAGE)
    assert parse_pins([rank.to_dict(), attack.to_dict()]) == [attack]
    assert parse_pins([rank.to_dict()]) == [rank]


def test_defence_is_read_and_never_rolled(goon: Character, data: GameData) -> None:
    """It is what an attacker rolls *against*; a chip that threw it would throw a
    check nobody makes. The other resistances still roll."""
    defence = resolve_pin(goon, data, PinRef("resistance", "DEF"))
    toughness = resolve_pin(goon, data, PinRef("resistance", "TOUGHNESS"))

    assert defence.spec is None and defence.missing is False
    assert toughness.spec is not None
