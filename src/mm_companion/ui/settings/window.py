"""The Settings window: a list of pages on the left, the current one on the right.

The window knows nothing about what any of them configure — it picks names out of
:data:`PAGES`, shows one at a time, and on close asks each in turn whether it has
unsaved work and whether what it did needs a relaunch. Adding another area of
settings is an entry in that tuple.

One OK / Cancel / Apply bar acts on every page at once: Apply keeps each page's
unsaved edits, OK does the same and closes, Cancel throws them away. Closing with
the title bar's ✕ asks, page by page.

Which page it opens *on* is the caller's to say (``page=``), so a window that has
its own page — the GM window — lands there rather than making its way past the
one the sheet cares about.

Non-modal and opened with ``.show()``, like the Mod Manager: changing the look
while a character sheet is open beside it is the point, not an accident.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence

from PySide6.QtCore import QSize, QTimer
from PySide6.QtGui import QCloseEvent, QShowEvent
from PySide6.QtWidgets import (
    QComboBox,
    QDialogButtonBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLayout,
    QListWidget,
    QMainWindow,
    QMessageBox,
    QScrollArea,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from mm_companion.ui import theme
from mm_companion.ui.app_restart import defer_restart, restart_app
from mm_companion.ui.reflow import SHED_HYSTERESIS
from mm_companion.ui.settings.general_page import GeneralPage
from mm_companion.ui.settings.gm_page import GMPage
from mm_companion.ui.settings.page import SettingsPage
from mm_companion.ui.settings.theme_page import ThemePage
from mm_companion.ui.widgets import guard_wheel, no_reentry

#: Every page the window offers, in the order the left-hand list shows them. The
#: first is also where a caller that names no page lands.
PAGES: tuple[type[SettingsPage], ...] = (GeneralPage, ThemePage, GMPage)

#: The window's own size. Not a token: a preset says how things *look*, not how
#: big a utility window opens, and the Mod Manager sets its own the same way.
DEFAULT_SIZE = (900, 640)


class _PageStack(QStackedWidget):
    """Only the current page needs scrollbars. Hidden pages can be much wider."""

    def __init__(self) -> None:
        super().__init__()
        self.layout().setSizeConstraint(QLayout.SizeConstraint.SetNoConstraint)
        self.currentChanged.connect(self.updateGeometry)

    def minimumSizeHint(self) -> QSize:  # noqa: N802 - Qt override
        page = self.currentWidget()
        if page is None:
            return QSize(0, 0)
        return page.minimumSizeHint().expandedTo(page.minimumSize())


class SettingsWindow(QMainWindow):
    """Application settings, one page per area."""

    def __init__(
        self,
        parent: QWidget | None = None,
        *,
        page: str = "",
        extra_pages: Sequence[Callable[[QWidget], SettingsPage]] = (),
    ) -> None:
        """*extra_pages* are builders of pages only the opener has — the GM window's
        Session page, bound to its session — listed after :data:`PAGES`."""
        super().__init__(parent)
        self.setWindowTitle("Settings")
        self.resize(*DEFAULT_SIZE)
        self._restart_on_close = False
        # Set by OK and Cancel, which have already said what happens to the edits,
        # so the close they trigger does not ask again.
        self._close_decided = False

        central = QWidget()
        outer = QVBoxLayout(central)

        self._picker = QComboBox()
        self._picker.setAccessibleName("Settings page")
        guard_wheel(self._picker)
        outer.addWidget(self._picker)
        self._picker.hide()
        body = QHBoxLayout()
        self._nav = QListWidget()
        self._nav.setFixedWidth(int(theme.metric("column.settings.nav")))
        self._stack = _PageStack()
        self._pages: list[SettingsPage] = []
        for page_class in (*PAGES, *extra_pages):
            built = page_class(self)
            self._pages.append(built)
            self._nav.addItem(built.title)
            self._picker.addItem(built.title)
            self._stack.addWidget(built)
        # Large fonts or a short work area can make even the smallest page
        # taller than the screen. Keep navigation and the save bar reachable.
        pages = QScrollArea()
        pages.setObjectName("settingsPages")
        pages.setFrameShape(QFrame.Shape.NoFrame)
        pages.setWidgetResizable(True)
        pages.setWidget(self._stack)
        self._nav.currentRowChanged.connect(self._stack.setCurrentIndex)
        self._nav.currentRowChanged.connect(lambda: pages.verticalScrollBar().setValue(0))
        self._nav.currentRowChanged.connect(lambda: pages.horizontalScrollBar().setValue(0))
        self._picker.currentIndexChanged.connect(self._nav.setCurrentRow)
        self._nav.currentRowChanged.connect(self._picker.setCurrentIndex)
        self._nav.setCurrentRow(self._row_for(page))

        body.addWidget(self._nav)
        body.addWidget(pages, stretch=1)
        outer.addLayout(body)
        outer.addLayout(self._build_bottom_bar())
        self.setCentralWidget(central)

    @no_reentry
    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        if not hasattr(self, "_nav"):
            return
        limit = self._nav.width() + int(theme.metric("column.settings.body"))
        narrow = self.width() < limit + (SHED_HYSTERESIS if self._nav.isHidden() else 0)
        self._nav.setVisible(not narrow)
        self._picker.setVisible(narrow)
        for page in self._pages:
            if isinstance(page, GMPage):
                page.fit_lists(self.width() - (0 if narrow else self._nav.width()))

    def showEvent(self, event: QShowEvent) -> None:
        super().showEvent(event)
        screen = self.screen()
        if screen is not None:
            frame = self.frameGeometry().size() - self.size()
            self.resize(self.size().boundedTo(screen.availableGeometry().size() - frame))

    def _row_for(self, page: str) -> int:
        """Which nav row *page* names, by :attr:`SettingsPage.title`.

        An unknown name (or none) falls back to the first page rather than
        raising: this is where a window opens, not a promise it made.
        """
        return next((i for i, p in enumerate(self._pages) if p.title == page), 0)

    def _build_bottom_bar(self) -> QHBoxLayout:
        bar = QHBoxLayout()
        Std = QDialogButtonBox.StandardButton
        self._buttons = QDialogButtonBox(Std.Ok | Std.Cancel | Std.Apply)
        self._buttons.button(Std.Ok).clicked.connect(self._ok)
        self._buttons.button(Std.Cancel).clicked.connect(self._cancel)
        self._apply_button = self._buttons.button(Std.Apply)
        self._apply_button.clicked.connect(self.apply)
        self._changes = QLabel()
        self._changes.setWordWrap(True)
        bar.addWidget(self._changes, 1)
        bar.addWidget(self._buttons)
        # Apply is live only while some page has something to apply. Pages change in
        # many ways (a pin dragged, a theme duplicated), so rather than every page
        # announcing each one, the bar looks — is_dirty is a cheap comparison.
        self._dirty_timer = QTimer(self)
        self._dirty_timer.setInterval(250)
        self._dirty_timer.timeout.connect(self._refresh_apply)
        self._dirty_timer.start()
        self._refresh_apply()
        return bar

    def _refresh_apply(self) -> None:
        dirty = [page.title for page in self._pages if page.is_dirty()]
        restart = [page.title for page in self._pages if page.needs_restart()]
        self._apply_button.setEnabled(bool(dirty))
        notes = []
        if dirty:
            notes.append("Cancel discards edits in " + ", ".join(dirty))
        if restart:
            notes.append("Restart pending for " + ", ".join(restart))
        self._changes.setText(" · ".join(notes))

    def apply(self) -> bool:
        """Keep every page's unsaved edits. Returns whether all of them took."""
        for page in self._pages:
            if page.is_dirty():
                page.save()
        self._refresh_apply()
        for row, page in enumerate(self._pages):
            if page.is_dirty():
                self._nav.setCurrentRow(row)
                return False
        return True

    def _ok(self) -> None:
        # A page whose save did not take (a session that refused the rules) keeps
        # the window open, with its own status line saying why.
        if self.apply():
            self._close_decided = True
            self.close()

    def _cancel(self) -> None:
        self._close_decided = True
        self.close()

    # -- closing ----------------------------------------------------------------

    def closeEvent(self, event: QCloseEvent) -> None:  # noqa: N802 (Qt override)
        """Offer to keep unsaved work, always tear down what was only previewed.

        ``discard`` runs whether the page was saved or not: a page may be showing
        the user something that has no life outside this window — a live theme
        preview, which would otherwise keep dressing the app until it restarted.
        """
        # A refused save must leave every draft intact, including previews on
        # earlier pages. Only tear down the pages once the close can go ahead.
        if not self._close_decided:
            for row, page in enumerate(self._pages):
                if page.is_dirty() and self._prompt_save(page):
                    page.save()
                    if page.is_dirty():
                        self._nav.setCurrentRow(row)
                        event.ignore()
                        return
        self._dirty_timer.stop()
        for page in self._pages:
            page.discard()
        if any(page.needs_restart() for page in self._pages) and self._prompt_restart():
            self._restart_on_close = True
        super().closeEvent(event)
        if self._restart_on_close:
            # Deferred so this window is fully closed before the app tears down.
            defer_restart(restart_app)

    def _prompt_save(self, page: SettingsPage) -> bool:
        choice = QMessageBox.question(
            self,
            "Save changes?",
            f"{page.title} has unsaved changes.\n\nSave them before closing?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.Yes,
        )
        return choice == QMessageBox.StandardButton.Yes

    def _prompt_restart(self) -> bool:
        choice = QMessageBox.question(
            self,
            "Restart to finish applying?",
            "The new look is applied. A few parts of the interface only pick it up "
            "after a restart.\n\nRestart MM-Companion now?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.Yes,
        )
        return choice == QMessageBox.StandardButton.Yes
