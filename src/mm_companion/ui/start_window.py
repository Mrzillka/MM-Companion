"""The launcher: the first window the user sees.

Action buttons on the left (Create New Character, Open from File…, Open GM
Mode, Join Session, …) beside a scrollable area of character cards on the right. Cards are
read from :func:`~mm_companion.core.library.list_saved_characters`; clicking a
card — or "Open from File…" — loads that character into a read-only sheet. The
library refreshes whenever a sheet is saved or closed, so newly saved characters
appear without restarting.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QStackedLayout,
    QVBoxLayout,
    QWidget,
)

from mm_companion.core import library, storage
from mm_companion.core.library import CharacterSummary, list_saved_characters
from mm_companion.core.session.client import SessionClientError
from mm_companion.ui import loading
from mm_companion.ui.character_files import read_character
from mm_companion.ui.flow_layout import FlowContainer, FlowLayout
from mm_companion.ui.main_window import MainWindow, opening_text
from mm_companion.ui.session_bridge import SessionBridge
from mm_companion.ui.version_badge import VersionBadge
from mm_companion.ui.widgets import discard_widget, guard_wheel, muted_style

CARD_IMAGE_SIZE = 120
CHARACTER_FILTER = "Character files (*.json)"


class CharacterCard(QFrame):
    """A single saved character rendered as a clickable card: image, name, PL.

    Left-click opens the character; right-click offers to delete it. A *removable*
    card (the GM window's NPCs, which belong to a session as well as to the disk)
    offers taking it out of that list first — deleting the file is the heavier of
    the two actions and should not be the only one on offer.
    """

    clicked = Signal(object)
    deleteRequested = Signal(object)
    removeRequested = Signal(object)

    def __init__(
        self,
        summary: CharacterSummary,
        parent: QWidget | None = None,
        *,
        removable: bool = False,
    ) -> None:
        super().__init__(parent)
        self.setFrameShape(QFrame.Shape.StyledPanel)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self._summary = summary
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAccessibleName(summary.name)
        self._removable = removable

        layout = QVBoxLayout(self)

        image = QLabel()
        image.setAlignment(Qt.AlignmentFlag.AlignCenter)
        image.setFixedSize(CARD_IMAGE_SIZE, CARD_IMAGE_SIZE)
        image.setFrameShape(QLabel.Shape.Box)
        resolved = library.resolve_image_path(summary.image_path)
        pixmap = QPixmap(resolved) if resolved else QPixmap()
        if pixmap.isNull():
            image.setText("".join(word[0] for word in summary.name.split()[:2]).upper() or "?")
        else:
            image.setPixmap(
                pixmap.scaled(
                    CARD_IMAGE_SIZE,
                    CARD_IMAGE_SIZE,
                    Qt.AspectRatioMode.KeepAspectRatio,
                    Qt.TransformationMode.SmoothTransformation,
                )
            )
        layout.addWidget(image, alignment=Qt.AlignmentFlag.AlignHCenter)

        name = QLabel(summary.name)
        name.setTextFormat(Qt.TextFormat.PlainText)
        name.setWordWrap(True)
        name.setFixedWidth(CARD_IMAGE_SIZE)
        name.setMaximumHeight(name.fontMetrics().lineSpacing() * 2 + name.fontMetrics().leading())
        name.setToolTip(summary.name)
        name.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(name)

        pl = QLabel(f"PL {summary.power_level}")
        pl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(pl)

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space):
            self.clicked.emit(self._summary)
            return
        super().keyPressEvent(event)

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802 (Qt override)
        if event.button() == Qt.MouseButton.LeftButton and self.rect().contains(event.pos()):
            self.clicked.emit(self._summary)
        super().mouseReleaseEvent(event)

    def contextMenuEvent(self, event) -> None:  # noqa: N802 (Qt override)
        menu = QMenu(self)
        if self._removable:
            menu.addAction(
                "Remove from this session",
                lambda: self.removeRequested.emit(self._summary),
            )
        menu.addAction(
            f"Delete {self._summary.name}",
            lambda: self.deleteRequested.emit(self._summary),
        )
        menu.exec(event.globalPos())


class StartWindow(QMainWindow):
    """Application launch point: action buttons beside the character library."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        # The version lives in the badge under the buttons, not in the title.
        self.setWindowTitle("MM-Companion")
        self.resize(720, 480)
        # Sheet windows opened from here are kept referenced so they aren't
        # garbage-collected (and thus closed) the moment the handler returns.
        self._child_windows: list[MainWindow] = []
        # The mod manager window, kept referenced while open for the same reason.
        self._mods_window: QWidget | None = None
        # The settings window, likewise kept referenced while open.
        self._settings_window: QWidget | None = None
        # The GM window. Only one may exist — it owns the hosted session — so a
        # second "Open GM Mode" raises this one instead of building another.
        self._gm_window: QWidget | None = None

        central = QWidget()
        layout = QHBoxLayout(central)

        layout.addLayout(self._build_button_column(), stretch=1)
        layout.addWidget(self._build_library(), stretch=2)

        self.setCentralWidget(central)

    def _build_button_column(self) -> QVBoxLayout:
        """The left column of action buttons."""
        column = QVBoxLayout()

        create_button = QPushButton("Create New Character")
        create_button.clicked.connect(self._create_new_character)
        column.addWidget(create_button)

        open_button = QPushButton("Open from File…")
        open_button.setToolTip("Open a character file from anywhere on disk")
        open_button.clicked.connect(self._open_existing)
        column.addWidget(open_button)

        gm_button = QPushButton("Open GM Mode")
        gm_button.clicked.connect(self._open_gm_mode)
        column.addWidget(gm_button)

        join_button = QPushButton("Join Session")
        join_button.clicked.connect(self._join_session)
        column.addWidget(join_button)

        mods_button = QPushButton("Manage Mods")
        mods_button.clicked.connect(self._manage_mods)
        column.addWidget(mods_button)

        # The launcher has no menu bar, so the Settings window the sheet reaches
        # through its Settings menu hangs off a button here — the look is
        # changeable before ever opening a character. (For the same reason there
        # is no connection indicator here, and none is wanted: the launcher can
        # never be *in* a session — joining opens a MainWindow and GM Mode a
        # GMWindow, and each carries its own.)
        settings_button = QPushButton("Settings")
        settings_button.clicked.connect(self._open_settings)
        column.addWidget(settings_button)

        exit_button = QPushButton("Exit")
        exit_button.clicked.connect(self.close)
        column.addWidget(exit_button)

        column.addStretch()

        self._version_badge = VersionBadge()
        column.addWidget(self._version_badge)
        return column

    def run_startup_checks(self) -> None:
        """Say how a just-finished update went, then look for a newer release.

        Called by ``__main__`` once the launcher is up, not from the constructor,
        so building a launcher (as every test does) neither reads the update note
        nor reaches the network.
        """
        from mm_companion.ui.update_dialog import report_update_result

        result = report_update_result(self)
        if result is not None and result.succeeded:
            self._version_badge.show_updated(result.from_version)
        if storage.check_for_updates():
            self.check_for_update()

    def check_for_update(self) -> None:
        """Look for a newer release in the background; the badge shows what it finds."""
        self._version_badge.check_for_update()

    def _build_library(self) -> QWidget:
        """The right-hand scroll area holding one card per saved character."""
        # A FlowContainer, so the library reports the height its wrapped rows really
        # need: a bare host claims one row's worth, and every card past the first row
        # is clipped with no scroll bar to reach it.
        self._cards_container = FlowContainer()
        self._cards_flow = FlowLayout(self._cards_container)

        self._empty_state = self._build_empty_state()

        # One host for the scroll area's whole life, with the grid and the empty state
        # taking turns inside it. ``QScrollArea.setWidget`` *deletes* whatever it was
        # already holding, so swapping these two in and out of it destroyed the one
        # being put away: delete your only character and the empty state took the card
        # grid with it, then creating the next one reached for the freed FlowLayout.
        # A stacked layout is the swap without the funeral — it shows exactly one of
        # them and owns both — and it still hands the visible one the whole viewport,
        # which is what centres the empty state and lets the grid scroll.
        host = QWidget()
        self._library_stack = QStackedLayout(host)
        self._library_stack.addWidget(self._cards_container)
        self._library_stack.addWidget(self._empty_state)

        self._library = QScrollArea()
        self._library.setWidgetResizable(True)
        self._library.setWidget(host)
        panel = QWidget()
        column = QVBoxLayout(panel)
        column.setContentsMargins(0, 0, 0, 0)
        self._search = QLineEdit()
        self._search.setPlaceholderText("Search by hero or character name")
        self._search.setClearButtonEnabled(True)
        self._search.setAccessibleName("Search characters")
        column.addWidget(self._search)
        options = QHBoxLayout()
        self._order = QComboBox()
        self._order.addItems(["Name", "Recent saves"])
        self._order.setAccessibleName("Sort characters")
        self._view_mode = QComboBox()
        self._view_mode.addItems(["Cards", "List"])
        self._view_mode.setAccessibleName("Character view")
        for combo in (self._order, self._view_mode):
            guard_wheel(combo)
            options.addWidget(combo)
        column.addLayout(options)
        self._list = QListWidget()
        self._list.setAccessibleName("Saved characters")
        self._list.itemActivated.connect(
            lambda item: self._open_summary(item.data(Qt.ItemDataRole.UserRole))
        )
        self._list.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self._list.customContextMenuRequested.connect(self._list_menu)
        column.addWidget(self._library, 1)
        column.addWidget(self._list, 1)
        self._search.textChanged.connect(self._filter_library)
        self._search.returnPressed.connect(self._open_first)
        self._order.currentIndexChanged.connect(self._filter_library)
        self._view_mode.currentIndexChanged.connect(self._filter_library)
        self._populate_cards()
        return panel

    def _list_menu(self, pos) -> None:
        item = self._list.itemAt(pos)
        if item:
            menu = QMenu(self._list)
            delete = menu.addAction("Delete character…")
            if menu.exec(self._list.viewport().mapToGlobal(pos)) == delete:
                self._delete_summary(item.data(Qt.ItemDataRole.UserRole))
            menu.deleteLater()

    def _open_first(self) -> None:
        if self._matches:
            self._open_summary(self._matches[0])

    def _build_empty_state(self) -> QWidget:
        """What the library shows with nothing saved: a way forward, not a blank."""
        panel = QWidget()
        column = QVBoxLayout(panel)
        column.addStretch()
        label = QLabel("No characters yet")
        label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        label.setEnabled(False)
        column.addWidget(label)
        hint = QLabel("Saved characters show up here. Click one to open it.")
        hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        hint.setWordWrap(True)
        hint.setStyleSheet(muted_style(italic=True))
        column.addWidget(hint)
        self._empty_title = label
        self._empty_hint = hint
        column.addStretch()
        return panel

    def _populate_cards(self) -> None:
        """(Re)fill the library from the store, or show the empty state."""
        self._summaries = list_saved_characters()
        self._filter_library()

    @staticmethod
    def _modified(summary: CharacterSummary) -> float:
        try:
            return summary.path.stat().st_mtime if summary.path else 0
        except OSError:
            return 0

    def _filter_library(self) -> None:
        # Clear any existing cards so a refresh doesn't stack duplicates.
        while self._cards_flow.count():
            item = self._cards_flow.takeAt(0)
            widget = item.widget() if item else None
            if widget is not None:
                discard_widget(widget)

        self._list.clear()
        words = self._search.text().casefold().split()
        summaries = [
            s
            for s in self._summaries
            if all(word in " ".join((s.name, *s.aliases)).casefold() for word in words)
        ]
        if self._order.currentIndex():
            summaries.sort(key=self._modified, reverse=True)
        self._matches = summaries
        compact = bool(summaries and self._view_mode.currentIndex())
        self._library.setVisible(not compact)
        self._list.setVisible(compact)
        for control in (self._search, self._view_mode, self._order):
            control.setVisible(bool(self._summaries))
        if compact:
            for summary in summaries:
                item = QListWidgetItem(f"{summary.name} · PL {summary.power_level}")
                item.setData(Qt.ItemDataRole.UserRole, summary)
                self._list.addItem(item)
            self._list.setCurrentRow(0)
            return
        if not summaries:
            self._empty_title.setText("No matches" if self._summaries else "No characters yet")
            self._empty_hint.setText(
                "Clear the search to see all characters."
                if self._summaries
                else "Choose Create New Character to begin."
            )
            self._library_stack.setCurrentWidget(self._empty_state)
            return

        for summary in summaries:
            card = CharacterCard(summary)
            card.clicked.connect(self._open_summary)
            card.deleteRequested.connect(self._delete_summary)
            self._cards_flow.addWidget(card)
        self._library_stack.setCurrentWidget(self._cards_container)

    def _create_new_character(self) -> None:
        """Open a fresh, editable character sheet, hiding the launcher behind it."""
        self._open_behind_fade(opening_text(None), lambda: MainWindow(locked=False))

    def _open_existing(self) -> None:
        """Pick a saved character file and open it as a read-only sheet."""
        directory = storage.get_workspace().characters_dir
        path, _ = QFileDialog.getOpenFileName(
            self, "Open Character", str(directory), CHARACTER_FILTER
        )
        if path:
            self._open_character(Path(path))

    def _open_summary(self, summary: CharacterSummary) -> None:
        """Open the character a clicked card refers to."""
        if summary.path is not None:
            self._open_character(Path(summary.path))

    def _delete_summary(self, summary: CharacterSummary) -> None:
        """Confirm and delete the character a card refers to, then refresh."""
        if summary.path is None:
            return
        confirm = QMessageBox.question(
            self,
            "Delete character",
            f"Delete “{summary.name}”? This cannot be undone.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if confirm == QMessageBox.StandardButton.Yes:
            library.delete_character(Path(summary.path))
            self._populate_cards()

    def _open_character(self, path: Path) -> None:
        """Load a character from *path* into a read-only sheet."""
        if loading.fading(self):
            return
        character = read_character(self, path)
        if character is None:
            return
        self._open_behind_fade(
            opening_text(character),
            lambda: MainWindow(character=character, path=path, locked=True),
        )

    def _open_behind_fade(self, text: str, build: Callable[[], MainWindow]) -> None:
        """Build a sheet behind the launcher's loading screen, then fade it in.

        The launcher fades to its loading screen the moment it is clicked — before
        the build blocks the event loop — and stays under the sheet until the sheet
        has faded in (ui/loading). A second click while that runs is refused.
        """
        if loading.fading(self):
            return
        built: list[MainWindow] = []

        def opened() -> None:
            if built:
                self._open_sheet(built[0])

        loading.fade_through(self, text, lambda: built.append(build()), opened)

    def _open_sheet(self, window: MainWindow) -> None:
        """Show a sheet window, hide the launcher, and track it for cleanup."""
        self._track_sheet(window)
        loading.show_window(window, replacing=self)

    def _track_sheet(self, window: MainWindow) -> None:
        """Follow a sheet window, and any sheet opened from it (File ▸ New / Open).

        The launcher comes back only when the last of them closes.
        """
        window.closed.connect(lambda w=window: self._on_sheet_closed(w))
        window.saved.connect(self._populate_cards)
        window.childOpened.connect(self._track_sheet)
        self._child_windows.append(window)

    def _on_sheet_closed(self, window: MainWindow) -> None:
        """Drop a closed sheet, refresh the library, and bring the launcher back."""
        if window in self._child_windows:
            self._child_windows.remove(window)
        self._populate_cards()
        if any(isinstance(w, MainWindow) and w.isVisible() for w in self._child_windows):
            return
        self.show()
        self.raise_()
        self.activateWindow()

    def _manage_mods(self) -> None:
        """Open the Mod Manager window."""
        from mm_companion.ui.mods_window import ModsWindow

        window = ModsWindow()
        self._mods_window = window
        window.show()

    def _open_settings(self) -> None:
        """Open the Settings window."""
        from mm_companion.ui.settings import SettingsWindow

        window = SettingsWindow()
        self._settings_window = window
        window.show()

    def _join_session(self) -> None:
        """Join a GM's session and open the character being brought to it.

        The sheet stays open for as long as the player is in the session, pushing
        a snapshot on every change (debounced) so the GM's card is live; closing
        it leaves the session.
        """
        from mm_companion.ui.session_bridge import active_session
        from mm_companion.ui.session_dialogs import JoinSessionDialog

        if loading.fading(self):
            return
        if active_session() is not None:
            QMessageBox.information(
                self,
                "Already in a session",
                "This app is already in a session. Close that window first.",
            )
            return

        dialog = JoinSessionDialog(self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return

        bridge = SessionBridge()
        player_id, player_token = dialog.reclaim_ids()
        path = dialog.character_path()
        character = read_character(self, path) if path is not None else None
        if path is not None and character is None:
            return
        # The join waits on the network and the sheet is a build, so both go behind
        # one loading screen, with its bar up from the start; the warning waits until
        # the screen is down.
        outcome: dict[str, object] = {}

        def join() -> None:
            try:
                with loading.part(0.3):
                    client = bridge.join(
                        dialog.join_code(),
                        dialog.display_name(),
                        player_id=player_id,
                        player_token=player_token,
                    )
            except SessionClientError as exc:
                outcome["failure"] = exc
                return
            loading.say(opening_text(character))
            outcome["window"] = self._build_joined_sheet(dialog, bridge, client, character, path)

        def opened() -> None:
            if "window" in outcome:
                self._open_sheet(outcome["window"])

        def warn() -> None:
            if "failure" in outcome:
                QMessageBox.warning(self, "Could not join", str(outcome["failure"]))

        loading.fade_through(self, "Joining the session…", join, opened, after=warn, at_once=True)

    def _build_joined_sheet(self, dialog, bridge, client, character, path) -> MainWindow:
        """The joined session's bookkeeping, then the sheet it is played from."""
        from mm_companion.ui.session_bridge import set_active_session
        from mm_companion.ui.session_dialogs import record_session_history
        from mm_companion.ui.session_player import attach_player_session

        set_active_session(bridge)

        def remember(*_args: object) -> None:
            """Write the seat down on every connect, not only the first.

            A reconnect can come back with a different token, and the copy on disk
            is what a *later launch* reclaims with — so recording it once at join
            time leaves the next session starting as a stranger.
            """
            record_session_history(
                code=dialog.code_text(),
                session_id=client.session_id,
                session_name=client.session_name,
                display_name=dialog.display_name(),
                player_id=client.player_id,
                player_token=client.player_token,
            )

        remember()
        bridge.connected.connect(remember)

        window = MainWindow(character=character, path=path, locked=True)
        # The pusher keeps the GM's card live; the receiver applies the GM's
        # condition commands back onto this sheet. Both leave when the window closes.
        attach_player_session(window, bridge)
        return window

    def _open_gm_mode(self) -> None:
        """Pick a session to run, then open the GM window already hosting it.

        The launcher stays visible behind it (unlike a character sheet): a GM
        hosting a session still opens character sheets, and the session has to
        survive that. Only one GM window is ever open — it owns the hosted
        session — so a click while it is up just raises it, skipping the pre-stage.

        **Closing the window ends that GM Mode.** It leaves the session as it
        closes, so a click after that goes back through the pre-stage: the GM picks
        a session (the same one, another, or a new one) and connects afresh. It
        used to re-show the closed window instead, already disconnected and with
        nothing in it to connect again — the only way to run a second session was
        to quit the app.
        """
        from mm_companion.core.session.model import new_session
        from mm_companion.core.session.store import SessionStoreError, load_session
        from mm_companion.ui.gm_window import GMWindow
        from mm_companion.ui.session_dialogs import GMSessionLaunchDialog

        if self._gm_window is not None:
            if self._gm_window.isVisible():
                self._gm_window.raise_()
                self._gm_window.activateWindow()
                return
            # Closed, and so already out of its session: let it go and start over.
            closed, self._gm_window = self._gm_window, None
            closed.deleteLater()

        if loading.fading(self):
            return
        dialog = GMSessionLaunchDialog(self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        options = dialog.options()
        session_id = dialog.chosen_session_id()

        entry = dialog.chosen_server_entry()
        # Built (and, for a server's session, connected) behind the launcher's loading
        # screen, then faded in over the launcher, which stays; the warning waits
        # until the screen is down.
        connected: list[bool] = []

        def build() -> None:
            if entry is not None:
                # The session lives on a server: nothing to host, nothing to load off
                # this disk. The window dials in and takes the GM's seat.
                with loading.part(0.7):
                    self._gm_window = GMWindow(host_options=options, autohost=False)
                loading.say("Connecting to the session…")
                connected.append(self._gm_window.connect_to_server(entry, dialog.server_label()))
            else:
                state = None
                if session_id:
                    try:
                        state = load_session(session_id)
                    except SessionStoreError:
                        state = None
                if state is None:
                    state = new_session(options.name)
                self._gm_window = GMWindow(state=state, host_options=options, autohost=True)
                connected.append(True)

        def opened() -> None:
            window = self._gm_window
            if window is None or not any(connected):
                return
            loading.show_window(window)
            window.raise_()
            window.activateWindow()

        def warn() -> None:
            if self._gm_window is None or any(connected):
                return
            QMessageBox.warning(
                self,
                "Could not open the session",
                "The server did not let this app in. Check that it is still running "
                "and that the session is still there, then try again.",
            )
            self._gm_window.close()
            self._gm_window = None

        loading.fade_through(self, "Opening GM Mode…", build, opened, after=warn)
