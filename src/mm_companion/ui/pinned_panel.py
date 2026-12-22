"""The pinned strip: blocks parked on one edge of the window, outside the page.

Everything on the character sheet normally lives on one scrolling page, so a
block you want permanently in view — Conditions during a fight, the hero points —
scrolls away as soon as you read further down. The strip is the place that
doesn't move: a region along one edge of the window (left, right, top or bottom)
holding blocks that stay put while the page scrolls behind them.

The strip is a small canvas, not a single stack. It holds **lines** along its
length, each line holding one or more blocks **across** it, so two pinned blocks
can sit beside each other exactly as two docked blocks share a row. Splitters
give both directions: drag the handle between two lines, or between two blocks
within a line.

Four widgets, in the order they nest:

* :class:`PinnedBoard` — what a host puts in its layout in place of the bare page
  scroll area. A splitter holding the page and the strip; its orientation and the
  order of those two children *are* the strip's edge, and dragging its handle
  sets the strip's thickness.
* :class:`PinnedPanel` — the strip itself: the pin handle plus a splitter of
  lines. The handle is the icon an *empty* strip shows — the thing the strip is
  dragged to another edge by, and the button that opens its menu — and it is
  hidden once a block is pinned; the menu then lives on a right-click of the
  strip's divider and under View ▸ Pinned Strip.
* :class:`_PinnedLine` — one line: a splitter of blocks across the strip.
* :class:`_PinnedSlot` — one pinned block, placed within its cell by the current
  alignment.

Two invariants shape the code:

* **A pinned block always shows all of its content.** Every splitter is
  non-collapsible and every :class:`~mm_companion.ui.block_frame.BlockFrame`
  already reports its full content size as its minimum, so a handle can be
  dragged only as far as the neighbouring block's content allows, and
  :meth:`PinnedPanel.minimumSizeHint` propagates the total up so it holds the
  *window* open rather than clipping. That minimum is capped at the screen, past
  which the strip scrolls — a valve so pinning one block too many can never leave
  a window too large to fit the display.
* **The canvas owns the model.** This module holds no arrangement state; it
  renders what :class:`~mm_companion.ui.block_canvas.BlockCanvas` hands it and
  reports drags and menu choices back, exactly as
  :class:`~mm_companion.ui.block_canvas.RowWidget` does for a docked row.
"""

from __future__ import annotations

from typing import Protocol

from PySide6.QtCore import QPoint, QRect, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QMouseEvent
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QGridLayout,
    QMenu,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from mm_companion.ui import layout_tree as lt
from mm_companion.ui import theme
from mm_companion.ui.block_frame import BlockFrame
from mm_companion.ui.block_sizes import UNBOUNDED, RecommendedSize
from mm_companion.ui.control_icons import IconButton, control_icon
from mm_companion.ui.drop_feedback import DropFeedback, DropIndicator
from mm_companion.ui.grid_handle import handle_thickness
from mm_companion.ui.grid_view import GridSplitter, build_node
from mm_companion.ui.pinned import (
    DEFAULT_EDGE,
    DEFAULT_EXTENT,
    PIN_EDGES,
    PinSlot,
    is_vertical_strip,
)
from mm_companion.ui.widgets import discard_widget, help_markup

#: Floor for the strip's thickness while nothing is pinned. The handle's own size
#: hint wins when it is bigger, so a preset with larger type can't clip its icon.
EMPTY_EXTENT = 34

#: Width of the drop-zone band along each edge of the board while the strip is
#: being dragged to a new edge.
EDGE_BAND = 56

#: Fallback for the usable screen size when no screen resolves (headless tests).

EDGE_LABELS = {"left": "Left", "right": "Right", "top": "Top", "bottom": "Bottom"}


class PinHost(Protocol):
    """What the strip needs from its controller (the block canvas)."""

    def set_pin_edge(self, edge: str) -> None: ...
    def unpin_all(self) -> None: ...
    def pin_edge(self) -> str: ...
    def set_strip_collapsed(self, collapsed: bool) -> None: ...


class PinnedHandle(IconButton):
    """The empty strip's pin icon: its drop target, its drag handle, and its menu.

    Shown **only while nothing is pinned**. An empty strip is otherwise a sliver of
    nothing, and the icon is what makes it findable — a block can be dragged onto
    it, the strip is dragged to another edge by it, and a click opens the strip's
    menu. Once a block is in the strip the icon sat over it as clutter, and every
    job it did has another way in: a block is dropped on the blocks already there,
    and the menu (the edge to sit on, *Unpin all*) is on a right-click of the
    strip's divider and under View ▸ Pinned Strip. The drag only starts once the
    cursor has travelled the platform's drag distance, so a plain click still
    reads as a click.
    """

    drag_started = Signal()
    drag_moved = Signal(QPoint)
    drag_finished = Signal(QPoint)
    menu_requested = Signal(QPoint)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("pinnedHandle")
        self.setIcon(control_icon(self, "pin"))
        self.setAutoRaise(True)
        self.setCursor(Qt.CursorShape.OpenHandCursor)
        self.setToolTip(
            help_markup(
                "**Pinned strip:** blocks here stay put while the page scrolls.\n- Drag a block "
                "here to pin it.\n- Drag this pin to move the strip to another edge.\n- Click for "
                "options."
            )
        )
        self._press: QPoint | None = None
        self._dragging = False

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._press = event.globalPosition().toPoint()
            self._dragging = False
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if self._press is None:
            super().mouseMoveEvent(event)
            return
        position = event.globalPosition().toPoint()
        if not self._dragging:
            if (position - self._press).manhattanLength() < QApplication.startDragDistance():
                super().mouseMoveEvent(event)
                return
            self._dragging = True
            self.drag_started.emit()
        self.drag_moved.emit(position)
        event.accept()

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self._dragging:
            self._dragging = False
            self._press = None
            self.setDown(False)  # ending a drag is not a click
            self.drag_finished.emit(event.globalPosition().toPoint())
            event.accept()
            return
        self._press = None
        super().mouseReleaseEvent(event)

    def contextMenuEvent(self, event) -> None:  # noqa: ANN001 - Qt signature
        self.menu_requested.emit(event.globalPos())
        event.accept()


class PinnedPanel(QFrame):
    """The strip: its pin handle, then the lines of pinned blocks."""

    #: Forwarded from the handle so the board can run the edge-change gesture.
    edge_drag_started = Signal()
    edge_drag_moved = Signal(QPoint)
    edge_drag_finished = Signal(QPoint)

    def __init__(self, host: PinHost, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("pinnedPanel")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self._host = host
        self._edge = DEFAULT_EDGE
        # What is currently rendered, so an unrelated re-render is a no-op. None
        # means "assume nothing": the next render rebuilds (see invalidate).
        self._rendered: lt.Node | None = None
        self._root: QWidget | None = None
        self._frames: dict[str, BlockFrame] = {}

        self._handle = PinnedHandle(self)
        self.allow_collapse = False
        self.collapsed = False
        self._empty_tip = self._handle.toolTip()
        self._handle.drag_started.connect(self.edge_drag_started)
        self._handle.drag_moved.connect(self.edge_drag_moved)
        self._handle.drag_finished.connect(self.edge_drag_finished)
        self._handle.menu_requested.connect(self.open_menu)
        self._handle.clicked.connect(self._handle_clicked)

        # What the strip's blocks are rendered into. One widget, rebuilt from the
        # region tree by the same build_node the page uses, so a block in the strip
        # sits in the same kind of splitter with the same dividers and the same
        # detents as one on the page. The strip used to have its own two container
        # classes for this; the whole point of the rework is that it does not need
        # them.
        self._host_widget = QWidget()
        self._host_widget.setObjectName("pinnedHost")
        self._host_layout = QVBoxLayout(self._host_widget)
        self._host_layout.setContentsMargins(0, 0, 0, 0)
        self._host_layout.setSpacing(0)

        # The last-resort scroll. It is genuinely a last resort now: the strip
        # demands no room of the window, so a strip too short for its blocks
        # squashes them and they reflow, and only once every one of them is at its
        # own floor does anything here have somewhere to scroll to. Both axes stay
        # on `AsNeeded` for that case, where a bar beats clipping a block.
        self._scroll = QScrollArea(self)
        self._scroll.setObjectName("pinnedScroll")
        self._scroll.setWidgetResizable(True)
        self._scroll.setFrameShape(QFrame.Shape.NoFrame)
        self._scroll.setWidget(self._host_widget)

        # A grid rather than a box layout so the edge can be changed by re-placing
        # two widgets: a QWidget's layout can't be swapped out once installed.
        self._grid = QGridLayout(self)
        self._grid.setContentsMargins(0, 0, 0, 0)
        self._grid.setSpacing(0)

        self._indicator = DropIndicator(self)
        self._drops = DropFeedback(self, "#pinnedPanel", radius="radius.canvas")
        self._drops.set_idle("")

        self._apply_edge()
        self._apply_empty_state()

    # -- rendering (driven by the canvas) ------------------------------------

    def invalidate(self) -> None:
        """Force the next render to rebuild even if the tree looks unchanged.

        Much less load-bearing than it was: the comparison is the whole tree now,
        sizes included, so a restore that changes only the proportions is noticed
        on its own — where the old keys-only comparison would silently keep what
        was on screen. It stays for the case the comparison genuinely cannot see,
        which is a *frame* being replaced under an unchanged key.
        """
        self._rendered = None

    def set_blocks(
        self,
        root: lt.Node | None,
        frames: dict[str, BlockFrame],
        edge: str,
    ) -> bool:
        """Render *root* in the strip, skipping the rebuild when nothing moved.

        The canvas re-renders on every structural change, most of which are about
        the page rather than the strip; rebuilding regardless would throw away the
        proportions the user dragged each time they reordered a docked row.

        Answers **whether it rebuilt**, so the board only re-asserts the strip's
        thickness when the strip itself actually changed.

        The tree is compared whole, sizes included, which is simpler than the old
        keys-only comparison and strictly more correct: a restore that changes only
        the proportions is a real change, and used to need an explicit
        :meth:`invalidate` to be noticed at all.
        """
        # None is also the invalidation marker. Restoring an empty strip must
        # clear the old root and collapse the panel to its handle.
        if (
            root is not None
            and root == self._rendered
            and edge == self._edge
            and self._root is not None
        ):
            return False

        edge_changed = edge != self._edge
        self._rendered = root
        self._edge = edge
        self._frames = dict(frames)
        self._clear()
        if edge_changed:
            self._apply_edge()

        if root is not None:
            self._root = build_node(root, self._build_leaf, self._host_widget)
            self._host_layout.addWidget(self._root)
            for key in lt.keys(root):
                frame = self._frames.get(key)
                if frame is not None:
                    frame.show()
        self._apply_empty_state()
        # The strip only scrolls when its blocks genuinely don't fit, and its
        # contents have just changed — so start from the top rather than leaving
        # the offset the old arrangement was scrolled to, which would show the new
        # one decapitated.
        self._scroll.verticalScrollBar().setValue(0)
        self._scroll.horizontalScrollBar().setValue(0)
        return True

    def _build_leaf(self, leaf: lt.Leaf) -> QWidget:
        """One cell of the strip. A tab group there is the host's business, not
        the strip's, so a multi-key leaf shows the tab it has active."""
        return self._frames[leaf.active_key()]

    def split_paths(self) -> list[tuple[tuple[int, ...], QWidget]]:
        """Every splitter in the strip, with the tree path that reaches it.

        What the canvas needs to copy the live sizes back into the region tree —
        the same walk it does over the page, so both sides read their handles home
        through one function.
        """
        found: list[tuple[tuple[int, ...], QWidget]] = []

        def walk(widget: QWidget | None, path: tuple[int, ...]) -> None:
            if isinstance(widget, GridSplitter):
                found.append((path, widget))
                for index in range(widget.count()):
                    walk(widget.widget(index), path + (index,))

        walk(self._root, ())
        return found

    def splitters(self) -> list[QWidget]:
        """Every divider-bearing splitter in the strip, outermost first."""
        return [widget for _path, widget in self.split_paths()]

    def _clear(self) -> None:
        """Empty the strip, handing back every block that is still ours.

        Only the ones still parented into the strip: by the time a re-render gets
        here, a block being dragged out has *already* been moved into its floating
        window, and taking it back would empty that window out (the canvas guards
        its own row teardown the same way). And only the *containers* are shed — a
        cell holding one block **is** that block's frame, so discarding it would
        destroy a live block, exactly as it did on the page.
        """
        root, self._root = self._root, None
        if root is None:
            return
        # With one pinned block the root itself is the frame. It can already
        # belong to a floating window, just as a splitter's children can.
        if root.parentWidget() is not self._host_widget:
            return
        # Asked of the widget tree, not of the frame dict this panel was last
        # handed. That dict is a snapshot, and a block destroyed since it was taken
        # (a Notes copy closed, say) is a dangling C++ object that raises the
        # moment anything asks it a question — and an exception here would take the
        # application down, not merely fail to tidy up.
        for frame in [root, *root.findChildren(BlockFrame)]:
            if isinstance(frame, BlockFrame):
                frame.hide()
                frame.setParent(self)
        self._host_layout.removeWidget(root)
        # A cell holding one block **is** that block's frame, and it has just been
        # rescued above; anything else is a container we made.
        if not isinstance(root, BlockFrame):
            discard_widget(root)

    def _apply_edge(self) -> None:
        """Put the handle at the strip's leading corner and the lines beside it."""
        vertical = is_vertical_strip(self._edge)
        for widget in (self._handle, self._scroll):
            self._grid.removeWidget(widget)
        content_row, content_col = (1, 0) if vertical else (0, 1)
        self._grid.addWidget(self._handle, 0, 0, alignment=Qt.AlignmentFlag.AlignCenter)
        self._grid.addWidget(self._scroll, content_row, content_col)
        for index in (0, 1):
            self._grid.setRowStretch(index, 1 if index == content_row else 0)
            self._grid.setColumnStretch(index, 1 if index == content_col else 0)

    def _handle_clicked(self) -> None:
        if self.collapsed:
            self._host.set_strip_collapsed(False)
        else:
            self.open_menu(self._handle_menu_pos())

    def _apply_empty_state(self) -> None:
        """Collapse to the handle when nothing is pinned, expand when something is.

        The handle goes with it: it is the empty strip's whole content, and over a
        strip full of blocks it was only an icon in the way (see :class:`PinnedHandle`).
        """
        if self.is_empty():
            self.collapsed = False
        folded = self.is_empty() or self.collapsed
        self._handle.setText("Pins" if self.collapsed else "")
        self._handle.setToolButtonStyle(
            Qt.ToolButtonStyle.ToolButtonTextOnly
            if self.collapsed
            else Qt.ToolButtonStyle.ToolButtonIconOnly
        )
        self._handle.setFixedWidth(
            max(int(theme.metric("column.chip-button")), self._handle.sizeHint().width())
        )
        self._handle.setToolTip("Expand pinned strip" if self.collapsed else self._empty_tip)
        self._handle.setAccessibleName("Expand pinned strip" if self.collapsed else "Pinned strip")
        self._scroll.setVisible(not folded)
        self._handle.setVisible(folded)
        self.setMinimumSize(0, 0)
        self.setMaximumSize(UNBOUNDED, UNBOUNDED)
        if folded:
            # A strip the user could drag wide while it holds nothing would just be
            # a dead margin, so an empty one is pinned to the size of its handle.
            if is_vertical_strip(self._edge):
                self.setFixedWidth(self.empty_extent())
            else:
                self.setFixedHeight(self.empty_extent())
        self.updateGeometry()

    def empty_extent(self) -> int:
        """How thick the strip is with nothing pinned: its handle, and no more."""
        hint = self._handle.sizeHint()
        along_thickness = hint.width() if is_vertical_strip(self._edge) else hint.height()
        return max(EMPTY_EXTENT, along_thickness + 4)

    def recommended_size(self) -> RecommendedSize:
        """How thick the strip would like to be, from the blocks that are in it.

        The strip's *internal* dividers have always marked their detents — they
        are the page's own splitters, so they came with them. The handle that sets
        the strip's **thickness** had none: it is the one divider in the app that
        was a bare ``QSplitter``, so dragging the strip wider or narrower was the
        only resize on the sheet with no hint of where the blocks would like to
        stop. This is the number that fixes that.

        Asked of the region tree rather than of Qt, because the answer is a sum
        along one axis and a maximum across it, and only the tree knows which is
        which: two blocks stacked down a strip on the left both want their own
        *width*, so the strip wants the wider of them; the same two side by side
        along the bottom want the strip to be as thick as the taller. Duck-typed
        into the grid exactly like a frame's own, so
        ``grid_view._recommended_extent`` needs no case for it.
        """
        thickness = self._node_extent(self._rendered)
        if thickness <= 0:
            return RecommendedSize()
        thickness += self._chrome()
        vertical = is_vertical_strip(self._edge)
        return RecommendedSize(thickness if vertical else 0, 0 if vertical else thickness)

    def _chrome(self) -> int:
        """What the strip costs around its blocks, across its thickness."""
        margins = self._grid.contentsMargins()
        vertical = is_vertical_strip(self._edge)
        if vertical:
            return margins.left() + margins.right() + 2 * self._scroll.frameWidth()
        return margins.top() + margins.bottom() + 2 * self._scroll.frameWidth()

    def _node_extent(self, node: lt.Node | None) -> int:
        """How much of the strip's thickness *node* wants.

        A run **along** the thickness adds up (and pays for the dividers between);
        a run across it takes the largest, since its children share the thickness
        rather than dividing it. A cell is the largest recommendation of the
        blocks in it — a tab group shows one at a time, so the group wants
        whatever its roomiest member does.
        """
        if node is None:
            return 0
        along_thickness = lt.HORIZONTAL if is_vertical_strip(self._edge) else lt.VERTICAL
        if isinstance(node, lt.Leaf):
            wanted = 0
            for key in node.keys:
                frame = self._frames.get(key)
                if frame is None:
                    continue
                size = frame.recommended_size()
                stated = size.width if is_vertical_strip(self._edge) else size.height
                wanted = max(wanted, int(stated))
            return wanted
        extents = [self._node_extent(child) for child in node.children]
        if not extents:
            return 0
        if node.orientation == along_thickness:
            return sum(extents) + handle_thickness() * (len(extents) - 1)
        return max(extents)

    def content_extent(self) -> int:
        """How thick a side strip must be for no block in it to be cut off.

        The measured counterpart of :meth:`recommended_size`: a block's
        recommendation is a stated number, tuned on one machine's fonts, and the
        roller stated 360 for content that needs 363 there and more on a larger font
        — so a strip opened at the recommendation clipped the Ask button and every
        spin box's arrows. Only a **side** strip is measured: across a bottom strip
        the blocks reflow into rows and their height is not a thing to fit to.
        """
        if not is_vertical_strip(self._edge) or self._rendered is None:
            return 0
        widest = max(
            (
                frame.content_width()
                for key, frame in self._frames.items()
                if key in lt.keys(self._rendered) and hasattr(frame, "content_width")
            ),
            default=0,
        )
        return widest + self._chrome() if widest else 0

    def minimumSizeHint(self) -> QSize:  # noqa: N802 - Qt override
        """Its handle, and nothing about what is pinned in it.

        This used to report the strip's whole content — capped at the usable
        screen — precisely so that the *window* would be held open rather than the
        strip growing a scrollbar. That was the right answer while a block's
        minimum was its content and squashing one meant clipping it. It is the
        wrong answer now, and the last place in the app where the content could
        still push the window around: a pinned block reflows and, past that,
        scrolls inside its own frame, so the strip has no width it has to demand.

        An empty strip keeps its handle's size, because it has to remain findable
        and droppable; a full one hides the handle and asks for nothing at all.
        """
        base = super().minimumSizeHint()
        if not self.is_empty():
            return base
        hint = self._handle.sizeHint()
        vertical = is_vertical_strip(self._edge)
        return QSize(
            max(base.width(), hint.width() if vertical else 0),
            max(base.height(), hint.height() if not vertical else 0),
        )

    # -- queries the canvas and the board ask ---------------------------------

    def is_empty(self) -> bool:
        return self._root is None

    def edge(self) -> str:
        return self._edge

    def region(self) -> lt.Node | None:
        """The tree currently rendered."""
        return self._rendered

    def frames(self) -> list[BlockFrame]:
        """Every block in the strip, in reading order."""
        return [self._frames[key] for key in lt.keys(self._rendered) if key in self._frames]

    # -- drop target ----------------------------------------------------------

    #: How far inside a block's edges a drop has to be to mean "beside" rather
    #: than "at this end of the strip". The same band the page uses at a row edge,
    #: and it is what keeps both answers reachable.
    EDGE_BAND = 12

    def drop_slot(self, global_pos: QPoint) -> PinSlot | None:
        """Where a block dropped at *global_pos* would land, or None if off the strip.

        The same four-way reading the page makes, minus the merge: a drop names the
        block it lands beside and which side of it to take. A strip with nothing in
        it answers with no target at all, which the canvas reads as "you are the
        first thing here".
        """
        if not self.isVisible():
            return None
        local = self.mapFromGlobal(global_pos)
        if not self.rect().contains(local):
            return None
        frame = self._frame_under(global_pos)
        if frame is None:
            return PinSlot()
        return PinSlot(frame.key, self._side_of(frame, global_pos))

    def _frame_under(self, global_pos: QPoint) -> BlockFrame | None:
        for frame in self.frames():
            if not frame.isVisible():
                continue
            if frame.rect().contains(frame.mapFromGlobal(global_pos)):
                return frame
        return None

    def _side_of(self, frame: BlockFrame, global_pos: QPoint) -> str:
        """Which side of *frame* the pointer is nearest, along the strip first.

        Along the strip is the axis a drop most often means — a strip is a column
        of blocks, and putting one above or below another is the ordinary gesture —
        so the bands at either end of the block are checked before the sides.
        """
        local = frame.mapFromGlobal(global_pos)
        rect = frame.rect()
        vertical = is_vertical_strip(self._edge)
        if vertical:
            band = min(self.EDGE_BAND * 2, max(1, rect.height() // 3))
            if local.y() < rect.top() + band:
                return "top"
            if local.y() > rect.bottom() - band:
                return "bottom"
            return "left" if local.x() < rect.center().x() else "right"
        band = min(self.EDGE_BAND * 2, max(1, rect.width() // 3))
        if local.x() < rect.left() + band:
            return "left"
        if local.x() > rect.right() - band:
            return "right"
        return "top" if local.y() < rect.center().y() else "bottom"

    def show_drop(self, slot: PinSlot) -> None:
        """Light the strip up and mark where the block would land."""
        self._drops.show_accept()
        rect = self._indicator_rect(slot)
        if rect is None:
            self._indicator.hide_indicator()
            return
        self._indicator.move_to(rect)

    def hide_drop(self) -> None:
        self._drops.clear()
        self._indicator.hide_indicator()

    def _indicator_rect(self, slot: PinSlot) -> QRect | None:
        """The insert line, along whichever edge of the target block was named."""
        if slot.target is None:
            return None
        frame = self._frames.get(slot.target)
        if frame is None or not frame.isVisible():
            return None
        geo = QRect(self.mapFromGlobal(frame.mapToGlobal(QPoint(0, 0))), frame.size())
        thick = 3
        if slot.side == "left":
            return QRect(geo.left() - 1, geo.top(), thick, geo.height())
        if slot.side == "right":
            return QRect(geo.right() - 1, geo.top(), thick, geo.height())
        if slot.side == "top":
            return QRect(geo.left(), geo.top() - 1, geo.width(), thick)
        return QRect(geo.left(), geo.bottom() - 1, geo.width(), thick)

    # -- the menu -------------------------------------------------------------

    def contextMenuEvent(self, event) -> None:  # noqa: ANN001 - Qt signature
        self.open_menu(event.globalPos())
        event.accept()

    def open_menu(self, global_pos: QPoint) -> None:
        """Position / alignment / unpin — the menu route to what the drags do."""
        self.build_menu().exec(global_pos)

    def build_menu(self) -> QMenu:
        """The strip's menu, built fresh so it always shows the live state."""
        menu = QMenu(self)
        self.fill_menu(menu)
        return menu

    def fill_menu(self, menu: QMenu) -> None:
        """Add the strip's items to *menu* — its own, or the window's View ▸ Pinned Strip."""
        position = menu.addMenu("Position")
        for edge in PIN_EDGES:
            action = position.addAction(EDGE_LABELS[edge])
            action.setCheckable(True)
            action.setChecked(edge == self._host.pin_edge())
            action.triggered.connect(lambda _checked=False, e=edge: self._host.set_pin_edge(e))
        menu.addSeparator()
        if self.allow_collapse:
            label = "Expand pinned strip" if self.collapsed else "Collapse pinned strip"
            action = menu.addAction(label)
            action.setEnabled(not self.is_empty())
            action.triggered.connect(lambda: self._host.set_strip_collapsed(not self.collapsed))
        unpin = menu.addAction("Unpin all")
        unpin.setEnabled(self._root is not None)
        unpin.triggered.connect(lambda: self._host.unpin_all())

    def _handle_menu_pos(self) -> QPoint:
        return self._handle.mapToGlobal(self._handle.rect().bottomLeft())


def attach_strip_menu(menu: QMenu, panel: PinnedPanel) -> None:
    """Make *menu* (a window's View ▸ Pinned Strip) the strip's menu, refilled on open.

    Refilled rather than built once, so the edge it ticks and whether *Unpin all*
    has anything to do are read at the moment it is opened. The submenus a refill
    replaces are deleted with it: ``QMenu.clear`` drops the actions but not the
    menus behind them.
    """

    def refill() -> None:
        for child in menu.findChildren(QMenu):
            child.deleteLater()
        menu.clear()
        panel.fill_menu(menu)

    menu.aboutToShow.connect(refill)


class EdgeZoneOverlay(QWidget):
    """The four drop zones shown while the strip is dragged to another edge.

    Transparent to the mouse: the gesture is driven by the handle's own move
    events (the button is still held down over there), so the overlay must never
    become the widget under the cursor.
    """

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.setObjectName("pinnedEdgeOverlay")
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self._hover: str | None = None
        self._zones = {edge: QFrame(self) for edge in PIN_EDGES}
        for zone in self._zones.values():
            zone.setObjectName("pinnedEdgeZone")
        self._restyle()

    def edge_at(self, global_pos: QPoint) -> str | None:
        """Which edge band *global_pos* falls in, or None (outside, or the middle)."""
        local = self.mapFromGlobal(global_pos)
        if not self.rect().contains(local):
            return None
        for edge, zone in self._zones.items():
            if zone.geometry().contains(local):
                return edge
        return None

    def hovered_edge(self) -> str | None:
        return self._hover

    def set_hover(self, edge: str | None) -> None:
        if edge == self._hover:
            return
        self._hover = edge
        self._restyle()

    def _restyle(self) -> None:
        idle = theme.wash("accent", 0.08)
        active = theme.wash("accent", 0.28)
        width = int(theme.metric("border.width.emphasis"))
        accent = theme.color("accent")
        for edge, zone in self._zones.items():
            lit = edge == self._hover
            zone.setStyleSheet(
                f"#pinnedEdgeZone {{ background: {active if lit else idle};"
                f" border: {width}px solid {accent if lit else 'transparent'}; }}"
            )

    def resizeEvent(self, event) -> None:  # noqa: ANN001 - Qt signature
        """Lay the four bands along the edges (the corners go to the side bands)."""
        super().resizeEvent(event)
        width, height = self.width(), self.height()
        band = min(EDGE_BAND, max(1, min(width, height) // 3))
        self._zones["left"].setGeometry(0, 0, band, height)
        self._zones["right"].setGeometry(width - band, 0, band, height)
        self._zones["top"].setGeometry(band, 0, max(0, width - 2 * band), band)
        self._zones["bottom"].setGeometry(band, height - band, max(0, width - 2 * band), band)


class _BoardSplitter(GridSplitter):
    """The one divider that sets the strip's thickness.

    A ``GridSplitter`` so the strip's edge is dragged by the same handle, drawn
    the same way and sticking at a recommended size the same way as every other
    divider on the sheet — it was a bare ``QSplitter`` before, which is why this
    was the only resize in the app with no detent and no mark.

    It offers **one** target where the class it extends offers two. The other pane is the
    whole page, whose ``sizeHint`` is a number about a scroll area rather than a
    width anybody wants the strip to stop at, and a detent there would be a mark
    on the page side promising something nobody meant.
    """

    def __init__(self, panel: QWidget, orientation: Qt.Orientation, parent: QWidget) -> None:
        super().__init__(orientation, parent)
        self.setObjectName("pinnedBoardSplitter")
        self._panel = panel
        # The strip is never collapsed by a drag: its handle *is* the strip when
        # nothing is pinned, and a collapsed one could not be got back.
        self.setChildrenCollapsible(False)

    def handle_menu(self, index: int, global_pos: QPoint) -> None:
        """Right-clicking the strip's divider opens the strip's menu.

        The one place the menu is always within reach: the pin icon that used to
        open it is only shown while the strip is empty.
        """
        del index
        self._panel.open_menu(global_pos)

    def detent_positions(self, index: int) -> list[int]:
        sizes = self.sizes()
        if not 0 < index < len(sizes):
            return []
        wanted = self._panel.recommended_size()
        horizontal = self.orientation() == Qt.Orientation.Horizontal
        stated = wanted.width if horizontal else wanted.height
        if stated <= 0:
            return []
        total = sum(sizes) + self.handleWidth() * (len(sizes) - 1)
        # Which side of the handle the strip is on decides which end the target is
        # measured from — the same sum the page's splitter does, with one target.
        leading = self.widget(index - 1) is self._panel
        target = int(stated) if leading else total - self.handleWidth() - int(stated)
        return [target] if target >= 0 else []


class PinnedBoard(QWidget):
    """The page and the pinned strip side by side; the strip's edge *is* the layout.

    A host swaps this in for its bare page scroll area and is otherwise unchanged:
    it still builds the scroll area, still hands it to the canvas, and reads it
    back through :meth:`page_scroll_area`.
    """

    def __init__(self, page: QWidget, host: PinHost, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("pinnedBoard")
        self._host = host
        self._page = page
        self._edge = DEFAULT_EDGE
        self._extent = DEFAULT_EXTENT
        self._overlay: EdgeZoneOverlay | None = None

        self.panel = PinnedPanel(host, self)
        self.panel.edge_drag_started.connect(self._edge_drag_started)
        self.panel.edge_drag_moved.connect(self._edge_drag_moved)
        self.panel.edge_drag_finished.connect(self._edge_drag_finished)

        self._splitter = _BoardSplitter(self.panel, Qt.Orientation.Horizontal, self)
        # The one place the strip's thickness is *chosen*: this signal fires for a
        # dragged handle and never for setSizes, so content that forces the strip
        # open is not mistaken for a preference (see _remember_dragged_extent).
        self._splitter.splitterMoved.connect(self._remember_dragged_extent)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(self._splitter)

        # A rebuilt strip's minimum is not known until Qt has re-laid it out, and a
        # splitter clamps the sizes it is given against the minimum *of the moment* —
        # so an extent applied during the rebuild gets pinned to a stale, larger one
        # (an edge change is the clear case: the strip keeps the old axis's minimum)
        # and nothing brings it back down. So when a pass doesn't get the thickness
        # it asked for, it tries again on a later turn — a few times, then gives up,
        # because a minimum that is genuinely larger will never yield.
        self._settle_tries = 0
        self._settle = QTimer(self)
        self._settle.setSingleShot(True)
        self._settle.timeout.connect(self._apply_extent)

        # Whether the thickness still has to be fitted to what is pinned — true for
        # a strip that has just been opened, restored or reset, and settled the
        # first time it can be measured. See fit_to_content.
        self._fit_pending = True

        self._apply_edge()

    # -- the host's seam ------------------------------------------------------

    def page_scroll_area(self) -> QWidget:
        return self._page

    # -- what the canvas drives ----------------------------------------------

    def set_blocks(
        self,
        root: lt.Node | None,
        frames: dict[str, BlockFrame],
        edge: str,
    ) -> bool:
        """Render the strip, re-laying the board out first when the edge changed.

        Answers whether the strip actually rebuilt, which the canvas needs: the
        dividers are new widgets on a rebuild and it has to follow the new ones,
        and following the old ones twice would close a block twice.

        The thickness is only re-asserted when the strip actually rebuilt. The canvas
        re-renders the strip on every structural change, and most of them are about
        the page — so settling a thickness nothing asked to change meant five
        ``setSizes`` in 80ms fighting a minimum that was already satisfied, on every
        single drop. The retries exist for a *stale* minimum, which is only possible
        just after a rebuild; a minimum that is genuinely larger never yields, and on
        a stock sheet it never can (the default extent is 320 against the Dice
        block's 360 floor), so the loop ran to its cap every time. That was the
        jitter when rearranging blocks.
        """
        if edge != self._edge:
            self._edge = edge
            self._fresh_settle()
            self._apply_edge()  # ends in _apply_extent, as it always has
        rebuilt = self.panel.set_blocks(root, frames, edge)
        if rebuilt:
            self._fresh_settle()
            self._apply_extent()
        return rebuilt

    def invalidate(self) -> None:
        """Make the next render rebuild the strip (see :meth:`PinnedPanel.invalidate`)."""
        self.panel.invalidate()

    #: The most of the window a strip may take when it is fitted to its blocks, so a
    #: small screen keeps at least half its width for the page. Half rather than
    #: less because the roller is what a small screen is *played* from: at 40% an
    #: 800px window still cut it off. A strip that needs more than this opens at
    #: this and its blocks clip; the user can still drag it.
    FIT_SHARE = 0.5

    def set_extent(self, extent: int) -> None:
        """Set the strip's thickness — a restored layout, not a live drag."""
        if extent > 0:
            self._extent = extent
        # A saved folded strip already records its user's expanded thickness.
        self._fit_pending = not self.panel.collapsed
        self._fresh_settle()
        self._apply_extent()

    def set_collapsed(self, collapsed: bool, *, restore: bool = False) -> None:
        """Fold the live scroll area away without moving any of its blocks."""
        panel = self.panel
        collapsed = collapsed and panel.allow_collapse and not panel.is_empty()
        if collapsed == panel.collapsed:
            return
        panel.collapsed = collapsed
        panel._apply_empty_state()
        self._fresh_settle()
        self._apply_extent()
        if not restore:
            target = panel._handle if collapsed else panel._scroll.focusWidget()
            if target is not None and target.isVisible():
                target.setFocus(Qt.FocusReason.OtherFocusReason)

    def fit_to_content(self, total: int) -> None:
        """Widen the strip to what its blocks need, once, as a layout is opened.

        A strip opens at the thickness the layout says — the default 320, or what a
        saved layout remembered — and the roller in it needs about 363, so every
        fresh sheet and every Reset Layout opened with the roller cut off down its
        right-hand side, and a screen with larger fonts needs more again. So the
        first time the strip can be measured after being opened, restored or reset,
        it is given at least :meth:`PinnedPanel.content_extent`, capped at
        :attr:`FIT_SHARE` of the window.

        Only *opening* a layout fits, never a later rebuild: a strip the user has
        dragged narrower stays where they put it for the rest of the session. It is
        the width a strip opens at, not a minimum it reports — nothing here can hold
        the window open.
        """
        if not self._fit_pending or self.panel.is_empty() or self.panel.collapsed or total <= 0:
            return
        self._fit_pending = False
        need = self.panel.content_extent()
        if need <= self._extent:
            return
        cap = int(total * self.FIT_SHARE)
        self._extent = max(self._extent, min(need, cap))

    def extent(self) -> int:
        """The strip's live thickness, or 0 while it is empty.

        This can be *more* than :meth:`desired_extent` when the pinned blocks force
        the strip open — which is why it is not what gets remembered.
        """
        if self.panel.is_empty():
            return 0
        sizes = self._splitter.sizes()
        index = self._panel_index()
        return sizes[index] if index < len(sizes) else 0

    def desired_extent(self) -> int:
        """The thickness the strip has been *asked* for, dragged or restored.

        The value worth persisting. Reading the live thickness instead would bake
        in whatever a block happened to force at the time, and the strip would keep
        that width forever — leaving dead space beside a block that can't fill it
        once the block that needed the room has moved or gone.
        """
        return self._extent

    def drop_slot(self, global_pos: QPoint) -> PinSlot | None:
        return self.panel.drop_slot(global_pos)

    def show_drop(self, slot: PinSlot) -> None:
        self.panel.show_drop(slot)

    def hide_drop(self) -> None:
        self.panel.hide_drop()

    def edge(self) -> str:
        return self._edge

    # -- layout ---------------------------------------------------------------

    def _panel_index(self) -> int:
        """Which side of the splitter the strip sits on."""
        return 0 if self._edge in ("left", "top") else 1

    def _apply_edge(self) -> None:
        """Re-orient the splitter and put the strip on the page's chosen side.

        ``insertWidget`` both adds and *moves*, so the two children are re-ordered
        without ever being detached — a widget briefly parented to nothing would
        flash up as a window of its own.
        """
        self._splitter.setOrientation(
            Qt.Orientation.Horizontal if is_vertical_strip(self._edge) else Qt.Orientation.Vertical
        )
        panel_first = self._panel_index() == 0
        order = [self.panel, self._page] if panel_first else [self._page, self.panel]
        for index, widget in enumerate(order):
            self._splitter.insertWidget(index, widget)
            widget.show()
        # The page absorbs a window resize; the strip keeps the thickness it was
        # dragged to.
        self._splitter.setStretchFactor(0 if panel_first else 1, 0)
        self._splitter.setStretchFactor(1 if panel_first else 0, 1)
        self._apply_extent()

    def _remember_dragged_extent(self, _pos: int = 0, _index: int = 0) -> None:
        """Take the thickness the user just dragged the handle to as the wanted one.

        Only a real drag reaches here: ``splitterMoved`` is emitted from the handle,
        not from ``setSizes``. That distinction is the whole point — the strip is
        also pushed wider by a block that needs the room, and treating *that* as a
        choice left it stuck at that width afterwards.
        """
        if self.panel.is_empty() or self.panel.collapsed:
            return  # an empty strip is its handle; there is no thickness to choose
        live = self.extent()
        if live > 0:
            self._extent = live

    def _apply_extent(self) -> None:
        """Give the splitter the strip's thickness and the page the rest.

        Asks again on a later turn when it doesn't get the thickness it asked for,
        which is how a size clamped against a not-yet-updated minimum converges
        instead of sticking (see the ``_settle`` timer in ``__init__``).
        """
        total = self._splitter.width() if is_vertical_strip(self._edge) else self._splitter.height()
        if total > self.panel.empty_extent() * 3:
            # Laid out at a real size: the one moment the fit can be measured.
            self.fit_to_content(total)
        if total <= 0:
            # Not laid out yet; any ratio will do.
            total = max(self._extent, self.panel.empty_extent()) * 3
        # An empty strip is its handle and nothing else. It has to be re-split
        # explicitly: the panel pinning its own thin size doesn't move a splitter
        # that has already been given sizes, so the strip would keep the width it
        # had when its last block left until the handle was nudged.
        folded = self.panel.is_empty() or self.panel.collapsed
        wanted = self.panel.empty_extent() if folded else self._extent
        strip = max(1, min(wanted, total - 1))
        sizes = [total - strip, strip]
        if self._panel_index() == 0:
            sizes.reverse()
        self._splitter.setSizes(sizes)
        if not folded and self.extent() != strip:
            self._ask_again()

    #: How many turns the extent may spend converging, and how long each waits.
    SETTLE_TRIES = 5
    SETTLE_MS = 16

    def _ask_again(self) -> None:
        """Re-apply the extent on a later turn, a bounded number of times."""
        if self._settle_tries >= self.SETTLE_TRIES:
            return
        self._settle_tries += 1
        self._settle.start(self.SETTLE_MS)

    def _fresh_settle(self) -> None:
        """A new intent for the thickness: allow the retries again."""
        self._settle_tries = 0

    # -- the edge-change gesture ----------------------------------------------

    def _edge_drag_started(self) -> None:
        overlay = EdgeZoneOverlay(self)
        overlay.setGeometry(self.rect())
        overlay.show()
        overlay.raise_()
        self._overlay = overlay

    def _edge_drag_moved(self, global_pos: QPoint) -> None:
        if self._overlay is not None:
            self._overlay.set_hover(self._overlay.edge_at(global_pos))

    def _edge_drag_finished(self, global_pos: QPoint) -> None:
        overlay, self._overlay = self._overlay, None
        if overlay is None:
            return
        edge = overlay.edge_at(global_pos)
        overlay.hide()
        overlay.deleteLater()
        if edge is not None:
            self._host.set_pin_edge(edge)

    def resizeEvent(self, event) -> None:  # noqa: ANN001 - Qt signature
        super().resizeEvent(event)
        if self._overlay is not None:
            self._overlay.setGeometry(self.rect())
