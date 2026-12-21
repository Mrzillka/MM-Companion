"""A layout that arranges its items left-to-right and wraps to new lines.

Qt ships no wrapping layout out of the box; this is the standard flow-layout
pattern, used here to lay out a variable number of condition chips.
"""

from __future__ import annotations

from PySide6.QtCore import QEvent, QPoint, QRect, QSize, Qt, Signal
from PySide6.QtGui import QResizeEvent
from PySide6.QtWidgets import QFrame, QLayout, QLayoutItem, QSizePolicy, QWidget


class FlowContainer(QWidget):
    """A host widget for a :class:`FlowLayout` that reports its wrapped height.

    A plain ``QWidget`` reports only its (single-row) size hint to a vertical parent
    layout, and the flow's wrapped rows then paint past it, overlapping whatever sits
    below. This subclass pins its ``minimumHeight`` to the flow's height at the width
    it actually has, so the enclosing block grows to fit every row instead.

    Deliberately *not* by advertising height-for-width. Qt asks a height-for-width
    widget how tall it would be at its parent's preferred **hint** width, not at the
    width it is really given — for a flow that is one item's width, so it answers
    with every item in its own row. That inflated figure becomes the enclosing
    block's minimum height, and the surplus goes to whatever else shares the page:
    two NPC cards side by side would claim the height of two rows, and the Players
    block above them would grow to absorb it.

    The pin has to be re-taken whenever the flow re-wraps, and it will not notice on
    its own. A width change arrives as a resize; a change in the items, or in one
    item's size, does not — the widget wants to get *shorter*, and the stale pin is
    exactly what stops it, so no resize ever fires and the pin is never recomputed.
    Left at that the container ratchets: permanently as tall as the most it has ever
    held, with the block around it never giving the space back. Hence the two other
    ways in — :class:`FlowLayout` calls :meth:`refresh_height` as items come and go,
    and a layout request (a child resizing itself) re-takes it too.
    """

    #: The container was given a different width. For a host that has to re-size
    #: the *items* to suit — the GM's card grids give every card one shared width,
    #: and what that width can be depends on how much room the block has. A flow
    #: re-wraps on its own; anything that has to re-measure cannot.
    widthChanged = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        policy = self.sizePolicy()
        policy.setVerticalPolicy(QSizePolicy.Policy.Minimum)
        self.setSizePolicy(policy)
        self._row_height = 0

    def set_minimum_row_height(self, height: int) -> None:
        """Keep the container at least *height* tall even when the flow is shorter.

        For a container that stays visible while empty, so its row doesn't collapse
        to nothing between renders.
        """
        self._row_height = max(0, height)
        self.refresh_height()

    def heightForWidth(self, width: int) -> int:
        """How tall the flow wraps to at *width* — asked for explicitly, not by Qt.

        The layout reports no height-for-width (see the class docstring), so Qt
        never calls this; it is here for callers that know the width they mean.
        """
        layout = self.layout()
        if layout is None:
            return super().heightForWidth(width)
        return max(self._row_height, layout.heightForWidth(width))

    def refresh_height(self) -> None:
        """Re-pin the minimum height to what the flow needs at the current width."""
        if self.layout() is None or self.width() <= 0:
            return
        height = self.heightForWidth(self.width())
        if height != self.minimumHeight():
            self.setMinimumHeight(height)

    def resizeEvent(self, event: QResizeEvent) -> None:
        self.refresh_height()
        if event.oldSize().width() != event.size().width():
            self.widthChanged.emit()
        super().resizeEvent(event)

    def event(self, event: QEvent) -> bool:
        # An item that merely changed *size* re-wraps the flow just as much as one
        # that came or went — an NPC card losing a condition chip, say. Qt tells us
        # about that with a layout request and nothing else, since our own width is
        # untouched and no resize follows.
        if event.type() == QEvent.Type.LayoutRequest:
            self.refresh_height()
        return super().event(event)


class FlowRule(QFrame):
    """A thin upright rule for :meth:`FlowLayout.add_separator`, as tall as *beside*.

    Sized by its hint, never fixed, so the flow can give it no room at all where a
    line wraps around it. Its colour is the caller's (a stylesheet background).
    """

    def __init__(self, thickness: int, beside: QWidget, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._thickness = thickness
        self._beside = beside

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt override
        return QSize(self._thickness, self._beside.sizeHint().height())

    def minimumSizeHint(self) -> QSize:  # noqa: N802 - Qt override
        return QSize(0, 0)


class FlowLayout(QLayout):
    """Lays items out horizontally, wrapping to the next row when out of width."""

    def __init__(
        self, parent: QWidget | None = None, spacing: int = 4, *, trailing: int = 0
    ) -> None:
        super().__init__(parent)
        self.setSpacing(spacing)
        # Keep the last few controls against the right edge, even when they wrap.
        self._trailing = trailing
        self._items: list[QLayoutItem] = []
        self._separators: set[int] = set()  # id() of the separator items
        self.balance_last_row = False
        self._justify = False

    def set_justify(self, justify: bool) -> None:
        """Whether each line's items share out the line's spare width between them, so
        the lines run edge to edge (a justified row) rather than stopping short at the
        left. Only widths change: the wrapping, and so the height, are the same. The last
        of several lines grows no more than the one above it, as text justification
        leaves its last line ragged."""
        self._justify = bool(justify)
        self.invalidate()

    def add_separator(self, widget: QWidget) -> None:
        """Add *widget* as a rule between its neighbours, drawn only between two items
        on one line: where the line wraps around it, it gets no room and no size, so
        no line starts or ends on a stray rule. Decided in the same pass as the
        wrapping, from the width alone, so it adds no adaptive decision of its own.
        """
        self.addWidget(widget)
        self._separators.add(id(self._items[-1]))

    # -- QLayout plumbing -------------------------------------------------
    def addItem(self, item: QLayoutItem) -> None:
        self._items.append(item)
        self._contents_changed()

    def count(self) -> int:
        return len(self._items)

    def itemAt(self, index: int) -> QLayoutItem | None:
        if 0 <= index < len(self._items):
            return self._items[index]
        return None

    def takeAt(self, index: int) -> QLayoutItem | None:
        if 0 <= index < len(self._items):
            item = self._items.pop(index)
            self._separators.discard(id(item))
            self._contents_changed()
            return item
        return None

    def _contents_changed(self) -> None:
        """A different set of items wraps into a different number of rows.

        Nothing else notices: the container's width has not changed, so it gets no
        resize, and its host has no reason to re-measure it. Both this layout's
        cached sizes and the container's pinned height are told directly instead.
        """
        self.invalidate()
        container = self.parentWidget()
        if isinstance(container, FlowContainer):
            container.refresh_height()

    def expandingDirections(self) -> Qt.Orientation:
        return Qt.Orientation(0)

    def hasHeightForWidth(self) -> bool:
        """No — on purpose, even though :meth:`heightForWidth` is implemented.

        Saying yes here (a widget inherits this answer from its layout) makes Qt
        size the container by asking how tall it would be at the *hint* width — a
        single item's width, so every item in its own row — rather than at the width
        it is really given. See :class:`FlowContainer`, which pins its height from
        its actual width instead.
        """
        return False

    def heightForWidth(self, width: int) -> int:
        return self._do_layout(QRect(0, 0, width, 0), test_only=True)

    def setGeometry(self, rect: QRect) -> None:
        super().setGeometry(rect)
        self._do_layout(rect, test_only=False)

    def sizeHint(self) -> QSize:
        return self.minimumSize()

    def minimumSize(self) -> QSize:
        if not self._items:
            return QSize(0, 0)  # an empty flow takes no space, not just its margins
        size = QSize()
        for item in self._items:
            size = size.expandedTo(item.minimumSize())
        margins = self.contentsMargins()
        size += QSize(margins.left() + margins.right(), margins.top() + margins.bottom())
        return size

    # -- layout logic -----------------------------------------------------
    def _do_layout(self, rect: QRect, test_only: bool) -> int:
        if not self._items:
            return 0  # an empty flow takes no height, not just its margins
        margins = self.contentsMargins()
        effective = rect.adjusted(
            margins.left(), margins.top(), -margins.right(), -margins.bottom()
        )
        x = effective.x()
        y = effective.y()
        line_height = 0
        spacing = self.spacing()

        right = effective.x() + effective.width()
        # Each line's items, as (item, x, y, size, is a rule), placed once the line is
        # done so a justified line can widen them first. A rule moves along with its
        # neighbours but never widens.
        line: list[tuple[QLayoutItem, int, int, QSize, bool]] = []
        # What each item on the line above grew by, for a justified last line.
        above: list[int | None] = [None]

        def place(items: list[tuple[QLayoutItem, int, int, QSize, bool]], final: bool) -> None:
            if test_only or not items:
                return
            growing = sum(1 for entry in items if not entry[4])
            last = items[-1]
            spare = right - (last[1] + last[3].width()) if self._justify and growing else 0
            share, extra = divmod(max(0, spare), max(1, growing))
            # The last of several lines grows no more than the line above did. Shared
            # out in full, one pill left over on a line of its own stretched the whole
            # width and read as the roller's main button.
            if final and above[0] is not None and share >= above[0]:
                share, extra = above[0], 0
            above[0] = share
            shift = grown = 0
            for entry, left, top, size, rule in items:
                if self._trailing and not self._justify and entry in self._items[-self._trailing :]:
                    shift = max(0, right - last[1] - last[3].width())
                grow = 0
                if not rule:
                    grow = share + (1 if grown < extra else 0)
                    grown += 1
                entry.setGeometry(QRect(QPoint(left + shift, top), size + QSize(grow, 0)))
                shift += grow

        balance_at = -1
        if self.balance_last_row and len(self._items) >= 4:
            # Preserve natural widths, including long captions. Only move a
            # suffix of the penultimate row when the new last row fits.
            widths = [item.sizeHint().width() for item in self._items]
            previous = start = used = 0
            for index, width in enumerate(widths):
                if used and used + spacing + width > effective.width():
                    previous, start, used = start, index, 0
                used += (spacing if used else 0) + width
            if start == len(widths) - 1 and start - previous >= 3:
                for cut in range(previous + (len(widths) - previous + 1) // 2, start):
                    if sum(widths[cut:]) + spacing * (start - cut) <= effective.width():
                        balance_at = cut
                        break

        for index, item in enumerate(self._items):
            hint = item.sizeHint()
            # Give an oversized quick roll or toolbar part the actual width
            # of its line so its caption can elide or its own controls wrap.
            if (self._justify or self._trailing) and hint.width() > effective.width():
                hint.setWidth(max(item.minimumSize().width(), effective.width()))
            if id(item) in self._separators:
                after = self._items[index + 1] if index + 1 < len(self._items) else None
                # Only between two items: not first on a line, and the next item must
                # fit after it on this one.
                between = (
                    x > effective.x()
                    and after is not None
                    and x + hint.width() + spacing + after.sizeHint().width() <= right
                )
                if not between:
                    if not test_only:
                        item.setGeometry(QRect(QPoint(x, y), QSize(0, 0)))
                    continue
            next_x = x + hint.width() + spacing
            # Against the edge itself, not ``right()``: that is the last pixel *inside*
            # the rect, so a row that fitted exactly used to wrap its last item.
            if (index == balance_at or next_x - spacing > right) and line_height > 0:
                place(line, final=False)
                line = []
                x = effective.x()
                y = y + line_height + spacing
                next_x = x + hint.width() + spacing
                line_height = 0
            line.append((item, x, y, hint, id(item) in self._separators))
            x = next_x
            line_height = max(line_height, hint.height())
        place(line, final=True)

        return y + line_height - rect.y() + margins.bottom()
