"""Theme-tinted controls with keyboard equivalents for pointer actions."""

from __future__ import annotations

from PySide6.QtCore import QSize, Qt, QTimer
from PySide6.QtGui import QIcon, QPalette
from PySide6.QtWidgets import QToolButton, QToolTip, QWidget

from mm_companion.ui import theme
from mm_companion.ui.svg_assets import tinted_svg_pixmap


def control_icon(widget: QWidget, key: str, *, badge: bool = False) -> QIcon:
    """Render a bundled control in the current palette without symbol fonts."""
    edge = int(theme.metric("column.chip-button")) - 2 * int(theme.metric("space.sm"))
    color = (
        theme.color("text.on-badge")
        if badge
        else widget.palette().color(QPalette.ColorRole.ButtonText).name()
    )
    return QIcon(
        tinted_svg_pixmap(
            f"assets/control-{key}.svg", QSize(edge, edge), widget.devicePixelRatioF(), color
        )
    )


class IconButton(QToolButton):
    """The icon stays smaller than its target. Tab exposes the same hint as hover."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setAutoRaise(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setCursor(Qt.CursorShape.ArrowCursor)
        side = int(theme.metric("column.chip-button"))
        self.setFixedSize(side, side)
        edge = side - 2 * int(theme.metric("space.sm"))
        self.setIconSize(QSize(edge, edge))

    def describe(self, key: str, name: str, tip: str = "", *, badge: bool = False) -> None:
        self.setAccessibleName(name)
        self.setToolTip(tip or name)
        self.setIcon(control_icon(self, key, badge=badge))

    def keyPressEvent(self, event) -> None:  # noqa: N802
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            if not event.isAutoRepeat():
                self.click()
            return
        super().keyPressEvent(event)

    def focusInEvent(self, event) -> None:  # noqa: N802
        super().focusInEvent(event)
        if event.reason() in (Qt.FocusReason.TabFocusReason, Qt.FocusReason.BacktabFocusReason):
            QTimer.singleShot(0, self, self._show_hint)

    def _show_hint(self) -> None:
        if self.hasFocus() and self.isVisible():
            QToolTip.showText(self.mapToGlobal(self.rect().bottomLeft()), self.toolTip(), self)

    def focusOutEvent(self, event) -> None:  # noqa: N802
        QToolTip.hideText()
        super().focusOutEvent(event)
