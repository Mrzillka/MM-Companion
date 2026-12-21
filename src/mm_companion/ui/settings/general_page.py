"""The General settings page: preferences that are not about the look or the GM.

Six settings. Whether a roll landing in the history also pops up in a corner of
the screen, and which corner (see :mod:`mm_companion.ui.toasts`). Whether a saved
character opens in the simple sheet (the play view,
see :mod:`mm_companion.ui.simple`). Whether the launcher looks for a newer release
when the app starts (see :mod:`mm_companion.core.updates`) — on by default, and here
for whoever would rather the app made no request of its own. Whether, at a table, this
player sets up their own Impress and area attacks or sends them to the GM to set up
(see :mod:`mm_companion.ui.action_ui`). And how the dice roller arranges
itself, as a sheet block and as the GM window's Rolls block alike. Normally it
reflows to whatever room it is given, but two of the shapes it can be in turned
out to be worth choosing outright:
the compact one, which was only ever a way to fit the mini window, and the extended
one, which was only ever what GM Mode happened to be built as. So both are offered
everywhere rather than each staying where it came from.
And whether the roller's Modifier row
is set with step buttons either side of its box or with a slider beside it.

Its change applies to every window already open rather than asking for a
relaunch: the page walks the open top-level windows for anything answering
``sync_dice_layout``, which is the same "reach the live windows" move the GM page
makes for its pinned strips, but duck-typed — so this module drags in neither the
sheet nor the GM window just to be shown.
"""

from __future__ import annotations

from PySide6.QtCore import QSize, Qt
from PySide6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QDialog,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QRadioButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from mm_companion.core import storage
from mm_companion.ui.settings.page import SettingsPage
from mm_companion.ui.toasts import roll_toaster
from mm_companion.ui.widgets import BOLD_STYLE, help_tooltip, muted_style, with_help

NOTIFICATIONS_NOTE = (
    "Every roll, note and request that lands in the history also pops up for a few "
    "seconds in a corner of the screen, on top of every window — so the last roll can "
    "be read without the history taking half the window. Hover one to keep it."
)

#: The corners a notification can stack in, as the combo offers them.
CORNERS: tuple[tuple[str, str], ...] = (
    ("Bottom right", storage.TOAST_CORNER_BOTTOM_RIGHT),
    ("Bottom left", storage.TOAST_CORNER_BOTTOM_LEFT),
    ("Top right", storage.TOAST_CORNER_TOP_RIGHT),
    ("Top left", storage.TOAST_CORNER_TOP_LEFT),
)

UPDATES_NOTE = (
    "Ask GitHub, once each time MM-Companion starts, whether a newer version is out. "
    "Nothing is downloaded until you click Update."
)

ACTIONS_NOTE = (
    "At a table, Impress and an area line open a window where you pick the impression, "
    "the shape and who is targeted — when the GM allows it. Off, they go straight to "
    "the GM, who sets them up. The GM resolves them either way."
)

SIMPLE_NOTE = (
    "The play view: the character on one tight, printable page. A character you open "
    "from your library starts there; a new one still opens for editing, and the Edit "
    "sheet button switches back. Its arrangement is under View > Simple Sheet Layout."
)

NOTE_TEXT = (
    "How the roll controls, the die and the history share the space the roller is "
    "given — in a sheet's Dice block, in GM Mode's Rolls block, and in either "
    "window's pinned strip."
)

MODIFIER_NOTE = (
    "How the roller's rows are set for one roll — the Modifier (or Bonus and Penalty) and "
    "the DC: step buttons either side of the box (−5 −1 +1 +5), or a slider beside it. "
    "The box takes any number typed into it either way."
)

MODIFIER_SPLIT_LABEL = "Separate Bonus and Penalty rows"
MODIFIER_SPLIT_NOTE = (
    "Show the roller's modifier as two rows, Bonus and Penalty, instead of one signed "
    "Modifier row. The roll uses the bonus minus the penalty."
)

#: The modifier row's two ways, as the combo offers them.
MODIFIER_INPUTS: tuple[tuple[str, str], ...] = (
    ("Step buttons", storage.MODIFIER_INPUT_BUTTONS),
    ("Slider", storage.MODIFIER_INPUT_SLIDER),
)

#: The three shapes, in the order they are offered: the label, the layout id, and
#: the line under it. Adding a fourth is an entry here and one in
#: :data:`~mm_companion.core.storage.DICE_LAYOUTS`.
CHOICES: tuple[tuple[str, str, str], ...] = (
    (
        "Normal",
        storage.DICE_LAYOUT_AUTO,
        "Reflow to whatever room there is — a column in the narrow side strip, "
        "one row across a wide bottom one.",
    ),
    (
        "Compact",
        storage.DICE_LAYOUT_COMPACT,
        "The roll settings across the top, the quick rolls beside a smaller die, "
        "the history under both. The shape the mini roller uses, and the shortest.",
    ),
    (
        "Extended",
        storage.DICE_LAYOUT_EXTENDED,
        "The roll controls as a column on the left, the history filling the rest. "
        "The roomiest, and what GM Mode always used to look like.",
    ),
)


class GeneralPage(SettingsPage):
    """Preferences that belong to no other page."""

    title = "General"

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)

        column = QVBoxLayout(self)
        column.addWidget(self._build_notifications())
        column.addWidget(self._build_updates())
        column.addWidget(self._build_simple_sheet())
        column.addWidget(self._build_action_setup())
        column.addWidget(self._build_heading())
        column.addWidget(self._build_dice_layout())
        column.addWidget(self._build_modifier_input())
        preview = QPushButton("Preview roller at current width…")
        preview.clicked.connect(self._preview_roller)
        column.addWidget(preview)
        hint = QLabel("Compact changes the layout. The mini window button opens a separate view.")
        hint.setWordWrap(True)
        column.addWidget(hint)
        column.addStretch()
        column.addWidget(self._build_status())

        self._load()

    # -- construction ------------------------------------------------------------

    def _preview_roller(self) -> None:
        from mm_companion.ui.roll_history import RollHistoryPanel
        from mm_companion.ui.roller.view import DiceRollerView

        # A separate, inert view uses the same layout decisions without
        # borrowing a live roller, its pending check or its keyboard focus.
        host = self.window().parentWidget()
        source = host.findChild(DiceRollerView) if host else None
        dialog = QDialog(self)
        layout = QVBoxLayout(dialog)
        scroll = QScrollArea()
        view = DiceRollerView(history=RollHistoryPanel())
        scroll.setWidget(view)
        view.set_layout(self._chosen())
        view.panel.set_modifier_input(self._modifier_input.currentData())
        view.panel.set_modifier_split(self._modifier_split.isChecked())
        live = source is not None and source.isVisible()
        if live:
            spec = source.panel.current_spec()
            if spec:
                view.panel.prepare_spec(spec)
            view.panel.set_dc(source.panel.dc())
            view.panel.add_bonus(source.panel.adjustment())
        size = source.size() if live else view.sizeHint()
        view.resize(size)
        view.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        for child in view.findChildren(QWidget):
            child.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        # Disable keyboard shortcuts too without dimming the preview.
        from PySide6.QtGui import QShortcut

        for shortcut in view.findChildren(QShortcut):
            shortcut.setEnabled(False)
        layout.addWidget(
            QLabel(
                f"{view.width()} × {view.height()} · "
                + ("current roller" if live else "sample roller")
            )
        )
        layout.addWidget(scroll)
        dialog.setWindowTitle("Roller preview")
        dialog.resize((size + QSize(60, 90)).boundedTo(self.screen().availableSize() * 0.8))
        dialog.exec()
        dialog.deleteLater()

    def _build_notifications(self) -> QWidget:
        panel = QWidget()
        stack = QVBoxLayout(panel)
        stack.setContentsMargins(0, 0, 0, 0)

        title = QLabel("Roll notifications")
        title.setStyleSheet(BOLD_STYLE)
        stack.addWidget(title)

        self._notifications = QCheckBox("Pop up new rolls in a corner of the screen")
        self._notifications.toggled.connect(lambda *_: self._set_status(""))
        stack.addWidget(with_help(self._notifications, NOTIFICATIONS_NOTE))

        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.addWidget(QLabel("Corner:"))
        self._corner = QComboBox()
        for label, corner in CORNERS:
            self._corner.addItem(label, corner)
        self._corner.currentIndexChanged.connect(lambda *_: self._set_status(""))
        self._notifications.toggled.connect(self._corner.setEnabled)
        row.addWidget(self._corner)
        row.addStretch()
        stack.addLayout(row)
        return panel

    def _build_updates(self) -> QWidget:
        panel = QWidget()
        stack = QVBoxLayout(panel)
        stack.setContentsMargins(0, 0, 0, 0)

        title = QLabel("Updates")
        title.setStyleSheet(BOLD_STYLE)
        stack.addWidget(title)

        self._check_updates = QCheckBox("Check for updates when MM-Companion starts")
        self._check_updates.toggled.connect(lambda *_: self._set_status(""))
        stack.addWidget(with_help(self._check_updates, UPDATES_NOTE))
        return panel

    def _build_simple_sheet(self) -> QWidget:
        panel = QWidget()
        stack = QVBoxLayout(panel)
        stack.setContentsMargins(0, 0, 0, 0)

        title = QLabel("Simple sheet")
        title.setStyleSheet(BOLD_STYLE)
        stack.addWidget(title)

        self._simple_on_open = QCheckBox("Open saved characters in the simple sheet")
        self._simple_on_open.toggled.connect(lambda *_: self._set_status(""))
        stack.addWidget(with_help(self._simple_on_open, SIMPLE_NOTE))
        return panel

    def _build_action_setup(self) -> QWidget:
        panel = QWidget()
        stack = QVBoxLayout(panel)
        stack.setContentsMargins(0, 0, 0, 0)

        title = QLabel("Impress and area attacks")
        title.setStyleSheet(BOLD_STYLE)
        stack.addWidget(title)

        self._actions_myself = QCheckBox("Set up my own Impress and area attacks")
        self._actions_myself.toggled.connect(lambda *_: self._set_status(""))
        stack.addWidget(with_help(self._actions_myself, ACTIONS_NOTE))
        return panel

    def _build_heading(self) -> QWidget:
        panel = QWidget()
        stack = QVBoxLayout(panel)
        stack.setContentsMargins(0, 0, 0, 0)

        title = QLabel("Dice roller layout")
        title.setStyleSheet(BOLD_STYLE)
        stack.addWidget(with_help(title, NOTE_TEXT))
        return panel

    def _build_dice_layout(self) -> QWidget:
        """One radio per shape, each with a "?" that says what it looks like.

        Three mutually exclusive arrangements that each need a sentence of
        explanation, which is what radio buttons are for — a combo would hide two
        of the three descriptions behind a click.
        """
        panel = QWidget()
        stack = QVBoxLayout(panel)
        stack.setContentsMargins(0, 0, 0, 0)

        self._buttons = QButtonGroup(self)
        self._choices: dict[str, QRadioButton] = {}
        for label, layout, description in CHOICES:
            button = QRadioButton(label)
            self._buttons.addButton(button)
            self._choices[layout] = button
            button.setToolTip(help_tooltip(description))
            diagram = {
                storage.DICE_LAYOUT_AUTO: "Controls ↓ Die ↓ History   ↔   Controls | Die | History",
                storage.DICE_LAYOUT_COMPACT: "Controls   /   Quick rolls | Die   /   History",
                storage.DICE_LAYOUT_EXTENDED: "Controls + Die | History   ·   stacks when narrow",
            }
            row = QHBoxLayout()
            row.addWidget(with_help(button, description))
            sketch = QLabel(diagram[layout])
            sketch.setWordWrap(True)
            row.addWidget(sketch, 1)
            stack.addLayout(row)
        # A "Saved." line left standing over a choice that has since moved is a lie
        # about the state of the settings file, so the line goes the moment the
        # answer changes.
        self._buttons.buttonToggled.connect(lambda *_: self._set_status(""))
        return panel

    def _build_modifier_input(self) -> QWidget:
        """The roller's modifier row: step buttons (the default) or a slider."""
        panel = QWidget()
        row = QHBoxLayout(panel)
        row.setContentsMargins(0, 0, 0, 0)
        row.addWidget(QLabel("Modifier:"))
        self._modifier_input = QComboBox()
        for label, style in MODIFIER_INPUTS:
            self._modifier_input.addItem(label, style)
        self._modifier_input.currentIndexChanged.connect(lambda *_: self._set_status(""))
        row.addWidget(with_help(self._modifier_input, MODIFIER_NOTE))
        self._modifier_split = QCheckBox(MODIFIER_SPLIT_LABEL)
        self._modifier_split.toggled.connect(lambda *_: self._set_status(""))
        row.addWidget(with_help(self._modifier_split, MODIFIER_SPLIT_NOTE))
        row.addStretch()
        return panel

    def _build_status(self) -> QWidget:
        self._status = QLabel()
        self._status.setWordWrap(True)
        return self._status

    # -- the SettingsPage contract -----------------------------------------------

    def is_dirty(self) -> bool:
        return (
            self._chosen() != self._saved
            or self._check_updates.isChecked() != self._saved_check_updates
            or self._simple_on_open.isChecked() != self._saved_simple_on_open
            or self._actions_myself.isChecked() != self._saved_actions_myself
            or self._notifications.isChecked() != self._saved_notifications
            or self._corner.currentData() != self._saved_corner
            or self._modifier_input.currentData() != self._saved_modifier_input
            or self._modifier_split.isChecked() != self._saved_modifier_split
        )

    def save(self) -> None:
        """Write the preference, and reshape every roller already on screen."""
        storage.set_roll_notifications(self._notifications.isChecked())
        self._saved_notifications = self._notifications.isChecked()
        storage.set_roll_notification_corner(self._corner.currentData())
        self._saved_corner = self._corner.currentData()
        if not self._saved_notifications:
            roll_toaster().clear()
        storage.set_check_for_updates(self._check_updates.isChecked())
        self._saved_check_updates = self._check_updates.isChecked()
        storage.set_simple_sheet_on_open(self._simple_on_open.isChecked())
        self._saved_simple_on_open = self._simple_on_open.isChecked()
        storage.set_resolve_actions_myself(self._actions_myself.isChecked())
        self._saved_actions_myself = self._actions_myself.isChecked()
        storage.set_dice_layout(self._chosen())
        self._saved = self._chosen()
        storage.set_modifier_input(self._modifier_input.currentData())
        self._saved_modifier_input = self._modifier_input.currentData()
        storage.set_modifier_split(self._modifier_split.isChecked())
        self._saved_modifier_split = self._modifier_split.isChecked()
        for window in _open_windows():
            window.sync_dice_layout()
        self._set_status("Saved.")

    def discard(self) -> None:
        self._load()

    # -- state -------------------------------------------------------------------

    def _chosen(self) -> str:
        for layout, button in self._choices.items():
            if button.isChecked():
                return layout
        return storage.DICE_LAYOUT_AUTO

    def _load(self) -> None:
        self._saved_notifications = storage.roll_notifications()
        self._notifications.setChecked(self._saved_notifications)
        self._corner.setEnabled(self._saved_notifications)
        self._saved_corner = storage.roll_notification_corner()
        self._corner.setCurrentIndex(max(0, self._corner.findData(self._saved_corner)))
        self._saved_check_updates = storage.check_for_updates()
        self._check_updates.setChecked(self._saved_check_updates)
        self._saved_simple_on_open = storage.simple_sheet_on_open()
        self._simple_on_open.setChecked(self._saved_simple_on_open)
        self._saved_actions_myself = storage.resolve_actions_myself()
        self._actions_myself.setChecked(self._saved_actions_myself)
        self._saved = storage.dice_layout()
        self._choices[self._saved].setChecked(True)
        self._saved_modifier_input = storage.modifier_input()
        self._modifier_input.setCurrentIndex(
            max(0, self._modifier_input.findData(self._saved_modifier_input))
        )
        self._saved_modifier_split = storage.modifier_split()
        self._modifier_split.setChecked(self._saved_modifier_split)
        self._set_status("")

    def _set_status(self, text: str) -> None:
        self._status.setText(text)
        self._status.setStyleSheet(muted_style(italic=True))


def _open_windows() -> list:
    """Every open window that carries a dice roller it could reshape.

    Duck-typed rather than by class, so a window this module has never heard of —
    a mod's, a later one of ours — joins on the same terms, and so that showing the
    Settings window imports neither the character sheet nor the GM window.
    """
    app = QApplication.instance()
    if app is None:
        return []
    return [w for w in app.topLevelWidgets() if callable(getattr(w, "sync_dice_layout", None))]
