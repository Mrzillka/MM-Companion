"""A card's dice footer: one line per roll, and the line *is* the roll button."""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping, Sequence
from typing import TYPE_CHECKING

from PySide6.QtCore import QEvent, QPoint, Qt, Signal
from PySide6.QtGui import QEnterEvent, QMouseEvent
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMenu,
    QVBoxLayout,
    QWidget,
)

from mm_companion.core.rules import KIND_AREA, PinRef, RollSpec, TemporaryMark, targetable_attack
from mm_companion.ui import theme
from mm_companion.ui.attack_targets import add_target_actions, targets_for
from mm_companion.ui.cards.card import card_ancestors_of, hand_back_highlight
from mm_companion.ui.control_icons import control_icon
from mm_companion.ui.stat_mark import StatMark
from mm_companion.ui.widgets import tinted_style

if TYPE_CHECKING:
    from mm_companion.ui.sections.stat_table import PinMenuState


def split_roll_label(spec: RollSpec) -> tuple[str, str]:
    """A roll line as ``(the number, the words)`` — ``("+10", "vs. Defense")``.

    The number is what a player reads off a card mid-fight, so the simple sheet prints
    it large; the words say what it is against and are small print. A save the target
    makes reads as its DC (``"DC 16"``, ``"Toughness"``); an attack as its signed bonus.
    The words are the spec's own label with that number taken out, so nothing the rules
    layer wrote is lost — the label already says "10 vs. Defense (area; Dodge for half)".
    """
    label = spec.label
    if spec.kind == KIND_AREA:
        # Not a roll at all, so no number to print large: the word is the handle.
        head, _sep, rest = label.partition(": ")
        return head, rest
    if spec.dc is not None and (spec.rolled_by_target or not spec.modifier):
        pattern = rf"\s*(vs\.?)?\s*(DC\s*)?{spec.dc}\b"
        words = re.sub(pattern, "", label, count=1)
        return f"DC {spec.dc}", re.sub(r"\s+", " ", words).strip(" :")
    number = f"{spec.modifier:+d}"
    sign = "-" if spec.modifier < 0 else r"\+?"
    words = re.sub(rf"(?<![\w+-]){sign}{abs(spec.modifier)}\b\s*", "", label, count=1)
    return number, re.sub(r"\s+", " ", words).strip(" :")


class RollLine(QFrame):
    """One line of a card's dice footer — the whole line is the roll button.

    The ``🎲`` used to be a real :class:`QPushButton`, and that was doing one job
    beyond looking like a die: a button consumes its own press, so the click never
    reached :meth:`~mm_companion.ui.cards.card.DraggableCard.mousePressEvent` and
    rolling a power could not be mistaken for switching it on. Widening the target to
    the whole line means this frame has to take that job over — hence the explicit
    ``accept()`` below, and why the line cannot simply be a :class:`QLabel`, which
    would let the press through and toggle the card underneath.

    A line the *target* rolls is inert: no border, no hover, no cursor, and its press
    is deliberately left to bubble, so the card under it keeps working as the power's
    on/off switch. The wielder never makes their own target's save; that roll reaches
    the person who does as the follow-up chip on the attack's history card.
    """

    clicked = Signal()

    def __init__(self, rollable: bool, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("rollLine")
        self._rollable = rollable
        self._hovered = False
        self._press: QPoint | None = None
        if rollable:
            self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
            self.setCursor(Qt.CursorShape.PointingHandCursor)
        self._restyle()

    def is_rollable(self) -> bool:
        return self._rollable

    def _restyle(self) -> None:
        """Dress the line from its own object name — never a bare selector.

        The same scoping rule (and the same reason) as
        :meth:`~mm_companion.ui.cards.card.DraggableCard._restyle`: an unscoped border
        here would be inherited by the line's own label, and by every other frame in
        the card.
        """
        if not self._rollable:
            self.setStyleSheet(f"#{self.objectName()} {{ border: none; }}")
            return
        width = int(theme.metric("border.width"))
        # At rest, a washed-out version of the same hue the line's text already
        # carries: enough to read as a target without competing with the card's own
        # edge, and unmistakably the *dice* affordance rather than the switch.
        border = theme.color("accent.dice") if self._hovered else theme.wash("accent.dice", 0.45)
        rules = [
            f"border: {width}px solid {border};",
            f"border-radius: {int(theme.metric('radius.chip'))}px;",
        ]
        if self._hovered:
            rules.append(f"background: {theme.wash('accent.dice', 0.10)};")
        self.setStyleSheet(
            f"#{self.objectName()} {{ {' '.join(rules)} }}"
            f"#{self.objectName()}:focus {{ border-color: {theme.color('focus.ring')}; }}"
        )

    def keyPressEvent(self, event) -> None:  # noqa: N802
        if self._rollable and event.key() in (
            Qt.Key.Key_Return,
            Qt.Key.Key_Enter,
            Qt.Key.Key_Space,
        ):
            if not event.isAutoRepeat():
                self.clicked.emit()
            return
        super().keyPressEvent(event)

    def _set_hovered(self, hovered: bool) -> None:
        hovered = hovered and self._rollable
        if hovered != self._hovered:
            self._hovered = hovered
            self._restyle()

    def enterEvent(self, event: QEnterEvent) -> None:
        """Light this line, and stand the enclosing card down.

        Otherwise the card stays lit as the power's on/off switch while the pointer
        is over a line that does something else entirely — the same one-thing-lit
        rule :meth:`~mm_companion.ui.cards.card.DraggableCard.enterEvent` keeps
        between nested cards.
        """
        super().enterEvent(event)
        self._set_hovered(True)
        if not self._rollable:
            return
        for card in card_ancestors_of(self):
            card.set_hovered(False)

    def leaveEvent(self, event: QEvent) -> None:
        """Unlight, handing the highlight back to a clickable card still under the pointer."""
        super().leaveEvent(event)
        self._set_hovered(False)
        if not self._rollable:
            return
        hand_back_highlight(self)

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if not self._rollable or event.button() != Qt.MouseButton.LeftButton:
            event.ignore()  # let the enclosing card switch the power instead
            return
        self._press = event.position().toPoint()
        event.accept()

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        press, self._press = self._press, None
        if press is None or event.button() != Qt.MouseButton.LeftButton:
            event.ignore()
            return
        event.accept()
        released = event.position().toPoint()
        if (released - press).manhattanLength() >= QApplication.startDragDistance():
            return
        if self.rect().contains(released):
            self.clicked.emit()


class RollsFooter(QWidget):
    """The card's dice footer, one line per roll.

    Built from a list of :class:`~mm_companion.core.rules.RollSpec` — whatever the
    rules layer says this card's subject rolls — so a power card and an equipment
    card get the same footer from the same specs.

    A line the *wielder* rolls is a click target end to end: a bordered strip that
    lights on hover, so what can be rolled is obvious without hunting for a small
    glyph. A resistance line is not, because the wielder never makes their own
    target's save. That roll reaches the person who does make it as the follow-up
    chip on the attack's history card. The line still reads (it is what the power
    does), indented to keep the column of text straight.

    *pin_ref* is how a line offers "Pin to GM card": it maps a line's index to the
    :class:`~mm_companion.core.rules.PinRef` naming that roll. A footer built without
    one — or on a sheet with no card behind it (:attr:`PinMenuState.enabled`) — has no
    context menu.

    The **area line** (:data:`~mm_companion.core.rules.KIND_AREA`) is drawn like a roll
    but is not one: clicking it raises :attr:`areaRequested` with the build's id, never
    :attr:`rollRequested`, so nothing that throws dice is ever handed it.

    *marks* are the wielder's :func:`~mm_companion.core.rules.temporary_marks`: a line
    whose spec folds one of them in (:attr:`~mm_companion.core.rules.RollSpec.marks` —
    an attack check under a Defensive Attack) wears that stat's dot after its text.
    """

    rollRequested = Signal(object)  # RollSpec
    #: ``(RollSpec, SceneTarget)``, one tuple — an attack line's right-click picked a
    #: target. One payload, as the block bus carries one.
    targetRequested = Signal(object)
    areaRequested = Signal(str)  # the build's id
    pinRequested = Signal(object)  # PinRef
    unpinRequested = Signal(object)  # PinRef

    def __init__(
        self,
        specs: Sequence[RollSpec],
        parent: QWidget | None = None,
        *,
        pins: PinMenuState | None = None,
        pin_ref: Callable[[int], PinRef] | None = None,
        simple: bool = False,
        marks: Mapping[str, TemporaryMark] | None = None,
    ) -> None:
        super().__init__(parent)
        # Section registration imports the shared card package.
        from mm_companion.ui.sections.stat_table import PinMenuState

        self._pins = pins or PinMenuState()
        self._pin_ref = pin_ref
        self._simple = simple
        self._marks = dict(marks or {})
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        # Enough of a gap that two neighbouring lines' borders read as two targets
        # rather than one box with a rule through it.
        layout.setSpacing(int(theme.metric("space.xs")))
        if simple:
            # The simple sheet's chips sit side by side and wrap, attack beside the
            # save it forces, the way a stat block prints them on one line.
            from mm_companion.ui.flow_layout import FlowContainer, FlowLayout

            host = FlowContainer()
            flow = FlowLayout(host, spacing=int(theme.metric("space.sm")))
            flow.setContentsMargins(0, 0, 0, 0)
            layout.addWidget(host)
            for index, spec in enumerate(specs):
                flow.addWidget(self._roll_line(spec, index))
            return
        for index, spec in enumerate(specs):
            layout.addWidget(self._roll_line(spec, index))

    def _roll_line(self, spec: RollSpec, index: int) -> QWidget:
        """One footer line: its ``🎲``, if the wielder rolls it, then its text.

        *index* is carried only so the line can be pinned to a GM card — a
        :class:`~mm_companion.core.rules.pins.PinRef` names a roll by which entry of
        the card's roll list it is. The **resistance** line is pinnable too, even
        though the wielder never rolls it: "what save does this force" is the number
        a GM most wants on a mook's card.
        """
        rollable = not spec.rolled_by_target
        row = RollLine(rollable)
        # The area line opens a window rather than naming a roll, so there is nothing
        # for a GM card to pin.
        # A right click: aim an attack at someone on the Scene, and/or pin the line to
        # a GM card. The left click stays the plain roll it always was.
        aimable = rollable and targetable_attack(spec)
        if aimable or (self._pin_ref is not None and spec.kind != KIND_AREA):
            row.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
            row.customContextMenuRequested.connect(
                lambda pos, r=row, i=index, s=spec: self._show_menu(r, pos, i, s)
            )
        line = QHBoxLayout(row)
        pad = int(theme.metric("space.xs"))
        line.setContentsMargins(pad, pad, pad, pad)
        line.setSpacing(int(theme.metric("space.sm")))
        glyph_width = int(theme.metric("column.roll-button"))

        if rollable:
            row.setAccessibleName(f"Roll {spec.label}")
            row.setToolTip(spec.hint or f"Roll {spec.label}")
            if spec.kind == KIND_AREA:
                row.clicked.connect(lambda s=spec: self.areaRequested.emit(s.trait_key))
            else:
                row.clicked.connect(lambda s=spec: self.rollRequested.emit(s))
            glyph = QLabel()
            glyph.setObjectName("rollGlyph")
            edge = glyph.fontMetrics().height()
            glyph.setPixmap(control_icon(glyph, "roll").pixmap(edge, edge))
            glyph.setFixedWidth(glyph_width)
            glyph.setAlignment(Qt.AlignmentFlag.AlignCenter)
            line.addWidget(glyph)
        else:
            # No die, but the same indent, so the lines read as one column.
            line.addSpacing(glyph_width)

        if self._simple:
            self._simple_text(line, spec)
            self._add_mark(line, spec)
            return row

        label = QLabel(spec.label)
        label.setWordWrap(True)
        label.setToolTip(spec.hint)
        label.setStyleSheet(tinted_style("accent.dice", bold=False))  # calm blue for dice info
        line.addWidget(label, stretch=1)
        self._add_mark(line, spec)
        return row

    def _add_mark(self, line: QHBoxLayout, spec: RollSpec) -> None:
        """The dot of the first temporary mark this line's number folds in, if any.

        Only on a line that has one: a footer is rebuilt whenever a condition moves,
        so there is no row to hold steady for a dot that may come later.
        """
        mark = next((self._marks[k] for k in spec.marks if k in self._marks), None)
        if mark is None:
            return
        dot = StatMark()
        line.addWidget(dot, alignment=Qt.AlignmentFlag.AlignVCenter)
        dot.set_mark(mark)

    def marked_lines(self) -> list[str]:
        """The tones of the dots on this footer's lines, in order — what a test reads."""
        return [dot.tone for dot in self.findChildren(StatMark) if dot.tone]

    @staticmethod
    def _simple_text(line: QHBoxLayout, spec: RollSpec) -> None:
        """The number big, and what it is against in small print after it."""
        from mm_companion.ui.simple.style import set_font, term_label

        big, small = split_roll_label(spec)
        number = QLabel(big)
        set_font(number, "size.simple-value", bold=True)
        number.setStyleSheet(tinted_style("accent.dice", bold=True))
        number.setToolTip(spec.hint)
        line.addWidget(number)
        if small:
            words = term_label(small, wrap=False)
            words.setToolTip(spec.hint)
            line.addWidget(words)

    def build_menu(self, row: QWidget, index: int, spec: RollSpec) -> QMenu | None:
        """A roll line's right-click menu, or ``None`` when it has nothing to offer:
        the Scene's creatures for an attack line, then pinning it to a GM card."""
        menu = QMenu(row)
        added = False
        if not spec.rolled_by_target:
            added = add_target_actions(
                menu,
                spec,
                targets_for(row),
                lambda s, t: self.targetRequested.emit((s, t)),
            )
        if self._pins.enabled and self._pin_ref is not None and spec.kind != KIND_AREA:
            ref = self._pin_ref(index)
            sink = self.unpinRequested if self._pins.is_pinned(ref) else self.pinRequested
            if added:
                menu.addSeparator()
            menu.addAction(self._pins.action_text(ref), lambda: sink.emit(ref))
            added = True
        return menu if added else None

    def _show_menu(self, row: QWidget, pos, index: int, spec: RollSpec) -> None:
        menu = self.build_menu(row, index, spec)
        if menu is not None:
            menu.exec(row.mapToGlobal(pos))
