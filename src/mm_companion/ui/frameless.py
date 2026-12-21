"""What a window has to supply for itself once it drops the OS frame.

Two of them do: the compact mini roller (:mod:`mm_companion.ui.compact`) and a
block popped out into its own window (:class:`~mm_companion.ui.block_frame.
BlockWindow`). Both trade the platform's title bar for their own — which is worth
it, because a small utility window spends most of its life beside somebody else's
application and the OS chrome is most of what makes it feel like a document — and
both then owe the user the two things that chrome was doing: a way to move the
window, and a way to resize it.

Moving is each window's own business (both already have a drag handle: a block's
title bar, the mini roller's strip). Resizing, the flags, and the sentence the
always-on-top ``🖈`` says about itself are the same job twice, so they live here.
"""

from __future__ import annotations

from PySide6.QtCore import QRect, QSize, Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QHBoxLayout, QSizeGrip, QWidget


def fit_to_screen(rect: QRect, host: QWidget, floor: QSize) -> QRect:
    """Keep the drag handle and sole resize grip reachable on opening.

    Prefer the requested display, even if it is to the left of the primary.
    When a saved monitor has gone away, use the host's screen instead.
    """
    screen = QGuiApplication.screenAt(rect.topLeft()) or QGuiApplication.screenAt(rect.center())
    screen = screen or host.screen()
    placed = QRect(rect)
    if screen is None:
        placed.setSize(rect.size().expandedTo(floor))
        return placed
    bounds = screen.availableGeometry()
    placed.setSize(rect.size().boundedTo(bounds.size()).expandedTo(floor))
    placed.moveLeft(max(bounds.left(), min(placed.left(), bounds.right() - placed.width() + 1)))
    placed.moveTop(max(bounds.top(), min(placed.top(), bounds.bottom() - placed.height() + 1)))
    return placed


def fit_opening_window(window: QWidget) -> None:
    """Keep the first decorated frame within its monitor's available work area.

    Only the first show has this job. Mini mode, dragging, restoring from
    maximized and changing window flags can all show the same window again.
    """
    if window.property("openingFrameChecked"):
        return
    window.setProperty("openingFrameChecked", True)
    if window.isMaximized() or window.isFullScreen() or window.isMinimized():
        return
    frame = window.frameGeometry()
    trim = frame.size() - window.size()
    fitted = fit_to_screen(frame, window, window.minimumSize() + trim)
    if fitted.size() != frame.size():
        window.resize(fitted.size() - trim)
    if fitted.topLeft() != frame.topLeft():
        window.move(fitted.topLeft())


def describe_on_top(on_top: bool) -> str:
    """What a ``🖈`` that pins a *window* says about itself, either way round.

    Both frameless windows carry that button and it means the same thing on both,
    so the sentence lives here beside the flag it describes rather than being
    written out twice — once on the mini roller's strip, once on a floated block's
    title bar — and drifting.
    """
    return (
        "Staying on top of other windows — click to let it fall behind"
        if on_top
        else "Keep this window on top of other applications"
    )


def apply_window_flags(window: QWidget, *, frameless: bool, on_top: bool) -> None:
    """Set *window*'s frameless / always-on-top flags, keeping it where it is.

    Qt **hides** a window whose flags change, and the platform destroys and
    recreates the native window behind it — which loses the geometry too. So this
    re-shows and re-applies it, and it must never be called while a geometry
    animation is running (see :mod:`mm_companion.ui.compact`).

    A window that was never shown is left hidden: a test that only constructs one
    must not have it thrown onto the screen.
    """
    visible = window.isVisible()
    geometry = window.geometry()
    window.setWindowFlag(Qt.WindowType.FramelessWindowHint, frameless)
    window.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, on_top)
    if visible:
        window.show()
        window.setGeometry(geometry)


def size_grip_row(parent: QWidget | None = None) -> QWidget:
    """A right-aligned :class:`QSizeGrip` on a row of its own.

    A row rather than an overlay in the corner: over the content it would sit on
    top of whatever is in that corner — a history card's buttons — and take the
    clicks meant for it.
    """
    row = QWidget(parent)
    box = QHBoxLayout(row)
    box.setContentsMargins(0, 0, 0, 0)
    box.addStretch()
    box.addWidget(QSizeGrip(row))
    return row
