"""The session's shared roll history — the same list on every screen at the table.

Every roll in a session is resolved by the server and broadcast, so this panel is
a *view* of that log rather than a record any one app keeps: it seeds from
:meth:`~mm_companion.ui.session_bridge.SessionBridge.history` when it attaches
(so a roller opened halfway through the evening is not blank) and appends each
:attr:`~mm_companion.ui.session_bridge.SessionBridge.rollAdded` after that. The
GM window and every player's Dice Roller show the same widget over the same feed.

Hidden GM rolls are the one asymmetry, and it is enforced a layer below this: the
server never puts one on the wire, so a player's panel cannot render what it was
never sent. The GM's own panel *does* see them, and marks them with
:data:`HIDDEN_MARK` so it is obvious which rolls the table cannot.

A roll can be struck from the log — but only the GM's panel (``gm=True``) shows the
``✕``. Clicking it asks the session to remove the roll, which replies with a
``rollRemoved`` broadcast; every panel drops the card off that reply, so the GM's
own screen and every player's fall away together.

Nothing here talks to a socket — the bridge is the only thing this module knows
about, and grading is plain arithmetic over the roll dict.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import datetime

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from mm_companion.core.data_loader import load_game_data
from mm_companion.core.rules import (
    KIND_IMPRESS,
    KIND_POWER_SAVE,
    OWN_ATTACK_HINT,
    OWN_ATTACK_HINT_OTHER,
    RollSpec,
    aimed_attack,
    follow_ups_for_result,
    is_team_call,
    outcome_is_failure,
    own_attack_save,
    resistance_outcome,
    spec_parts,
    targetable_attack,
)
from mm_companion.core.session.model import KIND_MOD, KIND_NOTE, KIND_REQUEST, KIND_ROLL
from mm_companion.ui import theme
from mm_companion.ui.session_bridge import SessionBridge
from mm_companion.ui.svg_assets import tinted_svg_pixmap
from mm_companion.ui.toasts import announce
from mm_companion.ui.widgets import (
    HelpButton,
    WrappingButton,
    discard_widget,
    muted_style,
    tinted_style,
)

#: Marks a roll only the GM can see. Shown on the GM's own history; a player's
#: copy never receives a hidden roll at all.
HIDDEN_MARK = "👁"
#: How a lucky re-roll (``reroll`` on the record) is named after its label, so a
#: die that could not come up under 11 never passes for an ordinary one.
REROLL_MARK = "(reroll)"

#: The small button on a card whose roll put conditions on a creature by itself.
UNDO_MARK = "↶"

#: What a roll answered *as* a creature is attributed to after its name: "Thug (GM)".
ACTOR_SEAT = "GM"


@dataclass(frozen=True)
class AnswerContext:
    """Where a roll button on a history card was pressed, for whoever answers it.

    ``seq`` is the card's own (a request's, or the roll a follow-up chip hangs off);
    ``source`` is who provoked it — an impression's ``{source}``; ``provoking`` is the
    spec of the roll the chip follows, ``None`` on a request card. ``critical`` says
    that roll was a **critical hit** — an attack's natural 20 that counted, not a
    minion's and not a routine 10 — which a minion answering it takes with no save at
    all (PDF p197).
    """

    seq: int | None = None
    source: str = ""
    provoking: RollSpec | None = None
    critical: bool = False


def roll_button(
    spec: RollSpec,
    caption: str,
    tooltip: str,
    on_roll: Callable[[RollSpec], None],
    on_plain: Callable[[RollSpec], None] | None = None,
) -> QPushButton:
    """A history card's roll button: *on_roll* on a click, *on_plain* on a right-click.

    The right-click is the GM's "roll it as written, for nobody" beside a click that
    asks whom to roll it for. Without *on_plain* a right-click does nothing.
    """
    # Wrapping: a roll's caption is the longest thing on a card, and a one-line
    # button held the card — and the history — open at its width.
    button = WrappingButton(caption)
    button.setCursor(Qt.CursorShape.PointingHandCursor)
    button.setToolTip(tooltip)
    button.clicked.connect(lambda _=False, s=spec: on_roll(s))
    if on_plain is not None:
        button.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        button.customContextMenuRequested.connect(lambda _pos, s=spec: on_plain(s))
    return button


def undo_button(tooltip: str, on_undo: Callable[[], None]) -> QPushButton:
    """The small ↶ a card shows while what its roll applied can still be taken back."""
    button = QPushButton(UNDO_MARK)
    button.setToolTip(tooltip)
    button.setCursor(Qt.CursorShape.PointingHandCursor)
    button.setFixedWidth(int(theme.metric("column.roll-button")))
    button.clicked.connect(lambda _=False: on_undo())
    return button


#: How many cards the panel keeps on screen. The log itself is unbounded and
#: lives on the server; a few hundred widgets is already more than anyone
#: scrolls, and every one of them costs layout on each new roll.
MAX_CARDS = 200

EMPTY_TEXT = "No table rolls yet."

#: Narrowest a roll history may get. A card carries a name, a headline and its
#: star; below this its buttons truncate. Both histories pin this as a floor — a
#: scroll area asks for almost nothing on its own, so without it a history is
#: squeezed to a sliver by whatever it shares its space with (and, for the Dice
#: block, a reflow would read that sliver as "a row fits here").
MIN_HISTORY_WIDTH = 260

#: Narrowest a roll history may actually be squeezed to. :data:`MIN_HISTORY_WIDTH` is
#: what the reflow reads (a history *beside* the roller needs that much), but as a hard
#: minimum it held the Dice block wider than a window the user dragged thinner, and
#: the block clipped its right edge (the user's report, 2026-11-13). Below 260 a
#: card's buttons crowd its name; that is the user's call to make by dragging.
HISTORY_FLOOR_WIDTH = 140

#: How tall a roll history *asks* to be. A card is roughly 70px, so this is two of
#: them and the start of a third — enough that the list reads as a list. It is the
#: history's size **hint**, deliberately not its minimum: see
#: :data:`HISTORY_FLOOR_HEIGHT`.
MIN_HISTORY_HEIGHT = 200

#: Shortest a roll history may actually be squeezed to — one card.
#:
#: The distinction between this and :data:`MIN_HISTORY_HEIGHT` is the whole fix for
#: a bug worth remembering. A block's minimum is its *content's* height
#: (``BlockFrame.minimumSizeHint``), and the strip propagates that up to hold the
#: window open. With 200px pinned as a hard minimum, the history could never give
#: a pixel back — so the moment the roll panel grew (a stat clicked on the sheet
#: shows the spec chip) the whole Dice block grew with it, past the window, and the
#: strip answered with a scrollbar. The history is the elastic part of that block:
#: it is a list, it has its own scroll area, and shortening it is the honest way to
#: find room. So the *hint* asks for two cards and this floor is what it will
#: settle for. The width has no such split — the reflow's row/column decision reads
#: :data:`MIN_HISTORY_WIDTH` as a real minimum.
HISTORY_FLOOR_HEIGHT = 90


def size_history_scroll(scroll: QScrollArea) -> None:
    """Give a history's scroll area its floors, and hand back the size to ask for.

    Both histories — the private :class:`~mm_companion.ui.roller.history.LocalRollHistory`
    and the shared :class:`RollHistoryPanel` — are the same widget in every way
    that matters to a layout: a scrolling list of the same cards. So the three
    numbers that make one behave live here once, rather than being restated in a
    module that only differs in where its cards come from.

    Pair it with ``sizeHint`` returning :data:`HISTORY_SIZE_HINT`, which is the
    half a scroll area cannot be told: left alone it reports its *inner widget's*
    hint, so a history grew with every roll — and since a block's minimum is its
    content's preferred height, the Dice block's minimum climbed all session until
    the pinned strip could no longer fit it. A history is a scrolling list; what it
    wants is a readable window onto the log, not the whole log.
    """
    scroll.setMinimumWidth(HISTORY_FLOOR_WIDTH)
    scroll.setMinimumHeight(HISTORY_FLOOR_HEIGHT)


#: What a history asks for: two cards' worth, however long the log actually is.
#: See :func:`size_history_scroll` for the half of the bargain it belongs to.
HISTORY_SIZE_HINT = QSize(MIN_HISTORY_WIDTH, MIN_HISTORY_HEIGHT)

#: How many quick rolls the strip holds. A cap rather than a scroll: the strip
#: shares the Dice block with the roll controls and the die, so an unbounded list
#: of chips ratchets the block — and the pinned strip holding it — ever taller. Six
#: is two rows of chips in the narrow strip, and more than anyone reaches for.
MAX_QUICK_ROLLS = 6


#: The two natural faces worth celebrating, as :func:`natural_kind` names them.
NATURAL_TWENTY = "twenty"
NATURAL_ONE = "one"
#: The colour token each wears — the die's halo, its burst, a card's edge and badge.
NATURAL_TOKENS = {NATURAL_TWENTY: "dice.critical", NATURAL_ONE: "dice.fumble"}
#: The badge a card's number line carries for one, when its grade does not say it.
NATURAL_BADGES = {NATURAL_TWENTY: "★ Nat 20", NATURAL_ONE: "✖ Nat 1"}


def natural_kind(
    die: int,
    degree: int | None,
    critical: bool,
    *,
    routine: bool = False,
    lifted: bool = False,
) -> str | None:
    """Whether a roll came up a natural 20 or 1: :data:`NATURAL_TWENTY`,
    :data:`NATURAL_ONE`, or ``None``.

    A face is worth showing even when it adds no degree, as with a minion's 20.
    Routine checks and lifted re-rolls are excluded; an actual critical on a
    re-roll still identifies a genuine natural face.
    """
    if routine:
        return None
    if critical:
        return NATURAL_TWENTY if die == 20 else NATURAL_ONE
    if lifted:
        return None
    if die == 20:
        return NATURAL_TWENTY
    if die == 1:
        return NATURAL_ONE
    return None


def roll_natural(roll: dict) -> str | None:
    """:func:`natural_kind` for a history record."""
    if roll.get("kind", KIND_ROLL) != KIND_ROLL:
        return None
    degree = roll.get("degree")
    return natural_kind(
        int(roll.get("die", 0) or 0),
        None if degree is None else int(degree),
        bool(roll.get("critical")),
        routine=bool(roll.get("routine")),
        lifted=bool(roll.get("reroll")),
    )


def mark_natural(card: QFrame, roll: dict) -> str | None:
    """Edge a history card in gold for a natural 20, crimson for a natural 1, with a
    faint wash of the same behind it; returns which it was (``None``: neither).

    The number line carries the badge (:func:`roll_headline`); this is what makes the
    card stand out of a column of them at a glance.
    """
    kind = roll_natural(roll)
    if kind is None:
        return None
    token = NATURAL_TOKENS[kind]
    card.setObjectName("naturalCard")
    card.setProperty("natural", kind)
    card.setStyleSheet(
        "#naturalCard {"
        f" border: {int(theme.metric('border.width.emphasis'))}px solid {theme.color(token)};"
        f" border-radius: {int(theme.metric('radius.card'))}px;"
        f" background: {theme.wash(token, 0.10)};"
        "}"
    )
    return kind


def natural_badge_html(kind: str) -> str:
    """A natural 20 or 1 as a bold badge in its colour, for a number line."""
    colour = theme.color(NATURAL_TOKENS[kind])
    return (
        f"<span style='white-space:nowrap;color:{colour};font-weight:bold'>"
        f"{escape_rich_text(NATURAL_BADGES[kind])}</span>"
    )


def degree_label(degree: int | None, critical: bool, die: int) -> str:
    """Human-readable degree of success from the graded numbers themselves.

    The counterpart of :func:`mm_companion.ui.dice_roller.degree_text`, which
    grades a local :class:`~mm_companion.core.dice.CheckResult`. A roll that came
    off the wire is a plain dict instead, so this takes the numbers directly and
    both paths end up with exactly the same words.
    """
    if degree is None:
        return ""
    count = abs(degree)
    base = "Success" if degree > 0 else "Failure"
    text = base if count == 1 else f"{base} ({count} degrees)"
    if critical:
        text += " — Nat 20!" if die == 20 else " — Nat 1!"
    return text


def degree_html(degree: int | None, critical: bool, die: int, *, lead: str = "") -> str:
    """:func:`degree_label` as rich text that never breaks inside a phrase.

    In the narrow strip a result used to wrap as "Failure (2" over "degrees)". Each
    phrase is a ``white-space: nowrap`` span, so a line can still break before the "—"
    of a natural 1 or 20, but never inside "Failure (2 degrees)" or "— Nat 20!". A span
    rather than non-breaking spaces, so the words read the same to anything searching
    the text.

    *lead* goes inside the first phrase's span, so it never parts from it: the "· "
    between a total and its grade (:func:`roll_headline`) used to stay at the end of
    the line when the grade wrapped, a dot hanging off "21 vs DC 12 ·".
    """
    text = degree_label(degree, critical, die)
    if not text:
        return ""
    phrases = text.split(" — ")
    phrases[0] = f"{lead}{phrases[0]}"
    phrases[1:] = [f"— {phrase}" for phrase in phrases[1:]]
    # The natural 20 or 1 in its own colour and bold, not the grade's: it is the news.
    natural = ""
    if critical and len(phrases) > 1:
        token = NATURAL_TOKENS[NATURAL_TWENTY if die == 20 else NATURAL_ONE]
        natural = f";color:{theme.color(token)};font-weight:bold"
    return " ".join(
        f"<span style='white-space:nowrap{natural if index else ''}'>"
        f"{escape_rich_text(phrase)}</span>"
        for index, phrase in enumerate(phrases)
    )


def roll_parameters(roll: dict) -> dict:
    """The quick-roll parameters behind a shared roll — what its star saves.

    Its **name** as well as its numbers: a roll travels named (``label``), and a
    strip of chips reading ``+6``, ``+4``, ``+4`` is a puzzle a few rolls later.
    Saving is still one click with no dialog — the name is simply the one the roll
    already had, and the chip's own ▸ Rename… is for changing it afterwards.

    The **DC is deliberately not saved.** A quick roll is a roll you make often;
    the difficulty it is made against belongs to the situation in front of you, not
    to the roll, and a chip that silently re-armed the DC box with a number from
    last session graded everything after it against a difficulty nobody had chosen.
    """
    return {
        "name": str(roll.get("label", "")),
        "bonus": int(roll.get("bonus", 0)),
        "penalty": int(roll.get("penalty", 0)),
    }


def quick_roll_key(params: dict) -> tuple[str, int, int]:
    """A quick roll's identity: what it is called, and the numbers it loads.

    The name counts because it is no longer decoration typed on afterwards — it is
    saved from the roll, so "Strength +4" and "Dodge +4" are two different quick
    rolls, and a card's star must light for its own. This is what de-duplicates the
    strip and what a card matches itself against.

    The consequence to know: renaming a chip re-identifies it, so the star on the
    card it was saved from goes dark. That is the honest reading — the chip is not
    that roll any more — but it is why :meth:`DiceRollerPanel._rename_quick_roll`
    refuses a name that would collide with another chip.
    """
    # By the net: the roller has one two-way slider, so a roll is +3 or -3, never "+4
    # and -1". A chip saved before that (bonus 4, penalty 1) is the same quick roll as
    # the +3 it now loads, and a card from then still lights its star.
    net = int(params.get("bonus", 0)) - int(params.get("penalty", 0))
    return (str(params.get("name", "")), max(net, 0), max(-net, 0))


class QuickRollStar(QPushButton):
    """A card's star: save this roll to the quick-roll strip, or take it back out.

    Shared by both card classes — the local roller's :class:`RollCard` and the
    session's :class:`SessionRollCard` — so it lives here, the module they can both
    import (see :data:`MIN_HISTORY_WIDTH` for the same reason).

    It is a *state* as much as a button, which is the point: a roll already in the
    strip glows, so there is no need to look down at the chips to see whether this
    one is saved. Three looks, all from :meth:`set_state`:

    ``★`` lit — saved, and a click takes it back out again.
    ``☆`` muted — not saved, and there is room for it.
    ``☆`` disabled — not saved, and the strip is full (:data:`MAX_QUICK_ROLLS`).

    Deliberately no font size: the glyph rides the widget font, so it needs no size
    token, and nothing here sets ``font-size`` in a stylesheet (which would outrank
    a widget's own ``QFont`` — see the theme rules in
    ``docs/notes/theme.md``).
    """

    #: Kept the same in every state so the button's geometry doesn't jump as it
    #: lights up: the unsaved border is drawn in ``transparent``, not dropped.
    _WIDTH = 30

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setFixedWidth(self._WIDTH)
        self.setFlat(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self._saved = False
        self.set_state(False, True)
        fit_to_text_line(self)

    def is_saved(self) -> bool:
        """Whether this star is currently lit (its roll is in the strip)."""
        return self._saved

    def set_state(self, saved: bool, room: bool) -> None:
        """Light the star, mute it, or disable it for want of room."""
        self._saved = bool(saved)
        width = int(theme.metric("border.width.emphasis"))
        radius = int(theme.metric("radius.chip"))
        if saved:
            accent = theme.color("accent.dice")
            self.setText("★")
            self.setEnabled(True)
            self.setToolTip("In the quick rolls — click to take it out again")
            self.setStyleSheet(
                f"color: {accent};"
                f" background: {theme.wash('accent.dice', 0.25)};"
                f" border: {width}px solid {accent};"
                f" border-radius: {radius}px;"
                " padding: 0px;"
            )
            return
        self.setText("☆")
        self.setEnabled(room)
        if room:
            self.setToolTip("Save this roll to the quick rolls")
        else:
            self.setToolTip(
                f"The quick rolls are full ({MAX_QUICK_ROLLS}) — take one out to save this"
            )
        self.setStyleSheet(
            f"color: {theme.color('text.muted.rich')};"
            " background: transparent;"
            f" border: {width}px solid transparent;"
            f" border-radius: {radius}px;"
            " padding: 0px;"
        )


def concise_outcome(outcome: str) -> tuple[str, str]:
    """Keep a conditional caveat off the result line, available behind a warning."""
    match = re.fullmatch(r"(.*?) \((unless\b.*)\)", outcome, re.IGNORECASE)
    return (match[1], match[2]) if match else (outcome, "")


def outcome_widget(outcome: str, *, failed: bool) -> QWidget:
    text, warning = concise_outcome(outcome)
    line = QLabel(f"{escape_rich_text(text)}!")
    line.setWordWrap(True)
    line.setStyleSheet(tinted_style("tint.worse" if failed else "tint.warning", bold=True))
    if not warning:
        return line
    holder = QWidget()
    row = QHBoxLayout(holder)
    row.setContentsMargins(0, 0, 0, 0)
    row.setSpacing(int(theme.metric("space.xxs")))
    row.addWidget(line, 1)
    help_button = HelpButton(warning, holder)
    # A font's warning glyph can sit below the centre of the round help button.
    help_button.setText("")
    help_button.setAccessibleName("Outcome warning")
    inset = 2 * int(theme.metric("border.width"))
    size = help_button.size() - QSize(inset, inset)
    help_button.setIconSize(size)
    help_button.setIcon(
        QIcon(
            tinted_svg_pixmap(
                "assets/control-warning.svg",
                size,
                help_button.devicePixelRatioF(),
                theme.color("tint.warning"),
            )
        )
    )
    row.addWidget(help_button)
    return holder


def chain_widgets(
    spec: object,
    *,
    die: int,
    degree: int | None,
    on_follow_up: Callable[[RollSpec], None],
    own: bool = False,
    total: int | None = None,
    on_plain: Callable[[RollSpec], None] | None = None,
    added_success: bool = True,
) -> list[QWidget]:
    """What a rolled :class:`RollSpec` adds under its history card: the chain.

    Two things, either or neither:

    * a **follow-up button** when the roll provoked another one and landed — an
      attack that hit makes its target save, and the button primes that save with
      its DC already filled in, adjusted for a critical hit or a natural 1
      (:func:`~mm_companion.core.rules.follow_ups_for_result`), one per roll
      it provoked;
    * an **outcome line** — "Incapacitated!" on a failed save, or the Hit a *made*
      Toughness save still costs, rather than a bare "2 degrees of failure".

    This goes on **every** card, not only one's own, and that is the point of the
    whole chain: the player rolls the attack, and the target's player — reading the
    same history — clicks the save straight off it. The spec travels with the roll
    (see ``docs/mm-session-architecture.md``); the crit adjustment and the ladder
    lookup are then computed here from the broadcast die and degree, so every screen
    at the table derives the same chip and the same sentence without the server
    knowing a single rule.

    Accepts the spec as a :class:`RollSpec` or as the plain dict it arrives as.
    ``total`` is the roll's total, which an *opposed* follow-up (resisting an
    impression) takes as its DC. ``added_success`` is false for a minion's roll (the
    record's ``minion``), whose natural 20 raises no follow-up's DC.

    The follow-up arrives with the reader's own resistance filled in
    (:func:`~mm_companion.core.rules.localize_spec`, applied downstream by the Dice
    block) — on **one's own** card too. ``own`` marks that case
    (:func:`~mm_companion.core.rules.own_attack_save`): the roller is resisting their
    own attack, and the result carries a ⚠ saying so (:func:`own_attack_mark`). It
    used to roll a bare d20 there instead, which read as the app forgetting the
    roller's Toughness.
    """

    resolved = spec if isinstance(spec, RollSpec) else RollSpec.from_dict(spec)
    if resolved is None:
        return []
    widgets: list[QWidget] = []
    # Usually one; a Linked power's single attack lands a save per effect, each its own.
    for follow_up in follow_ups_for_result(
        resolved, die, degree, load_game_data(), total, added_success=added_success
    ):
        if own:
            follow_up = own_attack_save(follow_up)
        widgets.append(
            roll_button(
                follow_up,
                f"🎲 {follow_up.label}",
                follow_up.hint or f"Roll {follow_up.label}",
                on_follow_up,
                on_plain,
            )
        )
    outcome = resistance_outcome(resolved, degree)
    if outcome:
        widgets.append(outcome_widget(outcome, failed=outcome_is_failure(degree)))
    return widgets


def request_caption(spec: RollSpec) -> str:
    """What a requested roll is called on its button: the trait, and any DC."""

    return f"{spec.label} vs. DC {spec.dc}" if spec.dc is not None else spec.label


def request_widgets(
    spec: object,
    *,
    on_roll: Callable[[RollSpec], None],
    on_plain: Callable[[RollSpec], None] | None = None,
) -> list[QWidget]:
    """What a *requested* roll adds under its card: the one button that rolls it.

    Deliberately not :func:`chain_widgets`, which asks a rolled spec what it
    *provoked* — it needs a ``follow_up`` and a degree that passed. A request is
    not something a roll provoked; it **is** the roll, sitting in the history
    waiting for somebody to make it. Wrapping it as its own follow-up to reuse
    that function would mean a spec whose label nothing ever reads.

    Nor does it mark the roll as :func:`chain_widgets` marks a save on one's own card
    (:attr:`~RollSpec.own_attack`): someone who asks the table to roll Perception is
    asking themselves too, and that is nothing to warn about.
    """

    resolved = spec if isinstance(spec, RollSpec) else RollSpec.from_dict(spec)
    if resolved is None:
        return []
    choices = [resolved]
    if resolved.dc_if_resisted is not None:
        # A save offered at two DCs — an area's, at full rank or at half after a made
        # Dodge: one button each, so whoever answers picks the one that is theirs.
        plain = replace(resolved, dc_if_resisted=None, note_if_resisted="")
        half = f"{resolved.label} (half)"
        if resolved.note_if_resisted:
            half = f"{half} — {resolved.note_if_resisted}"
        choices = [
            replace(plain, label=f"{resolved.label} (full)"),
            replace(plain, label=half, dc=resolved.dc_if_resisted),
        ]
    buttons: list[QWidget] = []
    for choice in choices:
        buttons.append(
            roll_button(
                choice,
                f"🎲 {request_caption(choice)}",
                choice.hint or f"Roll {choice.label} on this sheet",
                on_roll,
                on_plain,
            )
        )
    return buttons


#: The small sign beside a roll whose roller resisted their own attack.
OWN_ATTACK_MARK = "⚠"


def own_attack_mark(spec: object, *, own: bool = True) -> QLabel | None:
    """The ⚠ a card puts by its ☆ when its roll resisted its roller's own attack.

    ``None`` for any other roll. *own* says whether the reader made the roll: the
    hover says "you" only to them. Its words are on hover, not on the card, since
    the roll is otherwise an ordinary save.
    """
    resolved = spec if isinstance(spec, RollSpec) else RollSpec.from_dict(spec)
    if resolved is None or not resolved.own_attack:
        return None
    mark = QLabel(OWN_ATTACK_MARK)
    mark.setStyleSheet(tinted_style("tint.warning", bold=True))
    mark.setToolTip(OWN_ATTACK_HINT if own else OWN_ATTACK_HINT_OTHER)
    return mark


def reroll_label(label: str, reroll: bool) -> str:
    """*label* as a roll is named — with :data:`REROLL_MARK` after it for a re-roll."""
    if not reroll:
        return label
    return f"{label} {REROLL_MARK}" if label else REROLL_MARK


def roll_actor(roll: dict) -> str:
    """The creature a roll was made *as* (an NPC the GM answered with), or ``""``."""
    spec = RollSpec.from_dict(roll.get("spec"))
    return spec.actor if spec is not None else ""


def roll_heading(roll: dict) -> str:
    """A roll's first line, as rich text: who rolled it, and what it was.

    A roll made *as* a creature is headed by the creature, the seat after it in
    brackets ("Thug (GM)"), and its label loses the "Thug: " it carries for a table
    that does not know the field.
    """
    who = str(roll.get("player_name", "")) or "Someone"
    text = str(roll.get("label", ""))
    actor = roll_actor(roll)
    if actor:
        who = f"{actor} ({ACTOR_SEAT})"
        if text.startswith(f"{actor}: "):
            text = text[len(actor) + 2 :]
    label = reroll_label(text, bool(roll.get("reroll")))
    heading = f"<b>{escape_rich_text(who)}</b>"
    if roll.get("hidden"):
        heading = f"{HIDDEN_MARK} {heading}"
    if label:
        heading += (
            f" <span style='color:{theme.color('text.muted.rich')}'>"
            f"— {escape_rich_text(label)}</span>"
        )
    return heading


#: What a routine check (take 10) shows where the die would be.
ROUTINE_WORD = "take 10"
#: The breakdown's line for the modifier box when nothing named was loaded.
MODIFIER_PART = "Modifier"
#: ...and for what the box added on top of a loaded trait.
CIRCUMSTANCE_PART = "Circumstance"


def _signed(amount: int) -> str:
    """``+4`` / ``−2`` with a real minus sign, for a line people read."""
    return f"{amount:+d}".replace("-", "−")


def _other_die(roll: dict) -> int:
    """The die an Aim roll dropped (rolled twice, the higher kept), or 0."""
    other = roll.get("other_die")
    if isinstance(other, int) and not isinstance(other, bool) and other > 0:
        return other
    return 0


def roll_working(
    die: int, modifier: int, *, routine: bool = False, other_die: int = 0, total_html: str = ""
) -> str:
    """How a total was reached, as rich text: the die, the net bonus or penalty, the total.

    ``19 + 4 = 23``, ``7 − 2 = 5``, ``take 10 + 4 = 14``; with nothing added, just the
    die — the die *is* the total. A dropped Aim die is struck through beside the kept
    one. The die and the modifier are muted and the total is bold (or *total_html*, for
    a caller that sizes or tints it), so the eye lands on the number that counts.
    Everything else a roll was made of is on hover (:func:`roll_breakdown`).
    """
    muted = theme.color("text.muted.rich")
    total = total_html or f"<b>{die + modifier}</b>"
    shown = ROUTINE_WORD if routine else str(die)
    if other_die and not routine:
        # Aim: both dice, then the one kept — "best of 4 and 15 → 15 + 4 = 19". The
        # dropped one used to be a struck-through number beside the kept one, which
        # nobody read as "rolled twice" (the user's report, 2026-11-13).
        low, high = sorted((die, other_die))
        shown = f"best of {low} and {high} → {die}"
    if not modifier and not routine and not other_die:
        return total
    working = shown
    if modifier:
        sign = "+" if modifier > 0 else "−"
        working = f"{shown} {sign} {abs(modifier)}"
    return f"<span style='color:{muted}'>{working} =</span> {total}"


def result_words(roll: dict, degree: int) -> str:
    """Name the actual decision, rather than making players decode a checkmark."""
    spec = RollSpec.from_dict(roll.get("spec"))
    if spec is not None:
        if targetable_attack(spec):
            return "Hit" if degree > 0 else "Miss"
        if (
            spec.ladder is not None
            or spec.kind == KIND_POWER_SAVE
            or spec.label.startswith("Resist ")
        ):
            return "Resisted" if degree > 0 else "Failed resistance"
    return "Success" if degree > 0 else "Failure"


def roll_headline(roll: dict) -> str:
    """A roll's number line, as rich text: the die, the net bonus or penalty, the total,
    and how it went (``19 + 4 = 23 vs DC 15 · Success``).

    Only those: what the bonus is made of is on hover (:func:`roll_breakdown`). The
    degree rides on the **same line** as the total rather than one of its own. A history
    is a column of these in a strip a few cards tall, and the line a degree used to take
    was a third of every card — the difference between three rolls in view and five.
    """
    die = int(roll.get("die", 0))
    modifier = int(roll.get("bonus", 0)) - int(roll.get("penalty", 0))
    headline = roll_working(
        die, modifier, routine=bool(roll.get("routine")), other_die=_other_die(roll)
    )
    dc = roll.get("dc")
    if dc is not None and not label_names_dc(str(roll.get("label", "")), int(dc)):
        headline += f" vs DC {int(dc)}"
    degree = roll.get("degree")
    # The "·" rides at the head of what follows it, so a wrap puts it at the start of
    # the next line rather than leaving it hanging off the end of this one.
    if degree is not None:
        colour = theme.color("tint.better" if int(degree) > 0 else "tint.worse")
        words = degree_html(int(degree), bool(roll.get("critical")), die, lead="· ")
        words = words.replace(
            "Success" if int(degree) > 0 else "Failure", result_words(roll, int(degree)), 1
        )
        headline += f" <span style='color:{colour}'>{words}</span>"
    if not roll.get("critical") and (natural := roll_natural(roll)) is not None:
        # Ungraded, nothing else says it: the badge does.
        headline += f" <span style='white-space:nowrap'>· {natural_badge_html(natural)}</span>"
    return headline


def label_names_dc(label: str, dc: int | None) -> bool:
    """Whether a roll's *label* already says the DC it was rolled against.

    A save is named for it — "Toughness vs. 18" — so a number line adding "vs DC 18"
    under that heading said the same thing twice. Those lines leave it out when the
    heading has it; the hover breakdown still says it in full.
    """
    if dc is None or not label:
        return False
    return re.search(rf"(?:\bvs\.?|\bDC)\s*{int(dc)}\b", label) is not None


def breakdown_lines(roll: dict) -> list[tuple[str, str]]:
    """Every line of a roll's hover breakdown, as ``(name, value)`` text pairs.

    The die (or the routine 10, or the kept die of two), then each part of the loaded
    trait's modifier as its spec names them (:func:`~mm_companion.core.rules.spec_parts`
    — "Strength +4", "Athletics ranks +5", "All-Out Attack +3"), then whatever the
    modifier box added on top, then the total.
    """
    die = int(roll.get("die", 0))
    modifier = int(roll.get("bonus", 0)) - int(roll.get("penalty", 0))
    other = _other_die(roll)
    if roll.get("routine"):
        lines = [("Take 10", str(die))]
    elif other:
        low, high = sorted((die, other))
        lines = [("Two d20s (Aim)", f"{low} and {high}"), ("Kept, the higher", str(die))]
    elif roll.get("reroll"):
        lines = [("d20, lucky reroll", str(die))]
    else:
        lines = [("d20", str(die))]
    spec = RollSpec.from_dict(roll.get("spec"))
    named = spec_parts(spec) if spec is not None else ()
    lines += [(name, _signed(amount)) for name, amount in named]
    rest = modifier - sum(amount for _name, amount in named)
    if rest:
        lines.append((CIRCUMSTANCE_PART if named else MODIFIER_PART, _signed(rest)))
    lines.append(("Total", str(die + modifier)))
    return lines


def roll_breakdown(roll: dict) -> str:
    """A roll's hover breakdown as rich text: what was rolled, every stat, bonus and
    penalty that went into it, the total, and how it went against the DC."""
    label = reroll_label(str(roll.get("label", "")), bool(roll.get("reroll")))
    dc = roll.get("dc")
    degree = roll.get("degree")
    verdict = ""
    if dc is not None:
        verdict = f"vs DC {int(dc)}"
        if degree is not None:
            words = degree_label(int(degree), bool(roll.get("critical")), int(roll.get("die", 0)))
            verdict += f" — {words}"
    return _breakdown_html(label, breakdown_lines(roll), verdict)


def _breakdown_html(label: str, lines: list[tuple[str, str]], verdict: str) -> str:
    """A breakdown as rich text: *label* in bold, *lines* as a table whose last row is
    bold, and *verdict* muted under it."""
    rows = []
    for index, (name, value) in enumerate(lines):
        last = index == len(lines) - 1
        style = " style='font-weight:bold'" if last else ""
        rows.append(
            f"<tr><td{style}>{escape_rich_text(name)}</td>"
            f"<td align='right'{style}>&nbsp;&nbsp;{escape_rich_text(value)}</td></tr>"
        )
    html = f"<b>{escape_rich_text(label)}</b>" if label else ""
    html += f"<table cellspacing='0' cellpadding='1'>{''.join(rows)}</table>"
    if verdict:
        muted = theme.color("text.muted.rich")
        html += f"<span style='color:{muted}'>{escape_rich_text(verdict)}</span>"
    return html


def staged_working(modifier: int, *, twice: bool = False) -> str:
    """What a roll *will* be, before the die is thrown: ``d20 + 1``, ``d20 − 2``, plain
    ``d20``, or ``best of 2d20 + 4`` for a roll made twice (Aim)."""
    dice = "best of 2d20" if twice else "d20"
    if not modifier:
        return dice
    return f"{dice} {'+' if modifier > 0 else '−'} {abs(modifier)}"


def staged_breakdown(
    spec: RollSpec | None, circumstance: int, dc: int | None, *, twice: bool = False
) -> str:
    """The hover over the roller's preview: what the next roll is made of.

    The same table a rolled card's hover shows (:func:`roll_breakdown`), with no die
    yet: each part of the loaded trait's modifier (the action lines among them), then
    the modifier box, then the roll as it will be made.
    """
    named = spec_parts(spec) if spec is not None else ()
    lines = [(name, _signed(amount)) for name, amount in named]
    if circumstance:
        lines.append((CIRCUMSTANCE_PART if named else MODIFIER_PART, _signed(circumstance)))
    total = sum(amount for _name, amount in named) + circumstance
    lines.append(("Roll", staged_working(total, twice=twice)))
    label = spec.label if spec is not None else ""
    return _breakdown_html(label, lines, "" if dc is None else f"vs DC {int(dc)}")


def _rich(text: str) -> QLabel:
    label = QLabel(text)
    label.setTextFormat(Qt.TextFormat.RichText)
    label.setWordWrap(True)
    return label


def toast_widgets(entry: dict) -> list[QWidget]:
    """A history entry as a notification reads it: who, what, and how it went.

    No buttons — a notification is read at a glance from the corner of the screen,
    and the history card it mirrors is where the follow-up chip and the star live.
    """
    kind = entry.get("kind", KIND_ROLL)
    who = escape_rich_text(str(entry.get("player_name", "")) or "Someone")
    if kind in (KIND_NOTE, KIND_MOD):
        text = QLabel(str(entry.get("text", "")))
        text.setTextFormat(Qt.TextFormat.PlainText)
        text.setWordWrap(True)
        text.setStyleSheet(muted_style(italic=True))
        return [_rich(f"<b>{who}</b>"), text]
    if kind == KIND_REQUEST:
        spec = RollSpec.from_dict(entry.get("spec"))
        widgets = [_rich(f"Requested by <b>{who}</b>")]
        if spec is not None:
            ask = QLabel(f"🎲 {request_caption(spec)}")
            ask.setWordWrap(True)
            ask.setStyleSheet(tinted_style("accent.dice", bold=True))
            widgets.append(ask)
        return widgets
    return [_rich(roll_heading(entry)), _rich(roll_headline(entry))]


def toast_accent(entry: dict) -> str | None:
    """The colour of a notification's edge: how the roll went, or what it is."""
    kind = entry.get("kind", KIND_ROLL)
    if kind == KIND_REQUEST:
        return theme.color("accent.dice")
    if kind != KIND_ROLL:
        return None
    natural = roll_natural(entry)
    if natural is not None:
        return theme.color(NATURAL_TOKENS[natural])
    degree = entry.get("degree")
    if degree is None:
        return theme.color("accent.dice")
    return theme.color("tint.better" if int(degree) > 0 else "tint.worse")


def announce_entry(entry: dict, source: QWidget | None) -> None:
    """Pop a *live* history entry up as a notification (see :mod:`~.toasts`).

    Keyed by the server's sequence number, so the same roll fed to two histories in
    this app — a GM window and a sheet — is announced once. A negative ``seq`` is a
    window's own off-air counter and identifies nothing outside it.
    """
    seq = entry.get("seq")
    key = ("seq", seq) if isinstance(seq, int) and seq > 0 else None
    announce(lambda: toast_widgets(entry), key=key, accent=toast_accent(entry), source=source)


def heading_row(info: QVBoxLayout, line: QWidget) -> QHBoxLayout:
    """Put *line* at the top of a card, and hand back the row its small buttons go in.

    A card's small buttons (☆, Show, ↶, ✕) sit beside its first line rather than down
    its side: they take their width from the one line that wraps most gracefully — a
    name, a label — and every line below has the card's whole width. Down the side,
    they made the card that much wider all the way down, roll buttons included.
    """
    top = QHBoxLayout()
    top.setSpacing(int(theme.metric("space.sm")))
    top.addWidget(line, stretch=1)
    buttons = QHBoxLayout()
    buttons.setSpacing(int(theme.metric("space.xxs")))
    top.addLayout(buttons)
    info.insertLayout(0, top)
    return buttons


#: The dynamic property a card's small button carries when it shows only while the
#: pointer is over its card (see :func:`show_on_hover`).
SHOW_ON_HOVER = "mmShowOnHover"


def show_on_hover(button: QWidget) -> QWidget:
    """Hide *button* until the pointer is over its card, keeping its room meanwhile.

    For the ✕ on a card: removing a roll is rare, and a bordered ✕ on every card was
    the loudest thing in the history, louder than the star beside it. The room is kept
    so the heading beside it wraps the same either way and nothing moves under the
    pointer — the quick-roll pills' ``×`` makes the same bargain. The card shows it
    (:func:`reveal_hover_buttons`, from its enter and leave events).
    """
    policy = button.sizePolicy()
    policy.setRetainSizeWhenHidden(True)
    button.setSizePolicy(policy)
    button.setProperty(SHOW_ON_HOVER, True)
    button.hide()
    return button


def reveal_hover_buttons(card: QWidget, shown: bool) -> None:
    """Show or hide every :func:`show_on_hover` button on *card*."""
    for child in card.findChildren(QPushButton):
        if child.property(SHOW_ON_HOVER):
            child.setVisible(shown)


def remove_button(tooltip: str, on_remove: Callable[[], None]) -> QPushButton:
    """The ✕ on a card: flat, and shown only while the pointer is over the card."""
    button = QPushButton("✕")
    button.setFlat(True)
    button.setCursor(Qt.CursorShape.PointingHandCursor)
    button.setToolTip(tooltip)
    button.setFixedWidth(int(theme.metric("column.roll-button")))
    button.setStyleSheet("padding: 0px;")
    fit_to_text_line(button)
    button.clicked.connect(lambda _=False: on_remove())
    show_on_hover(button)
    return button


def fit_to_text_line(button: QWidget) -> None:
    """Make a card's small button one line of card text tall, so its glyph sits level
    with the card's first line beside it (:func:`heading_row` tops them both).

    At a button's own height the ☆ stood a few pixels above or below the line it
    belonged to — which way depended on how tall the platform drew the button. The
    button carries no padding of its own (its caller's stylesheet says so); the room
    is the line and the button's border either side.
    """
    border = int(theme.metric("border.width.emphasis"))
    button.setFixedHeight(button.fontMetrics().height() + 2 * border)


#: How long a pause between two entries is before the newer one says so.
GAP_SECONDS = 10 * 60


def entry_time(entry: dict) -> datetime | None:
    """When a log entry was made, in local time — ``None`` when it does not say."""
    raw = entry.get("timestamp")
    if not isinstance(raw, str) or not raw:
        return None
    try:
        when = datetime.fromisoformat(raw)
    except ValueError:
        return None
    return when.astimezone() if when.tzinfo is not None else when


def gap_text(previous: datetime | None, when: datetime | None) -> str:
    """What a card says about the pause before it, or ``""`` when there was none worth
    saying: "25 min later", "2 h 5 min later", or the date and time across a day."""
    if previous is None or when is None:
        return ""
    if previous.tzinfo is None or when.tzinfo is None:
        previous, when = previous.replace(tzinfo=None), when.replace(tzinfo=None)
    seconds = (when - previous).total_seconds()
    if seconds < GAP_SECONDS:
        return ""
    if when.date() != previous.date():
        return when.strftime("%a %d %b · %H:%M")
    minutes = int(seconds // 60)
    hours, minutes = divmod(minutes, 60)
    if not hours:
        return f"{minutes} min later"
    return f"{hours} h {minutes} min later" if minutes else f"{hours} h later"


def latest_time(card: QWidget) -> datetime | None:
    """The newest moment a card on screen stands for (see :func:`stamp_card`)."""
    return getattr(card, "when", None)


def stamp_card(card: QWidget, when: datetime | None, previous: datetime | None) -> None:
    """Say when *card*'s entry was made: on hover, and above its heading after a pause.

    A long session's history used to be one undifferentiated column — the fight before
    the break read as part of the one after it. The time is the card's tooltip (its
    buttons keep their own), and a card made :data:`GAP_SECONDS` or more after the one
    below it opens with a muted line saying how long it had been. The line is part of
    the card rather than a widget between two, so striking, trimming or replaying
    cards can never leave one stranded.
    """
    card.when = when
    refresh_card_tooltip(card)
    if when is None:
        return
    text = gap_text(previous, when)
    layout = card.layout()
    info = layout.itemAt(0).layout() if layout is not None and layout.count() else None
    if not text or info is None:
        return
    gap = QLabel(f"⋯ {text}")
    gap.setObjectName("timeGap")
    gap.setStyleSheet(muted_style(italic=True))
    info.insertWidget(0, gap)


def refresh_card_tooltip(card: QWidget) -> None:
    """Put *card*'s hover on the **whole card**: how its rolls were made, then its time.

    The breakdown was on the number line alone, and a group table had none at all, so
    the cards that most needed explaining (an impression, an area, an attack with
    maneuvers on it) explained nothing to a pointer anywhere else on them (the user's
    report, 2026-11-13). A card's labels have no tooltip of their own, so a hover
    anywhere on it lands here; its buttons keep theirs. *card* says what it holds with
    ``hover_text()`` (rich text, or ``""``), and :func:`stamp_card` gives it ``when``.
    """
    hover = getattr(card, "hover_text", None)
    parts = [hover() if callable(hover) else ""]
    when = getattr(card, "when", None)
    if when is not None:
        muted = theme.color("text.muted.rich")
        parts.append(f"<span style='color:{muted}'>{when:%H:%M}</span>")
    text = "<br>".join(part for part in parts if part)
    card.setToolTip(f"<qt>{text}</qt>" if text else "")


#: Between two rolls' breakdowns in one hover.
BREAKDOWN_RULE = "<hr>"


def fit_button(text: str) -> QPushButton:
    """A push button only as wide as its caption — not the platform's default width."""
    button = QPushButton(text)
    pad = int(theme.metric("space.lg")) + int(theme.metric("border.width"))
    button.setFixedWidth(button.fontMetrics().horizontalAdvance(text) + 2 * pad)
    return button


def tighten_card(layout: QHBoxLayout, info: QVBoxLayout) -> None:
    """Pack a history card's lines close: the strip shows more rolls at once."""
    small = int(theme.metric("space.sm"))
    layout.setContentsMargins(int(theme.metric("space.md")), small, small, small)
    layout.setSpacing(small)
    info.setSpacing(int(theme.metric("space.xxs")))


class HistoryCard(QFrame):
    """What every card in a history has in common: an id, and a star or not.

    The two histories hold a mix of rolls and notes, and the things done *to* a
    card — striking it by ``seq``, telling it what the quick-roll strip holds —
    have to work whichever it is. So they are declared here and a note simply
    inherits the do-nothing versions.
    """

    def __init__(self, seq: object = None, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setFrameShape(QFrame.Shape.StyledPanel)
        # A session entry has a positive seq; a pre-hosting (offline) roll is given
        # a negative one so it too has a stable id to remove by. Only an entry with
        # no id at all cannot be struck.
        self.seq = seq if isinstance(seq, int) else None
        #: When the entry was made (see :func:`stamp_card`), or ``None``.
        self.when: datetime | None = None

    def set_save_state(self, saved_keys: set, room: bool) -> None:
        """No-op unless the card carries a star (see :class:`SessionRollCard`)."""

    def hover_text(self) -> str:
        """What the card says on hover besides its time (:func:`refresh_card_tooltip`)."""
        return ""

    def enterEvent(self, event) -> None:  # noqa: N802 - Qt override
        reveal_hover_buttons(self, True)
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:  # noqa: N802 - Qt override
        reveal_hover_buttons(self, False)
        super().leaveEvent(event)


class NoteCard(HistoryCard):
    """A line in the history that nobody rolled: "spent a hero point — 2 left".

    Deliberately plain beside a roll card — no headline number, no star, no chain.
    A note is context for the rolls around it, so it reads as an aside rather than
    competing with them for the eye.

    The GM can strike one exactly like a roll (``can_remove``): it took a sequence
    number from the same counter, which is the whole reason a note is a record in
    the log rather than a message beside it.
    """

    removeRequested = Signal(int)

    def __init__(
        self,
        note: dict,
        *,
        show_author: bool = True,
        can_remove: bool = False,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(note.get("seq"), parent)

        layout = QHBoxLayout(self)
        info = QVBoxLayout()
        tighten_card(layout, info)

        buttons: QHBoxLayout | None = None
        if show_author:
            who = str(note.get("player_name", "")) or "Someone"
            name_line = QLabel(f"<b>{escape_rich_text(who)}</b>")
            name_line.setTextFormat(Qt.TextFormat.RichText)
            name_line.setWordWrap(True)
            buttons = heading_row(info, name_line)

        # Plain text explicitly: a QLabel defaults to AutoText and will render this
        # as HTML the moment it looks like markup. The sentence comes off the wire
        # from another player, and every other peer-supplied string in this file is
        # escaped for exactly that reason.
        text = QLabel(str(note.get("text", "")))
        text.setTextFormat(Qt.TextFormat.PlainText)
        text.setWordWrap(True)
        text.setStyleSheet(muted_style(italic=True))
        info.addWidget(text)

        layout.addLayout(info, stretch=1)

        if can_remove and self.seq is not None:
            remove = remove_button(
                "Remove this note from the history", lambda: self.removeRequested.emit(self.seq)
            )
            if buttons is not None:
                buttons.addWidget(remove, alignment=Qt.AlignmentFlag.AlignTop)
            else:
                layout.addWidget(remove, alignment=Qt.AlignmentFlag.AlignVCenter)


class RequestCard(HistoryCard):
    """A roll somebody asked for: who asked, for what, and a button to answer it.

    The third kind of entry, and it reads as a note that can be acted on — an
    author line and a muted sentence, then the button. It is not a
    :class:`SessionRollCard` because nothing was rolled: there is no number to
    headline, no degree, and no parameters worth saving as a quick roll (the
    button loads the trait, which is the better version of that).

    The ``✕`` is the GM's in the shared log, exactly as it is on a note: a request
    took a sequence number from the same counter, which is the whole reason it is a
    record rather than a message beside it — and a call the table has answered is
    worth striking. In the *private* history it is everyone's, since every card
    there is one's own and each already carries a way to be thrown away.
    """

    removeRequested = Signal(int)
    #: This card's button was pressed — roll this spec here, on this sheet.
    rollRequested = Signal(object)
    #: This card's button was right-clicked — the GM's "roll it as written".
    rollPlain = Signal(object)

    def __init__(
        self,
        request: dict,
        *,
        show_author: bool = True,
        can_remove: bool = False,
        own_names: frozenset[str] = frozenset(),
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(request.get("seq"), parent)

        layout = QHBoxLayout(self)
        info = QVBoxLayout()
        tighten_card(layout, info)

        # "Requested by X" rather than "X asks for a roll", because the subject is
        # not always a third party: off the air the asker is the reader, and the
        # private history names them "you" — which the second phrasing cannot take
        # without disagreeing with its own verb.
        buttons: QHBoxLayout | None = None
        if show_author:
            who = str(request.get("player_name", "")) or "Someone"
            name_line = QLabel(f"Requested by <b>{escape_rich_text(who)}</b>")
            name_line.setTextFormat(Qt.TextFormat.RichText)
            name_line.setWordWrap(True)
            buttons = heading_row(info, name_line)

        # Who the roll is for — the players an area caught, the one a GM asked. Anyone
        # may still answer it (an ally interposing), but the ones it names should not
        # have to hunt for it.
        spec = RollSpec.from_dict(request.get("spec"))
        self.for_reader = False
        if spec is not None and spec.targets:
            self.for_reader = bool(own_names & set(spec.targets))
            names = escape_rich_text(", ".join(spec.targets))
            caught = QLabel(f"<b>For you</b> — {names}" if self.for_reader else f"For: {names}")
            caught.setTextFormat(Qt.TextFormat.RichText)
            caught.setWordWrap(True)
            caught.setStyleSheet(
                tinted_style("tint.warning") if self.for_reader else muted_style(italic=True)
            )
            info.addWidget(caught)

        for widget in request_widgets(
            request.get("spec"), on_roll=self.rollRequested.emit, on_plain=self.rollPlain.emit
        ):
            info.addWidget(widget)

        layout.addLayout(info, stretch=1)

        if can_remove and self.seq is not None:
            remove = remove_button(
                "Remove this request from the history",
                lambda: self.removeRequested.emit(self.seq),
            )
            if buttons is not None:
                buttons.addWidget(remove, alignment=Qt.AlignmentFlag.AlignTop)
            else:
                layout.addWidget(remove, alignment=Qt.AlignmentFlag.AlignVCenter)


class SessionRollCard(HistoryCard):
    """One roll in the shared history: who rolled it, what it was, how it went.

    Deliberately not :class:`~mm_companion.ui.roller.history.RollCard`: that one is
    the local roller's own entry and can be thrown away, while this is a line in a
    log everyone shares. Its parameters can be saved for reuse (for a roll of one's
    own), and the GM — and only the GM — can strike it from everyone's log with the
    ``✕`` button (``can_remove``), and show one of their hidden rolls to the table
    with the **Show** button beside it.
    """

    #: This card's star was clicked — save these parameters as a quick roll, or, if
    #: they already are one, take them back out. The roller owns that decision (it
    #: owns the strip), so the card only reports the click and its parameters.
    saveToggled = Signal(dict)
    removeRequested = Signal(int)
    #: The GM asked to show this hidden roll to the table, by its ``seq``.
    revealRequested = Signal(int)

    #: A chain button on this card was pressed — roll the spec it carries. Only ever
    #: on one's own card, since a follow-up is read off local game data (see
    #: :func:`chain_widgets`).
    rollFollowUp = Signal(object)
    #: A chain button was right-clicked — the GM's "roll it as written".
    rollPlain = Signal(object)

    def __init__(
        self,
        roll: dict,
        *,
        own: bool = False,
        can_remove: bool = False,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(roll.get("seq"), parent)
        self.roll = dict(roll)

        die = int(roll.get("die", 0))
        degree = roll.get("degree")

        layout = QHBoxLayout(self)
        self.undo: QPushButton | None = None
        info = QVBoxLayout()
        tighten_card(layout, info)

        mark_natural(self, roll)
        self._buttons = heading_row(info, _rich(roll_heading(roll)))
        headline = _rich(roll_headline(roll))
        info.addWidget(headline)
        refresh_card_tooltip(self)

        # The chain — on every card, whoever rolled it. A save an attack forced is
        # made by the *other* side of the table, so the button has to be on the
        # reader's screen, not the roller's.
        for widget in chain_widgets(
            roll.get("spec"),
            die=die,
            degree=None if degree is None else int(degree),
            total=die + int(roll.get("bonus", 0)) - int(roll.get("penalty", 0)),
            on_follow_up=self.rollFollowUp.emit,
            own=own,
            on_plain=self.rollPlain.emit,
            added_success=_counts_twenty(roll),
        ):
            info.addWidget(widget)

        layout.addLayout(info, stretch=1)

        mark = own_attack_mark(roll.get("spec"), own=own)
        if mark is not None:
            self._add_button(mark)

        # Only for a roll of one's own: saving someone else's modifiers into your
        # quick rolls would be saving their character's numbers.
        self.star: QuickRollStar | None = None
        if own:
            self.star = QuickRollStar()
            self.star.clicked.connect(lambda: self.saveToggled.emit(roll_parameters(self.roll)))
            self._add_button(self.star)

        # GM only, and only for a session roll: a pre-hosting roll (negative seq) was
        # never in a log the table could be shown.
        self.reveal_button: QPushButton | None = None
        if can_remove and roll.get("hidden") and self.seq is not None and self.seq > 0:
            self.reveal_button = fit_button("Show")
            self.reveal_button.setToolTip("Show this hidden roll to the table")
            self.reveal_button.clicked.connect(lambda: self.revealRequested.emit(self.seq))
            self._add_button(self.reveal_button)

        if can_remove and self.seq is not None:
            # GM only — strikes the roll from the log (from every screen, in a session).
            self._add_button(
                remove_button(
                    "Remove this roll from the history",
                    lambda: self.removeRequested.emit(self.seq),
                )
            )

    def hover_text(self) -> str:
        """How the roll was made: the die (both of two, a reroll's lift), each part of
        the modifier, the total, and the DC (:func:`roll_breakdown`)."""
        return roll_breakdown(self.roll)

    def parameters(self) -> dict:
        """The quick-roll parameters this card would save."""
        return roll_parameters(self.roll)

    def set_undo(self, undo: tuple[str, Callable[[], None]] | None) -> None:
        """Show the ↶ that takes back what this roll applied — ``(tooltip, do it)`` —
        or, with ``None``, take it away."""
        if self.undo is not None:
            self._buttons.removeWidget(self.undo)
            discard_widget(self.undo)
            self.undo = None
        if undo is None:
            return
        self.undo = undo_button(*undo)
        # First, before the star and the GM's buttons.
        self._add_button(self.undo, 0)

    def _add_button(self, button: QWidget, index: int = -1) -> None:
        self._buttons.insertWidget(index, button, alignment=Qt.AlignmentFlag.AlignTop)

    def set_save_state(self, saved_keys: set, room: bool) -> None:
        """Light this card's star if its roll is among *saved_keys* (a no-op without one)."""
        if self.star is None:
            return
        key = quick_roll_key(self.parameters())
        self.star.set_state(key in saved_keys, room)


def table_key(group: str) -> str:
    """Which table card a group roll belongs to — the group id less any stage suffix.

    An action resolved in stages rolls each stage as its own group (an area's Dodge
    checks, then the saves behind them), named ``"<id>.1"``, ``"<id>.2"``. They are one
    table: the second stage fills in the rows the first one started.
    """
    head, dot, tail = group.rpartition(".")
    return head if dot and head and tail.isdigit() else group


def _table_cell(roll: dict, row: str) -> str:
    """One roll in a table row, as rich text: what it was, the total, and the DC."""
    label = str(roll.get("label", ""))
    if row and label.startswith(f"{row}: "):
        label = label[len(row) + 2 :]
    die = int(roll.get("die", 0))
    modifier = int(roll.get("bonus", 0)) - int(roll.get("penalty", 0))
    working = roll_working(
        die, modifier, routine=bool(roll.get("routine")), other_die=_other_die(roll)
    )
    text = f"{escape_rich_text(label)} <b>{working}</b>"
    dc = roll.get("dc")
    if dc is not None:
        text += f" vs {int(dc)}"
    degree = roll.get("degree")
    if degree is not None:
        degree = int(degree)
        mark = result_words(roll, degree)
        if abs(degree) > 1:
            mark += f" ({abs(degree)} degrees)"
        colour = theme.color("tint.better" if degree > 0 else "tint.worse")
        text += f" <span style='color:{colour}'>{mark}</span>"
    muted = theme.color("text.muted.rich")
    if roll.get("routine"):
        text += f" <span style='color:{muted}'>(routine)</span>"
    elif (natural := roll_natural(roll)) is not None:
        text += f" {natural_badge_html(natural)}"
    return text


def _provokes(roll: dict) -> bool:
    """Whether a roll carries a follow-up — which only its own card can offer.

    An impression run as "request only" is a group of one: its check, whose card is
    where every target finds the button to resist with. A table has no buttons, so a
    roll like that keeps its ordinary card.
    """
    spec = RollSpec.from_dict(roll.get("spec"))
    # An aimed attack's save is the GM's app's to resolve: its roll joins the attack's
    # table, where no button offers the save a second time.
    return spec is not None and spec.follow_up is not None and not aimed_attack(spec)


def _counts_twenty(roll: dict) -> bool:
    """Whether a 20 on *roll* may raise a save's DC: not a minion's (PDF p25), and not a
    lucky re-roll's lifted die or a routine 10 — the record's ``critical`` says which."""
    if int(roll.get("die", 0) or 0) != 20:
        return True
    return bool(roll.get("critical")) and not roll.get("minion")


def action_table_key(roll: dict) -> str:
    """The table a roll belongs to: its group's, or the action its spec names.

    A group's rolls are the server's (:func:`table_key`). A roll a *player* made for an
    action — their Dodge against an area, the impress check the GM asked them for, an
    area's attack — is an ordinary roll, but its spec carries the action's id and a
    title, and the action's groups are named after that same id. So it joins the table.
    """
    group = str(roll.get("group", "") or "")
    if group:
        return table_key(group)
    spec = RollSpec.from_dict(roll.get("spec"))
    if spec is not None and spec.action_id and spec.title:
        return spec.action_id
    return ""


def answer_context(roll: dict) -> AnswerContext:
    """Where a follow-up chip on *roll*'s card was pressed.

    Its source is whoever made the roll: the creature it was made as, an impress
    check's impresser (the GM's NPC's check is the GM seat's roll, naming its impresser
    in ``targets``), or else the seat.
    """
    provoking = RollSpec.from_dict(roll.get("spec"))
    seq = roll.get("seq")
    source = str(roll.get("player_name", ""))
    if provoking is not None:
        if provoking.actor:
            source = provoking.actor
        elif provoking.kind == KIND_IMPRESS and provoking.targets:
            source = provoking.targets[0]
    # A critical *hit*: an attack whose natural 20 counted. An opposed check's 20 (an
    # impression) and an area's Dodge are not attacks, so neither is one.
    critical = bool(
        provoking is not None
        and int(roll.get("die", 0) or 0) == 20
        and roll.get("critical")
        and not roll.get("minion")
        and not roll.get("routine")
        and not provoking.follow_up_always
        and not any(f.dc_from_total for f in provoking.follow_ups())
    )
    return AnswerContext(
        seq=seq if isinstance(seq, int) else None,
        source=source,
        provoking=provoking,
        critical=critical,
    )


def _row_name(roll: dict) -> str:
    """The creature a group roll concerns — the first name its spec targets, or none."""
    spec = RollSpec.from_dict(roll.get("spec"))
    return spec.targets[0] if spec is not None and spec.targets else ""


def team_call_of(roll: dict) -> RollSpec | None:
    """The team attack call *roll* is (a request record), or ``None``."""
    if roll.get("kind") != KIND_REQUEST:
        return None
    spec = RollSpec.from_dict(roll.get("spec"))
    return spec if is_team_call(spec) else None


#: The button a team attack's call to roll carries on every screen.
JOIN_CAPTION = "Join"


class GroupTableCard(HistoryCard):
    """Every roll of one group — an impression, an area — as **one** table.

    A group used to land as a card per creature, which buried the one thing the table
    wanted to read (who was caught, and what it did to them) under a dozen near-identical
    cards. Here each creature is a row — the name a line's spec names in its
    :attr:`~mm_companion.core.rules.RollSpec.targets` — and every roll that concerns it
    is a cell of that row, so an area's Dodge check and the save after it read side by
    side, with what the save did at the end. A roll naming nobody (an impression's own
    check) is a row of its own.

    A **team attack's call to roll** is a request record that starts a table of its own
    (:func:`team_call_of`): it is no row, but a line under the heading with a **Join**
    button, and each attack that joins is a row, its attacker's. When the GM resolves
    the call they strike the request, which takes the button away and leaves the rows.

    Rolls join it as they arrive, kept in ``seq`` order, which is what lets a second
    stage fill in rows the first one started. :attr:`seqs` is every roll it holds, so
    striking one by ``seq`` finds its table.
    """

    removeRequested = Signal(int)
    #: The GM asked to show a hidden roll of this table to the table, by its ``seq`` —
    #: once per hidden roll, since the server reveals them one at a time.
    revealRequested = Signal(int)
    #: This table's team attack call was joined — the call's spec.
    joinRequested = Signal(object)

    def __init__(
        self, key: str, *, can_remove: bool = False, parent: QWidget | None = None
    ) -> None:
        super().__init__(None, parent)
        self.key = key
        self.records: list[dict] = []
        #: Looks up a roll's ↶ by its ``seq`` — ``(tooltip, do it)`` or ``None``. The
        #: panel's, so a table redrawn after a replay finds the same buttons again.
        self.undo_lookup: Callable[[int], tuple[str, Callable[[], None]] | None] | None = None
        layout = QHBoxLayout(self)
        self._info = QVBoxLayout()
        tighten_card(layout, self._info)
        layout.addLayout(self._info, stretch=1)
        # The heading stays put across a redraw, so its buttons — Show and ✕, beside it
        # as on every other card — are built once.
        self._heading = _rich("")
        buttons = heading_row(self._info, self._heading)
        self._lines: list[QLabel] = []
        # A row with a ↶ is its label and the button, in a row widget of their own.
        self._rows: list[QWidget] = []
        #: The open team attack call's Join, while the table holds one.
        self.join_button: QPushButton | None = None
        self.reveal_button: QPushButton | None = None
        if can_remove:
            # GM only, as on a roll's card: shows every hidden roll the table holds.
            self.reveal_button = fit_button("Show")
            self.reveal_button.setToolTip("Show this table's hidden rolls to the table")
            self.reveal_button.clicked.connect(self._reveal_all)
            buttons.addWidget(self.reveal_button, alignment=Qt.AlignmentFlag.AlignTop)
            self.reveal_button.hide()
            buttons.addWidget(
                remove_button("Remove this whole table from the history", self._remove_all),
                alignment=Qt.AlignmentFlag.AlignTop,
            )

    @property
    def seqs(self) -> set[int]:
        return {r["seq"] for r in self.records if isinstance(r.get("seq"), int)}

    def add_record(self, roll: dict) -> None:
        """Take one more roll of the group (or a fresher copy of one), and redraw."""
        seq = roll.get("seq")
        if isinstance(seq, int):
            self.records = [r for r in self.records if r.get("seq") != seq]
        self.records.append(dict(roll))
        # In the order they were rolled. Off the air a window counts its own rolls
        # *down* from -1, so it is the magnitude that grows with time either way.
        self.records.sort(key=lambda r: abs(r["seq"]) if isinstance(r.get("seq"), int) else 0)
        seqs = self.seqs
        self.seq = min(seqs) if seqs else None
        self._redraw()

    def remove_seq(self, seq: int) -> bool:
        """Drop the roll *seq*; ``True`` when the table has nothing left in it."""
        self.records = [r for r in self.records if r.get("seq") != seq]
        self._redraw()
        return not self.records

    def _remove_all(self) -> None:
        for seq in sorted(self.seqs):
            self.removeRequested.emit(seq)

    def hidden_seqs(self) -> list[int]:
        """The session rolls in this table the table has not been shown, oldest first.

        A pre-hosting roll (negative ``seq``) was never in a log the table could be
        shown, exactly as on a roll's own card.
        """
        return [
            r["seq"]
            for r in self.records
            if r.get("hidden") and isinstance(r.get("seq"), int) and r["seq"] > 0
        ]

    def _reveal_all(self) -> None:
        for seq in self.hidden_seqs():
            self.revealRequested.emit(seq)

    def rows(self) -> list[tuple[str, list[dict]]]:
        """``(row name, its rolls)`` in the order the rows first appeared."""
        rows: list[tuple[str, list[dict]]] = []
        named: dict[str, list[dict]] = {}
        for roll in self.records:
            if team_call_of(roll) is not None:
                continue
            name = _row_name(roll)
            if not name:
                rows.append(("", [roll]))
            elif name in named:
                named[name].append(roll)
            else:
                named[name] = [roll]
                rows.append((name, named[name]))
        return rows

    def call(self) -> RollSpec | None:
        """The team attack call this table holds while it is open, or ``None``."""
        for roll in self.records:
            call = team_call_of(roll)
            if call is not None:
                return call
        return None

    def _add_call_line(self, call: RollSpec) -> None:
        """The call's line: what it is at, and the Join button."""
        row = QWidget()
        box = QHBoxLayout(row)
        box.setContentsMargins(0, 0, 0, 0)
        text = escape_rich_text(call.label)
        line = _rich(f"🤝 {text}: join, then roll an attack")
        line.setToolTip(call.hint)
        box.addWidget(line, stretch=1)
        self.join_button = fit_button(JOIN_CAPTION)
        self.join_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.join_button.setToolTip(call.hint)
        self.join_button.clicked.connect(lambda: self.joinRequested.emit(call))
        box.addWidget(self.join_button, alignment=Qt.AlignmentFlag.AlignVCenter)
        self._info.addWidget(row)
        self._rows.append(row)

    def title(self) -> str:
        for roll in self.records:
            spec = RollSpec.from_dict(roll.get("spec"))
            if spec is not None and spec.title:
                return spec.title
        return ""

    def _redraw(self) -> None:
        for widget in [*self._rows, *self._lines]:
            self._info.removeWidget(widget)
            discard_widget(widget)
        self._lines = []
        self._rows = []
        self.join_button = None
        if self.reveal_button is not None:
            self.reveal_button.setVisible(bool(self.hidden_seqs()))
        if not self.records:
            self._heading.setText("")
            return
        who = str(self.records[0].get("player_name", "")) or "Someone"
        heading = f"<b>{escape_rich_text(who)}</b>"
        if any(r.get("hidden") for r in self.records):
            heading = f"{HIDDEN_MARK} {heading}"
        title = self.title()
        if title:
            muted = theme.color("text.muted.rich")
            heading += f" <span style='color:{muted}'>— {escape_rich_text(title)}</span>"
        self._heading.setText(heading)
        call = self.call()
        if call is not None:
            self._add_call_line(call)
        for name, rolls in self.rows():
            cells = " · ".join(_table_cell(r, name) for r in rolls)
            text = f"<b>{escape_rich_text(name)}</b> {cells}" if name else cells
            last = rolls[-1]
            spec = RollSpec.from_dict(last.get("spec"))
            degree = last.get("degree")
            degree = None if degree is None else int(degree)
            outcome = resistance_outcome(spec, degree) if spec is not None else ""
            if outcome:
                outcome, warning = concise_outcome(outcome)
                tint = theme.color("tint.worse" if outcome_is_failure(degree) else "tint.warning")
                text += f" → <span style='color:{tint}'><b>{escape_rich_text(outcome)}</b></span>"
                if warning:
                    text += " ⚠"
            self._add_line(text, self._undo_of(rolls))
            self._lines[-1].setToolTip(f"<qt>{self._row_hover(name, rolls)}</qt>")
        refresh_card_tooltip(self)

    @staticmethod
    def _row_hover(name: str, rolls: list[dict]) -> str:
        """One row's rolls, every one broken down in the order they were made: the
        Dodge check and the save after it, each with its die, its parts and its DC."""
        parts = []
        if name:
            parts.append(f"<b>{escape_rich_text(name)}</b>")
        parts.append(BREAKDOWN_RULE.join(roll_breakdown(roll) for roll in rolls))
        spec = RollSpec.from_dict(rolls[-1].get("spec"))
        degree = rolls[-1].get("degree")
        degree = None if degree is None else int(degree)
        outcome = resistance_outcome(spec, degree) if spec is not None else ""
        if outcome:
            parts.append(f"→ <b>{escape_rich_text(outcome)}</b>")
        return "<br>".join(parts)

    def hover_text(self) -> str:
        """Every roll of the table, row by row (the hover a single row shows, for all)."""
        return BREAKDOWN_RULE.join(self._row_hover(name, rolls) for name, rolls in self.rows())

    def _undo_of(self, rolls: list[dict]) -> tuple[str, Callable[[], None]] | None:
        """The ↶ of the latest roll in a row that has one."""
        if self.undo_lookup is None:
            return None
        for roll in reversed(rolls):
            seq = roll.get("seq")
            undo = self.undo_lookup(seq) if isinstance(seq, int) else None
            if undo is not None:
                return undo
        return None

    def refresh(self) -> None:
        """Draw the table again — a ↶ came or went."""
        self._redraw()

    def _add_line(self, text: str, undo: tuple[str, Callable[[], None]] | None = None) -> None:
        line = _rich(text)
        self._lines.append(line)
        if undo is None:
            self._info.addWidget(line)
            return
        row = QWidget()
        box = QHBoxLayout(row)
        box.setContentsMargins(0, 0, 0, 0)
        box.addWidget(line, stretch=1)
        box.addWidget(undo_button(*undo), alignment=Qt.AlignmentFlag.AlignVCenter)
        self._info.addWidget(row)
        self._rows.append(row)

    def lines(self) -> list[str]:
        """The table's rows as plain text, heading first — what a test reads."""
        return [self._heading.text(), *(line.text() for line in self._lines)]


class ActionCard(HistoryCard):
    """A line in the **GM's** history that waits on them: an action to resolve.

    Never on the wire — it is the GM's own reminder, built by the controller that
    owns the action and shown only in the GM window's history, where the rolls it
    is about land too. Its one button reopens the action's window; once resolved
    it says so and the button goes.

    While it waits it is :attr:`pending`, and the panel **keeps** a pending card through
    a replay (a reconnect's ``Welcome``) and past :data:`MAX_CARDS`: it is the only way
    back to the action, and losing it would leave an attack nobody can resolve.
    """

    actionRequested = Signal(str)
    #: The action id — the card's second button (an aimed attack's Decline).
    secondRequested = Signal(str)
    settled = Signal()

    def __init__(
        self,
        action_id: str,
        text: str,
        button: str,
        parent: QWidget | None = None,
        *,
        second: str = "",
    ) -> None:
        super().__init__(None, parent)
        self.action_id = action_id
        layout = QHBoxLayout(self)
        info = QVBoxLayout()
        tighten_card(layout, info)
        self._text = _rich(text)
        self._info = info
        info.addWidget(self._text)
        self.button = QPushButton(button)
        self.button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.button.clicked.connect(lambda: self.actionRequested.emit(self.action_id))
        #: An optional second choice beside the first (Accept / Decline), or ``None``.
        self.second_button: QPushButton | None = None
        if second:
            buttons = QHBoxLayout()
            buttons.setContentsMargins(0, 0, 0, 0)
            buttons.addWidget(self.button)
            self.second_button = QPushButton(second)
            self.second_button.setCursor(Qt.CursorShape.PointingHandCursor)
            self.second_button.clicked.connect(lambda: self.secondRequested.emit(self.action_id))
            buttons.addWidget(self.second_button)
            info.addLayout(buttons)
        else:
            info.addWidget(self.button)
        self._status = QLabel()
        self._status.setWordWrap(True)
        self._status.setStyleSheet(muted_style(italic=True))
        info.addWidget(self._status)
        self._status.hide()
        layout.addLayout(info, stretch=1)
        self.pending = True

    def text(self) -> str:
        return self._text.text()

    def add_controls(self, controls: QWidget) -> None:
        """Put inline setup above this action's history button."""
        self._info.insertWidget(1, controls)

    def set_text(self, text: str) -> None:
        self._text.setText(text)

    def set_status(self, text: str, *, button: str = "") -> None:
        """Say where the action stands while it still waits — who is still to roll.

        *button* renames the button to what it does now ("Open" once it is rolling).
        """
        if button:
            self.button.setText(button)
        self._status.setText(text)
        self._status.setVisible(bool(text))

    def status(self) -> str:
        return self._status.text()

    def set_done(self, text: str) -> None:
        """The action is settled: say how, and take the button away."""
        self.pending = False
        self.settled.emit()
        self.button.hide()
        if self.second_button is not None:
            self.second_button.hide()
        self._status.setText(text)
        self._status.show()


class RollHistoryPanel(QWidget):
    """The shared roll log, newest first, fed by a :class:`SessionBridge`."""

    waitingChanged = Signal(int)
    #: A card's star — the roll's parameters, for the roller to save or unsave.
    saveToggled = Signal(dict)
    #: A roll the GM struck with no live session to remove it from — so an owner
    #: (the GM window) can drop it from a persisted, off-air session too.
    rollRemovedLocally = Signal(int)
    #: A hidden roll the GM showed with no live session to show it to — so the GM
    #: window can mark it visible in the persisted, off-air session.
    rollRevealedLocally = Signal(int)

    #: A card's follow-up button was pressed — roll this spec (see :func:`chain_widgets`).
    rollFollowUp = Signal(object)
    #: The same press with where it was made — ``(spec, AnswerContext)``. What the GM's
    #: window answers, since whom it rolls for depends on the card.
    rollAnswer = Signal(object, object)
    #: A card's roll button was right-clicked: roll the spec as written.
    rollPlain = Signal(object)
    #: A team attack's call to roll was joined here — the call's spec. The roller that
    #: owns this history arms its next attack for it.
    teamJoinRequested = Signal(object)

    def __init__(self, parent: QWidget | None = None, *, gm: bool = False) -> None:
        super().__init__(parent)
        self._bridge: SessionBridge | None = None
        self._own_id = ""
        # What the roller's quick-roll strip currently holds, so every card's star —
        # the ones on screen and the ones still to be built — shows the same thing.
        # Pushed in by whoever owns both this panel and the roller; see
        # :meth:`set_quick_roll_state`.
        self._saved_keys: set = set()
        self._quick_room = True
        # The GM's panel gets a per-roll ✕ to strike a roll from everyone's log.
        self._gm = gm
        # Newest first, so the seq of the card at the top is the newest seen. Kept
        # to drop a roll that arrives twice — a fresh history replacing an
        # existing one overlaps with what was already appended.
        self._seen: set[int] = set()
        # When paired with a dice roller (see :meth:`set_defer_own`), one's own
        # roll is held here until the die finishes tumbling, so the card lands as
        # the die settles rather than the instant the server resolves it.
        self._defer_own = False
        # ...but only while that roller actually has a die in the air
        # (see :meth:`set_awaiting_own`). The two are different questions — "is
        # there a roller to wait for" and "is it waiting right now" — and holding a
        # roll when the answer to the second is no is how one's own rolls used to
        # vanish for good.
        self._awaiting_own = False
        self._held: dict[int, dict] = {}
        # The ↶ each roll that applied conditions by itself shows, by seq — kept here
        # rather than on the card, so a card rebuilt by a replay gets it back.
        self._undo: dict[int, tuple[str, Callable[[], None]]] = {}
        # True while a whole log is being laid in (a join, a reconnect, the GM's log
        # off disk): none of that is news, so none of it pops up as a notification.
        self._replaying = False

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)

        self._container = QWidget()
        self._layout = QVBoxLayout(self._container)
        self._layout.addStretch()

        # The empty state belongs *inside* the list, not above it. Above it, this
        # word-wrapped line added its two rows to the panel's height — and since the
        # Dice block's minimum is its size hint (``BlockFrame.minimumSizeHint``, with
        # no ``max_height`` to cap ``dice`` against), the block grew by exactly that
        # much the moment a session attached, which is when this label shows. On a
        # scaled display that was the difference between the pinned strip fitting the
        # screen and not. Inside the container it occupies room the history already
        # has, so the private and the shared history are the same height and joining
        # a table costs nothing.
        #
        # It goes in at the top and sinks as cards are inserted above it, which is
        # invisible — it is only ever shown when there are no cards at all. What it
        # is *not* invisible to is :meth:`_trim`, which counts cards for that reason.
        self._empty = QLabel(EMPTY_TEXT)
        self._empty.setWordWrap(True)
        self._empty.setEnabled(False)
        self._layout.insertWidget(0, self._empty)

        self._scroll = QScrollArea()
        self._scroll.setWidgetResizable(True)
        self._scroll.setWidget(self._container)
        size_history_scroll(self._scroll)
        layout.addWidget(self._scroll)

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt override
        """Two cards' worth, however long the log is — see :func:`size_history_scroll`."""
        return HISTORY_SIZE_HINT

    # -- the quick-roll strip's state --------------------------------------

    def set_quick_roll_state(self, saved_keys: set, room: bool) -> None:
        """Tell every card what the quick-roll strip holds, so its star can show it.

        *saved_keys* are :func:`quick_roll_key` tuples and *room* is whether another
        quick roll would fit. Remembered as well as applied, since a card built after
        this call has to start out in the same state (see :meth:`_insert`).
        """
        self._saved_keys = set(saved_keys)
        self._quick_room = bool(room)
        for card in self.cards():
            card.set_save_state(self._saved_keys, self._quick_room)

    # -- the feed ----------------------------------------------------------

    def set_defer_own(self, defer: bool) -> None:
        """Hold one's own roll until :meth:`release_roll`, matching a die's tumble.

        Set on a panel paired with a :class:`~mm_companion.ui.dice_roller.DiceRollerPanel`,
        whose ``sessionRollRevealed`` drives :meth:`release_roll`. Other players'
        rolls — which have no local animation to wait for — still land at once.

        This says only that there *is* a roller to wait for.
        :meth:`set_awaiting_own` says whether it is waiting, and both have to be
        true before anything is held.
        """
        self._defer_own = defer

    def set_awaiting_own(self, awaiting: bool) -> None:
        """Whether the paired roller has a roll of ours in flight right now.

        Driven by that panel's ``awaitingOwnRoll``. Turning it **off** flushes
        whatever is still held, and that is the point of the method rather than a
        tidy-up: a held roll is only ever shown again by :meth:`release_roll`, so an
        own roll that reaches :meth:`add_roll` outside a tumble had nothing to
        release it and stayed invisible for the rest of the session — to its own
        roller alone, while every other seat saw it. Two ways that happened, and
        both are ordinary play:

        * a **reconnect** re-sends the whole log (``Welcome`` → ``historyReplaced``
          → :meth:`set_rolls`), so every one of that player's own rolls was deferred
          again at once and their history lost all of them;
        * a roll the roller **gave up on** after ``SESSION_ROLL_TIMEOUT_MS``, whose
          record then arrived a moment later on this panel's own feed.
        """
        awaiting = bool(awaiting)
        if awaiting == self._awaiting_own:
            return
        self._awaiting_own = awaiting
        if not awaiting:
            self.release_held()

    def release_held(self) -> None:
        """Show every roll still being held, oldest first.

        In ``seq`` order rather than arrival order: the log reads newest-first and
        the cards are inserted at the top, so flushing them out of a dict's
        insertion order would put them on screen backwards.
        """
        held, self._held = self._held, {}
        for seq in sorted(held):
            self._insert(held[seq])

    def attach(self, bridge: SessionBridge | None) -> None:
        """Follow *bridge*'s rolls, starting from the history it already has.

        Safe to call repeatedly with the same bridge — attaching detaches first,
        so a window re-syncing on show never ends up double-connected and
        rendering every roll twice.
        """
        self.detach()
        if bridge is None:
            return
        self._bridge = bridge
        self._own_id = bridge.own_player_id()
        bridge.rollAdded.connect(self.add_roll)
        bridge.rollRemoved.connect(self.remove_roll)
        bridge.rollRevealed.connect(self.reveal_roll)
        bridge.historyReplaced.connect(self.set_rolls)
        self.set_rolls(bridge.history())

    def detach(self) -> None:
        """Stop following the session; the cards on screen stay as they are."""
        bridge, self._bridge = self._bridge, None
        if bridge is None:
            return
        pairs = (
            (bridge.rollAdded, self.add_roll),
            (bridge.rollRemoved, self.remove_roll),
            (bridge.rollRevealed, self.reveal_roll),
            (bridge.historyReplaced, self.set_rolls),
        )
        for signal, slot in pairs:
            try:
                signal.disconnect(slot)
            except (RuntimeError, TypeError):
                pass

    # -- rendering ---------------------------------------------------------

    def set_rolls(self, rolls: object) -> None:
        """Replace everything on screen with *rolls* (oldest first, as stored).

        A replay, not a feed: this is what a reconnect's fresh ``Welcome`` lands
        on. Which seat is ours is re-read from the bridge first, because
        :meth:`attach` runs once per join and a redial that failed to reclaim the
        old slot comes back under a new ``player_id`` — after which every one of
        our own rolls would be drawn as somebody else's.
        """
        if self._bridge is not None:
            self._own_id = self._bridge.own_player_id()
        self.clear()
        if isinstance(rolls, list):
            self._replaying = True
            try:
                for roll in rolls[-MAX_CARDS:]:
                    self.add_roll(roll)
            finally:
                self._replaying = False
        # What clear() kept back — an action still waiting on the GM — goes back on top,
        # where it was before the replay buried it under the log.
        for card in reversed(self._waiting()):
            self._layout.removeWidget(card)
            self._layout.insertWidget(0, card)

    def add_roll(self, roll: object) -> None:
        """Put one entry at the top of the list.

        One's own roll is held (not shown) while a paired roller has a die in the
        air, so it can release it as the die settles — see :meth:`set_defer_own`,
        :meth:`set_awaiting_own` and :meth:`release_roll`. Outside that window
        nothing is held at all, because nothing would ever let it go again.
        A note or a request of one's own is *not* held either: deferral waits on a
        die animation, and neither has one to wait for, so holding either would
        hold it forever. Hence the test is "is this a die roll", not "is this not
        a note".
        """
        if not isinstance(roll, dict):
            return
        seq = roll.get("seq")
        if isinstance(seq, int) and seq in self._seen:
            return
        if (
            self._defer_own
            and self._awaiting_own
            and roll.get("kind", KIND_ROLL) == KIND_ROLL
            and self._is_own(roll)
        ):
            if isinstance(seq, int):
                self._held[seq] = roll
            return
        self._insert(roll)

    def release_roll(self, roll: object) -> None:
        """Show a previously-deferred own roll now that its die has settled."""
        if not isinstance(roll, dict):
            return
        seq = roll.get("seq")
        if isinstance(seq, int):
            self._held.pop(seq, None)
        self._insert(roll)

    def _own_names(self) -> frozenset[str]:
        """The names this seat goes by on the scene — what a request's targets name."""
        if self._bridge is None or not self._own_id:
            return frozenset()
        return frozenset(
            str(entry.get("name", ""))
            for entry in self._bridge.scene()
            if entry.get("player_id") == self._own_id and entry.get("name")
        )

    def _is_own(self, roll: dict) -> bool:
        return bool(self._own_id) and str(roll.get("player_id", "")) == self._own_id

    def _insert(self, roll: dict) -> None:
        """Build and place a card for *roll*, deduplicating by ``seq``."""
        seq = roll.get("seq")
        if isinstance(seq, int):
            if seq in self._seen:
                return
            self._seen.add(seq)

        key = action_table_key(roll) if roll.get("kind", KIND_ROLL) == KIND_ROLL else ""
        call = team_call_of(roll)
        if call is not None:
            # A team attack's call opens the table its entries fill.
            key = call.action_id
        if key and (call is not None or not _provokes(roll)):
            self._add_to_table(roll, key)
            return

        card: HistoryCard
        if roll.get("kind") in (KIND_NOTE, KIND_MOD):
            # A mod's line is drawn as a note, and that is the point rather than a
            # shortcut. The two ends of a table can load different mods, so this
            # card has to read sensibly for a mod this app has never heard of —
            # and a plain sentence attributed to the seat that sent it is exactly
            # what a note already is. A mod that *is* installed can dress its own
            # line up later; nothing here has to know which.
            card = NoteCard(roll, can_remove=self._gm)
            card.removeRequested.connect(self._request_remove)
        elif roll.get("kind") == KIND_REQUEST:
            card = RequestCard(roll, can_remove=self._gm, own_names=self._own_names())
            card.removeRequested.connect(self._request_remove)
            # The same signal the follow-up chip travels on, and for the same
            # reason: both are "roll this on your own sheet", and the roller
            # already answers it (localizer and all).
            card.rollRequested.connect(self.rollFollowUp)
            card.rollRequested.connect(
                lambda spec, c=card: self.rollAnswer.emit(spec, AnswerContext(seq=c.seq))
            )
            card.rollPlain.connect(self.rollPlain)
        else:
            card = self._roll_card(roll)
        stamp_card(card, entry_time(roll), self._newest_time())
        # Newest on top: insert above every existing card (the stretch is last).
        self._layout.insertWidget(0, card)
        self._trim()
        self._empty.setVisible(False)
        if not self._replaying:
            announce_entry(roll, self)

    def _add_to_table(self, roll: dict, key: str) -> None:
        """Put a group's roll in its table card — a new one for the group's first roll.

        Only the first roll of a table is announced: the rest are the same news, a row
        at a time.
        """
        table = next(
            (c for c in self.cards() if isinstance(c, GroupTableCard) and c.key == key), None
        )
        when = entry_time(roll)
        if table is not None:
            table.add_record(roll)
            if when is not None and (table.when is None or when > table.when):
                table.when = when
            return
        table = GroupTableCard(key, can_remove=self._gm)
        table.undo_lookup = self._undo.get
        table.removeRequested.connect(self._request_remove)
        table.revealRequested.connect(self._request_reveal)
        table.joinRequested.connect(self.teamJoinRequested)
        table.add_record(roll)
        stamp_card(table, when, self._newest_time())
        self._layout.insertWidget(0, table)
        self._trim()
        self._empty.setVisible(False)
        if not self._replaying:
            announce_entry(roll, self)

    def add_card(self, card: HistoryCard) -> None:
        """Put a card the owner built at the top — a GM's :class:`ActionCard`.

        Not a record: nothing is added to the log and nothing of it is saved. A replay
        keeps it rather than bringing it back (:meth:`clear`), for as long as it waits.
        """
        self._layout.insertWidget(0, card)
        self._trim()
        self._empty.setVisible(False)

        if isinstance(card, ActionCard):
            card.settled.connect(self._report_waiting)
            self._report_waiting()

    def _report_waiting(self):
        self.waitingChanged.emit(len(self._waiting()))

    def jump_to_oldest(self):
        waiting = self._waiting()
        if waiting:
            button = waiting[-1].button
            button.setFocus(Qt.FocusReason.ShortcutFocusReason)
            self._scroll.ensureWidgetVisible(button)

    def _roll_card(self, roll: dict) -> SessionRollCard:
        card = SessionRollCard(roll, own=self._is_own(roll), can_remove=self._gm)
        card.set_save_state(self._saved_keys, self._quick_room)
        card.saveToggled.connect(self.saveToggled)
        card.removeRequested.connect(self._request_remove)
        card.revealRequested.connect(self._request_reveal)
        card.rollFollowUp.connect(self.rollFollowUp)
        card.rollFollowUp.connect(
            lambda spec, c=card: self.rollAnswer.emit(spec, answer_context(c.roll))
        )
        card.rollPlain.connect(self.rollPlain)
        if card.seq is not None and card.seq in self._undo:
            card.set_undo(self._undo[card.seq])
        return card

    def set_undo(self, seq: int, tooltip: str, on_undo: Callable[[], None] | None) -> None:
        """Give the roll *seq* a ↶ that calls *on_undo*; ``None`` takes it away."""
        if on_undo is None:
            self._undo.pop(seq, None)
        else:
            self._undo[seq] = (tooltip, on_undo)
        for card in self.cards():
            if isinstance(card, SessionRollCard) and card.seq == seq:
                card.set_undo(self._undo.get(seq))
            elif isinstance(card, GroupTableCard) and seq in card.seqs:
                card.refresh()

    def undo_for(self, seq: int) -> tuple[str, Callable[[], None]] | None:
        """The ↶ the roll *seq* carries, if any."""
        return self._undo.get(seq)

    def _request_reveal(self, seq: int) -> None:
        """A hidden roll's Show was clicked — show it to the table (GM action).

        The mirror of :meth:`_request_remove`: in a session the server flips it and
        echoes :attr:`~SessionBridge.rollRevealed` to every screen, this one
        included. Off the air the card is redrawn here and
        :attr:`rollRevealedLocally` lets the owner persist it.
        """
        if self._bridge is not None and self._bridge.in_session:
            # In a session only the server's answer redraws the card: a request that
            # failed to send must not show the GM a roll the table never saw.
            self._bridge.reveal_roll(seq)
            return
        for card in self.cards():
            if isinstance(card, GroupTableCard) and seq in card.seqs:
                record = next(r for r in card.records if r.get("seq") == seq)
                card.add_record({**record, "hidden": False})
                self.rollRevealedLocally.emit(seq)
                return
            if isinstance(card, SessionRollCard) and card.seq == seq:
                self.reveal_roll({**card.roll, "hidden": False})
                self.rollRevealedLocally.emit(seq)
                return

    def reveal_roll(self, roll: object) -> None:
        """A hidden roll has been shown: redraw its card in place, or add it.

        The GM's screen already has the card, marked hidden, and swaps it for a
        visible one where it stands. A player's screen has never seen the roll, so
        it simply arrives — at the top, since that is when the table learned of it.
        """
        if not isinstance(roll, dict):
            return
        seq = roll.get("seq")
        table = next(
            (c for c in self.cards() if isinstance(c, GroupTableCard) and seq in c.seqs), None
        )
        if table is not None:
            table.add_record(roll)
            return
        old = next((c for c in self.cards() if seq is not None and c.seq == seq), None)
        if old is None:
            self.add_roll(roll)
            return
        index = self._layout.indexOf(old)
        self._layout.removeWidget(old)
        discard_widget(old)
        self._layout.insertWidget(index, self._roll_card(roll))

    def _request_remove(self, seq: int) -> None:
        """A ✕ was clicked — drop the roll (GM action).

        In a live session the server removes it and echoes :attr:`rollRemoved` back,
        which drives :meth:`remove_roll` so every screen (this one included) drops it
        together. With no live session — a roll made before hosting, or a resumed
        session shown off the air — there is nothing to broadcast to, so the card is
        dropped here and :attr:`rollRemovedLocally` lets an owner persist that.
        """
        if self._bridge is not None and self._bridge.remove_roll(seq):
            return
        self.remove_roll(seq)
        self.rollRemovedLocally.emit(seq)

    def remove_roll(self, seq: int) -> None:
        """Drop the card for *seq* (from a ``rollRemoved`` broadcast); no-op if absent.

        A roll in a table takes only its cell with it; the table goes once it is empty.
        """
        for card in self.cards():
            if isinstance(card, GroupTableCard) and seq in card.seqs:
                if card.remove_seq(seq):
                    self._layout.removeWidget(card)
                    discard_widget(card)
                break
            if card.seq == seq:
                self._layout.removeWidget(card)
                discard_widget(card)
                break
        self._seen.discard(seq)
        if not self.cards():
            self._empty.setVisible(True)

    def clear(self) -> None:
        """Drop every card — except an :class:`ActionCard` still waiting on the GM.

        That one is no record, so nothing would bring it back, and it is the only way
        to the action it stands for.
        """
        waiting = self._waiting()
        for card in self.cards():
            if card in waiting:
                continue
            self._layout.removeWidget(card)
            discard_widget(card)
        self._seen.clear()
        self._held.clear()
        self._empty.setVisible(not waiting)

    def _newest_time(self) -> datetime | None:
        """When the newest stamped entry on screen was made — what a new card's pause
        is measured from."""
        return next((t for t in map(latest_time, self.cards()) if t is not None), None)

    def _waiting(self) -> list[HistoryCard]:
        """The action cards on screen still waiting on the GM, newest first."""
        return [c for c in self.cards() if isinstance(c, ActionCard) and c.pending]

    def cards(self) -> list[HistoryCard]:
        """The cards on screen, newest first — rolls and notes alike.

        Read off the layout rather than ``findChildren``, which answers in
        construction order — the opposite end of the list from where a new card
        goes.
        """
        found = []
        for index in range(self._layout.count()):
            item = self._layout.itemAt(index)
            widget = item.widget() if item is not None else None
            if isinstance(widget, HistoryCard):
                found.append(widget)
        return found

    def _trim(self) -> None:
        """Drop the oldest cards once the list is longer than :data:`MAX_CARDS`.

        Counted in *cards* rather than layout items, because the layout also holds
        the empty-state label and the trailing stretch — and the label sinks to the
        bottom of the stack as cards are inserted above it, which is exactly where a
        positional "the oldest one is second from the end" rule would have found it.
        """
        # A waiting action card is never the one to go — see ActionCard.
        cards = [c for c in self.cards() if not (isinstance(c, ActionCard) and c.pending)]
        for card in cards[MAX_CARDS:]:
            self._layout.removeWidget(card)
            discard_widget(card)


def escape_rich_text(text: str) -> str:
    """Escape a player-supplied string for a rich-text label.

    Display names and roll labels come off the wire, and these labels render
    HTML — an unescaped ``<`` would let a peer restyle someone else's history.
    Public because the private history's cards (:mod:`mm_companion.ui.dice_roller`)
    render the same strings and must escape them the same way.
    """
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
