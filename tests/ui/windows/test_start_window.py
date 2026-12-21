"""The start window should list saved characters and lay out its buttons."""

from __future__ import annotations

import pytest
from PySide6.QtWidgets import QApplication, QLabel, QMessageBox, QPushButton

from mm_companion.core import library
from mm_companion.core.character import Character
from mm_companion.core.data_loader import load_game_data
from mm_companion.core.library import CharacterSummary, list_saved_characters
from mm_companion.ui.main_window import MainWindow
from mm_companion.ui.start_window import CharacterCard, StartWindow


def test_list_saved_characters_is_empty_when_none_saved() -> None:
    assert list_saved_characters() == []


def test_opening_a_corrupt_character_keeps_the_launcher(qapp, tmp_path, monkeypatch):
    path = tmp_path / "broken.json"
    path.write_text("null", encoding="utf-8")
    window = StartWindow()
    warnings = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *args: warnings.append(args))

    window._open_character(path)

    assert not window._child_windows
    assert warnings and "JSON object" in warnings[0][-1]


def test_start_window_shows_the_action_buttons(qapp: QApplication) -> None:
    window = StartWindow()
    labels = {b.text() for b in window.findChildren(QPushButton) if not b.isHidden()}
    assert labels == {
        "Create New Character",
        "Open from File…",
        "Open GM Mode",
        "Join Session",
        "Manage Mods",
        "Settings",
        "Exit",
    }


def test_empty_store_shows_the_empty_state(qapp: QApplication) -> None:
    window = StartWindow()
    assert window._library_stack.currentWidget() is window._empty_state
    assert window._cards_flow.count() == 0


def test_the_empty_state_offers_to_create_a_character(qapp: QApplication) -> None:
    window = StartWindow()
    (button,) = [b for b in window.findChildren(QPushButton) if b.text().startswith("Create")]
    button.click()
    try:
        assert len(window._child_windows) == 1
        assert window._child_windows[0]._lock_action.isChecked() is False
    finally:
        for child in list(window._child_windows):
            child.close()


def test_a_sheet_opened_from_a_sheet_keeps_the_launcher_hidden(qapp: QApplication) -> None:
    """File ▸ New from a sheet is tracked like one the launcher opened: closing the
    first sheet leaves the launcher hidden while the second is still up."""
    window = StartWindow()
    window.show()
    window._create_new_character()
    first = window._child_windows[0]
    first.show()
    first._new()
    assert len(window._child_windows) == 2
    second = window._child_windows[1]
    second.show()

    first.close()
    assert window.isHidden()

    second.close()
    assert not window.isHidden()


def test_create_new_character_opens_an_unlocked_sheet(qapp: QApplication) -> None:
    window = StartWindow()
    window._create_new_character()

    assert len(window._child_windows) == 1
    sheet_window = window._child_windows[0]
    assert isinstance(sheet_window, MainWindow)
    assert sheet_window._lock_action.isChecked() is False


def test_launcher_hides_while_the_sheet_is_open_and_returns_on_close(
    qapp: QApplication,
) -> None:
    window = StartWindow()
    window.show()
    assert not window.isHidden()

    window._create_new_character()
    assert window.isHidden()  # hidden behind the sheet

    window._child_windows[0].close()
    assert not window.isHidden()  # the launcher is back
    assert window._child_windows == []


def test_character_card_renders_name_and_power_level(qapp: QApplication) -> None:
    card = CharacterCard(CharacterSummary(name="Ronin", power_level=8))
    texts = {label.text() for label in card.findChildren(QLabel)}
    assert "Ronin" in texts
    assert "PL 8" in texts


def _save_one(name: str) -> None:
    char = Character.new_default(load_game_data())
    char.profile["hero_name"] = name
    library.save_character(char)


def test_saved_characters_appear_as_cards(qapp: QApplication) -> None:
    _save_one("Ronin")
    window = StartWindow()

    cards = [window._cards_flow.itemAt(i).widget() for i in range(window._cards_flow.count())]
    assert [c._summary.name for c in cards] == ["Ronin"]


def test_deleting_a_card_removes_the_file_and_refreshes(
    qapp: QApplication, monkeypatch: pytest.MonkeyPatch
) -> None:
    _save_one("Doomed")
    window = StartWindow()
    card = window._cards_flow.itemAt(0).widget()
    path = card._summary.path
    assert path is not None and path.is_file()

    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.Yes)
    card.deleteRequested.emit(card._summary)

    assert not path.exists()
    assert window._cards_flow.count() == 0
    assert window._library_stack.currentWidget() is window._empty_state


def test_declining_the_delete_prompt_keeps_the_file(
    qapp: QApplication, monkeypatch: pytest.MonkeyPatch
) -> None:
    _save_one("Survivor")
    window = StartWindow()
    card = window._cards_flow.itemAt(0).widget()
    path = card._summary.path

    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.No)
    card.deleteRequested.emit(card._summary)

    assert path is not None and path.is_file()


def test_a_library_of_many_characters_wraps_and_scrolls(qapp: QApplication) -> None:
    """Every saved character has to be reachable, not just the first row.

    The flow reports no height-for-width, so a bare host would be sized by its
    one-row hint: the rows below it are painted past the viewport with no scroll bar
    to reach them. The ``FlowContainer`` host pins the wrapped height instead.
    """
    for index in range(12):
        _save_one(f"Hero {index}")
    window = StartWindow()
    window.resize(900, 500)
    window.show()
    qapp.processEvents()

    container = window._cards_container
    wrapped = window._cards_flow.heightForWidth(container.width())
    assert wrapped > window._library.viewport().height(), "expected the library to overflow"
    assert container.height() >= wrapped
    assert window._library.verticalScrollBar().maximum() > 0
    window.close()


def test_the_library_survives_a_round_trip_through_the_empty_state(
    qapp: QApplication, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Delete your last character, then make another one.

    ``QScrollArea.setWidget`` deletes the widget it was holding, so swapping the card
    grid out for the empty state used to destroy the grid — and the next refresh
    reached for a freed ``FlowLayout``. Both survive being put away now.
    """
    import shiboken6

    _save_one("Doomed")
    window = StartWindow()
    card = window._cards_flow.itemAt(0).widget()

    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.Yes)
    card.deleteRequested.emit(card._summary)
    assert window._library_stack.currentWidget() is window._empty_state
    # Both halves outlive the swap — the wrappers alone are not proof, since the
    # flow's own count() is a Python override that answers from a freed object.
    assert shiboken6.Shiboken.isValid(window._cards_container)
    assert shiboken6.Shiboken.isValid(window._cards_flow)

    _save_one("Kestrel")
    window._populate_cards()  # what the sheet's saved/closed signals drive
    assert window._library_stack.currentWidget() is window._cards_container
    cards = [window._cards_flow.itemAt(i).widget() for i in range(window._cards_flow.count())]
    assert [c._summary.name for c in cards] == ["Kestrel"]
    assert shiboken6.Shiboken.isValid(window._empty_state)
    window.close()


def test_launcher_searches_both_names_and_opens_from_compact_list(qapp, monkeypatch):
    hero = Character.new_default(load_game_data())
    hero.profile.update(hero_name="Speedster", character_name="Ari Wolfe")
    library.save_character(hero)
    window = StartWindow()
    opened = []
    monkeypatch.setattr(window, "_open_summary", opened.append)
    window._view_mode.setCurrentIndex(1)
    window._order.setCurrentIndex(1)
    window._search.setText("ari speed")
    assert window._list.count() == 1
    window._search.returnPressed.emit()
    assert opened[0].name == "Speedster"
    window._search.setText("nobody")
    window._search.returnPressed.emit()
    assert len(opened) == 1 and window._list.count() == 0
