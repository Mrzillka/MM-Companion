"""The Settings window and its Themes page.

House style for a window test: a module-scoped ``QApplication``, a workspace
pointed at ``tmp_path``, and private attributes read directly.
"""

from __future__ import annotations

import pytest
from PySide6.QtWidgets import QApplication, QInputDialog, QMessageBox, QScrollArea

from mm_companion.core import storage
from mm_companion.ui import theme
from mm_companion.ui.settings import SettingsWindow
from mm_companion.ui.settings import window as window_module
from mm_companion.ui.settings.theme_page import ThemePage
from mm_companion.ui.theme import loader


@pytest.fixture(autouse=True)
def isolated_workspace(tmp_path, monkeypatch, qapp):
    monkeypatch.setenv(storage.HOME_ENV_VAR, str(tmp_path))
    theme.reset()
    yield tmp_path
    theme.reset()
    theme.apply(qapp)


@pytest.fixture(autouse=True)
def restarts(monkeypatch) -> list[int]:
    """Count relaunch offers accepted instead of relaunching.

    ``closeEvent`` offers one whenever the look changed, and a test that answers
    every ``QMessageBox.question`` with Yes accepts it — which would spawn a real
    MM-Companion process, once per test, in the background.
    """
    accepted: list[int] = []
    monkeypatch.setattr(window_module, "restart_app", lambda: accepted.append(1))
    return accepted


@pytest.fixture
def window(qapp):
    return SettingsWindow()


@pytest.fixture
def page(window) -> ThemePage:
    """The Themes page, found by type — it is no longer the first one."""
    return next(p for p in window._pages if isinstance(p, ThemePage))


def say(monkeypatch, answer: QMessageBox.StandardButton) -> None:
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: answer)


def pick(page: ThemePage, theme_id: str) -> None:
    page._picker.setCurrentIndex(page._picker.findData(theme_id))


def custom_theme(page: ThemePage, name: str = "Mine") -> str:
    """Duplicate whatever is selected under *name*, and return the new id."""
    from mm_companion.ui.settings import theme_page as module

    original = module.QInputDialog.getText
    module.QInputDialog.getText = staticmethod(lambda *a, **k: (name, True))
    try:
        page._duplicate()
    finally:
        module.QInputDialog.getText = original
    return page._picker.currentData()


# -- the window -----------------------------------------------------------------


def test_the_nav_lists_the_pages_and_drives_the_stack(window) -> None:
    labels = [window._nav.item(i).text() for i in range(window._nav.count())]

    assert labels == ["General", "Themes", "GM Mode"]
    assert window._stack.currentWidget() is window._pages[0]


def test_a_caller_can_say_which_page_to_open_on(qapp) -> None:
    """The GM window opens its own page, not the one the sheet cares about."""
    window = SettingsWindow(page="GM Mode")

    assert window._stack.currentWidget().title == "GM Mode"


def test_settings_can_scroll_on_a_short_screen_without_losing_apply(window, qapp):
    window.resize(720, 400)
    window.show()
    qapp.processEvents()
    assert window.width() <= 720 and window.height() <= 400
    assert window._apply_button.visibleRegion().boundingRect() == window._apply_button.rect()
    area = window.findChild(QScrollArea, "settingsPages")
    assert area.verticalScrollBar().maximum() > 0
    area.verticalScrollBar().setValue(area.verticalScrollBar().maximum())
    window._nav.setCurrentRow(1)
    assert area.verticalScrollBar().value() == 0


@pytest.mark.parametrize("close", [True, False])
def test_a_refused_save_keeps_the_page_and_its_error_visible(window, monkeypatch, close):
    page = window._pages[-1]
    monkeypatch.setattr(page, "is_dirty", lambda: True)
    monkeypatch.setattr(page, "save", lambda: None)
    monkeypatch.setattr(window, "_prompt_save", lambda _: True)
    window.show()
    if close:
        window.close()
    else:
        window._ok()
    assert window.isVisible()
    assert window._stack.currentWidget() is page
    assert window._dirty_timer.isActive()
    window._cancel()


def test_an_unknown_page_name_falls_back_to_the_first(qapp) -> None:
    window = SettingsWindow(page="Nonexistent")

    assert window._stack.currentWidget() is window._pages[0]


def test_closing_takes_a_preview_back_down(window, page, qapp, monkeypatch) -> None:
    """A draft that outlived its window would dress the app until it restarted."""
    say(monkeypatch, QMessageBox.StandardButton.No)
    theme_id = custom_theme(page)
    page._editor._set_color("accent", "#010203")
    page._preview_now()
    assert theme.color("accent") == "#010203"

    window.close()

    assert theme.preview_theme() is None
    assert theme.available_themes()[theme_id].colors["accent"] != "#010203"


def test_closing_dirty_can_save_on_the_way_out(window, page, monkeypatch, qapp) -> None:
    say(monkeypatch, QMessageBox.StandardButton.Yes)
    theme_id = custom_theme(page)
    page._editor._set_color("accent", "#010203")
    assert page.is_dirty()

    window.close()

    theme.reset()
    assert theme.available_themes()[theme_id].colors["accent"] == "#010203"


def test_a_changed_look_offers_a_relaunch_on_close(window, page, monkeypatch, restarts) -> None:
    """The stylesheet re-dresses at once; a card's constructor-built border does not."""
    say(monkeypatch, QMessageBox.StandardButton.Yes)
    pick(page, "slate-dark")

    window.close()
    QApplication.instance().processEvents()  # the offer is deferred past closeEvent

    assert restarts == [1]


def test_an_untouched_window_offers_nothing_on_close(window, monkeypatch, restarts) -> None:
    say(monkeypatch, QMessageBox.StandardButton.Yes)

    window.close()
    QApplication.instance().processEvents()

    assert restarts == []


def test_one_bar_saves_every_page(window, page, monkeypatch) -> None:
    """OK / Cancel / Apply act on every page; the pages have no Save of their own."""
    from PySide6.QtWidgets import QPushButton

    assert not any(b.text() == "Save" for b in window.findChildren(QPushButton))
    assert not window._apply_button.isEnabled()

    custom_theme(page)
    page._editor._set_color("accent", "#010203")
    window._refresh_apply()
    assert window._apply_button.isEnabled()

    assert window.apply()
    assert not page.is_dirty()
    assert not window._apply_button.isEnabled()


def test_ok_keeps_the_edits_and_closes_without_asking(window, page, monkeypatch) -> None:
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: pytest.fail("asked"))
    window.show()
    monkeypatch.setattr(window, "_prompt_restart", lambda: False)
    theme_id = custom_theme(page)
    page._editor._set_color("accent", "#010203")

    window._ok()

    assert not window.isVisible()
    theme.reset()
    assert theme.available_themes()[theme_id].colors["accent"] == "#010203"


def test_cancel_throws_the_edits_away_without_asking(window, page, monkeypatch) -> None:
    monkeypatch.setattr(window, "_prompt_save", lambda _page: pytest.fail("asked"))
    monkeypatch.setattr(window, "_prompt_restart", lambda: False)
    window.show()
    theme_id = custom_theme(page)
    page._editor._set_color("accent", "#010203")

    window._cancel()

    assert not window.isVisible()
    theme.reset()
    assert theme.available_themes()[theme_id].colors["accent"] != "#010203"


# -- picking a preset -----------------------------------------------------------


def test_every_preset_is_listed_with_the_active_one_shown(page) -> None:
    listed = {page._picker.itemData(i) for i in range(page._picker.count())}

    assert {"classic", "slate-dark", "parchment-light"} <= listed
    assert page._picker.currentData() == "classic"
    assert "built-in" in page._picker.currentText()


def test_picking_a_preset_persists_it_at_once(page) -> None:
    """The old Theme menu saved on click; losing that would cost two more."""
    pick(page, "slate-dark")

    assert storage.load_settings()["theme"] == "slate-dark"
    assert theme.color("accent") == "#5b9ee0"


def test_declining_to_discard_keeps_the_actual_draft(page, monkeypatch):
    theme_id = custom_theme(page)
    page._editor._set_color("accent", "#010203")
    page._preview_now()
    say(monkeypatch, QMessageBox.StandardButton.No)
    pick(page, "slate-dark")

    assert page._picker.currentData() == theme_id
    assert page.is_dirty()
    assert page._editor.draft().colors["accent"] == theme.color("accent") == "#010203"
    assert page._revert_button.isEnabled()


def test_applying_before_the_preview_timer_fires_cancels_the_preview(page):
    custom_theme(page)
    page._editor._set_color("accent", "#010203")
    assert page._preview_timer.isActive()
    page.save()
    assert not page._preview_timer.isActive()
    assert theme.preview_theme() is None


def test_the_filter_box_narrows_the_form(page) -> None:
    """Sixty-odd rows is a long scroll; the box above them is how you skip it."""
    page._filter_field.setText("accent")

    assert page._editor._filter == "accent"
    assert page._scroll.verticalScrollBar().value() == 0


def test_a_bundled_preset_is_shown_but_not_edited(page) -> None:
    assert page._name_field.isReadOnly()
    assert not page._delete_button.isEnabled()
    assert "cannot be edited" in page._banner.text()


# -- duplicating ----------------------------------------------------------------


def test_duplicating_writes_a_file_and_selects_it(page, isolated_workspace) -> None:
    theme_id = custom_theme(page, "My Theme")

    assert theme_id == "my-theme"
    assert (isolated_workspace / "themes" / "my-theme.json").is_file()
    assert page._picker.currentData() == "my-theme"
    assert storage.load_settings()["theme"] == "my-theme"


def test_a_duplicate_is_editable(page) -> None:
    custom_theme(page)

    assert not page._name_field.isReadOnly()
    assert page._delete_button.isEnabled()
    assert page._delete_button.text() == "Delete"


def test_duplicating_a_built_in_never_shadows_it(page) -> None:
    """Otherwise a copy called "Classic" would replace the built-in preset."""
    assert custom_theme(page, "Classic") == "classic-2"


# -- editing --------------------------------------------------------------------


def test_an_edit_previews_without_writing_anything(page) -> None:
    theme_id = custom_theme(page)
    saved = loader.workspace_theme_path(theme_id).read_text(encoding="utf-8")

    page._editor._set_color("accent", "#010203")
    page._preview_now()

    assert theme.color("accent") == "#010203"
    assert page.is_dirty()
    assert loader.workspace_theme_path(theme_id).read_text(encoding="utf-8") == saved


def test_saving_writes_the_draft_and_activates_it(page) -> None:
    theme_id = custom_theme(page)
    page._editor._set_color("accent", "#010203")

    page.save()

    theme.reset()
    assert theme.available_themes()[theme_id].colors["accent"] == "#010203"
    assert not page.is_dirty()


def test_reverting_throws_the_draft_away(page) -> None:
    custom_theme(page)
    page._editor._set_color("accent", "#010203")
    page._preview_now()

    page._revert()

    assert not page.is_dirty()
    assert theme.preview_theme() is None
    assert theme.color("accent") == "#4488cf"


def test_renaming_reaches_the_saved_file(page) -> None:
    theme_id = custom_theme(page)
    page._name_field.setText("Renamed")

    page._rename()
    page.save()

    theme.reset()
    assert theme.available_themes()[theme_id].name == "Renamed"


def test_a_draft_that_cannot_be_applied_is_reported_not_raised(page) -> None:
    """A styled theme with no surfaces would raise inside the stylesheet builder."""
    from dataclasses import replace

    custom_theme(page)
    broken = replace(
        page._editor.draft(), chrome=replace(page._editor.draft().chrome, mode="styled")
    )
    page._editor.load(broken)

    page._preview_now()

    assert "Could not apply" in page._status.text()
    assert theme.preview_theme() is not broken


def test_flipping_to_styled_borrows_surfaces_from_a_shipped_preset(page, monkeypatch) -> None:
    custom_theme(page)
    monkeypatch.setattr(QInputDialog, "getItem", lambda *a, **k: ("Slate Dark", True))

    page._offer_styled_surfaces()

    draft = page._editor.draft()
    assert draft.chrome.mode == "styled"
    assert theme.is_literal_color(draft.colors["surface.window"])
    assert draft.colors["text.muted"] == theme.available_themes()["slate-dark"].colors["text.muted"]
    assert draft.colors["accent"] == "#4488cf"  # its own accent, not Slate Dark's


# -- deleting -------------------------------------------------------------------


def test_deleting_a_custom_theme_falls_back_to_the_default(page, monkeypatch) -> None:
    theme_id = custom_theme(page)
    say(monkeypatch, QMessageBox.StandardButton.Yes)

    page._delete()

    assert not loader.workspace_theme_path(theme_id).exists()
    assert theme.active_theme().id == "classic"


def test_a_cancelled_delete_keeps_the_theme(page, monkeypatch) -> None:
    theme_id = custom_theme(page)
    say(monkeypatch, QMessageBox.StandardButton.No)

    page._delete()

    assert loader.workspace_theme_path(theme_id).is_file()


def test_a_theme_shadowing_a_built_in_offers_to_revert(page, monkeypatch) -> None:
    from dataclasses import replace

    loader.save_workspace_theme(replace(theme.available_themes()["classic"], name="My Classic"))
    theme.reset()
    page._reload_presets(select="classic")

    assert page._delete_button.text() == "Revert to built-in"
    assert "built-in one back" in page._banner.text()

    say(monkeypatch, QMessageBox.StandardButton.Yes)
    page._delete()

    assert theme.available_themes()["classic"].name == "Classic"


def test_page_picker_keeps_the_page_and_draft_without_a_horizontal_bar(window, qapp):
    from PySide6.QtWidgets import QScrollArea

    window.show()
    window._nav.setCurrentRow(0)
    general = window._pages[0]
    general._modifier_split.toggle()
    scroll = window.findChild(QScrollArea, "settingsPages")
    for width in (768, 520, 1024):
        window.resize(width, 560)
        qapp.processEvents()
        assert window._picker.isVisible() == (width < 800)
        for i in range(len(window._pages)):
            window._picker.setCurrentIndex(i)
            qapp.processEvents()
            assert window._stack.currentIndex() == i
            assert scroll.horizontalScrollBar().maximum() == 0
    assert general.is_dirty()
    general.discard()
