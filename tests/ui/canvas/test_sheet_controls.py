"""Narrow controls must still expose the same actions and values."""

import pytest
from PySide6.QtCore import Qt
from PySide6.QtGui import QPixmap
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QWidget

from mm_companion.core.character import Character
from mm_companion.core.data_loader import load_game_data
from mm_companion.core.powers import Power, PowerEffectInstance
from mm_companion.ui.character_sheet import CharacterSheet
from mm_companion.ui.frameless import fit_opening_window
from mm_companion.ui.sections.abilities import AbilitiesSection
from mm_companion.ui.sections.resistances import ResistancesSection
from mm_companion.ui.sections.stat_table import COL_ABBR, COL_NAME, COL_RANK, COL_TOTAL
from mm_companion.ui.sections.system_info import SystemInfoSection


def _settle():
    for _ in range(8):
        QApplication.processEvents()


@pytest.fixture
def sheet(qapp):
    window = CharacterSheet(load_game_data())
    window.resize(1150, 720)
    window.show()
    _settle()
    yield window
    window.close()
    window.deleteLater()


def test_fitting_is_only_on_open_and_leaves_maximized_geometry_alone(qapp):
    window = QWidget()
    work = window.screen().availableGeometry()
    window.resize(work.size() * 2)
    window.show()
    fit_opening_window(window)
    _settle()
    assert work.contains(window.frameGeometry())
    window.move(work.right(), work.bottom())
    moved = window.pos()
    fit_opening_window(window)
    assert window.pos() == moved
    window.close()
    maximized = QWidget()
    maximized.resize(610, 415)
    maximized.showMaximized()
    _settle()
    original = maximized.normalGeometry()
    fit_opening_window(maximized)
    assert maximized.isMaximized() and maximized.normalGeometry() == original
    maximized.close()


def test_portrait_actions_survive_float_dock_and_lock(sheet, tmp_path, monkeypatch):
    from PySide6.QtWidgets import QFileDialog

    portrait = sheet.character_image
    sheet.canvas.set_small_screen(True)
    assert portrait._image_label.isHidden()
    sheet.float_block("character_image")
    _settle()
    picture = tmp_path / "portrait.png"
    pixmap = QPixmap(72, 94)
    pixmap.fill(Qt.GlobalColor.blue)
    assert pixmap.save(str(picture))
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *a: (str(picture), ""))
    menu = portrait._load_button.menu()
    menu.aboutToShow.emit()
    assert not menu.actions()[1].isEnabled()
    menu.actions()[0].trigger()
    assert sheet.character.image_path == str(picture)
    assert not portrait._image_label.isHidden()
    sheet.canvas.dock_block_back("character_image")
    _settle()
    sheet.set_locked(True)
    assert portrait._load_button.isHidden()
    sheet.set_locked(False)
    menu.aboutToShow.emit()
    menu.actions()[1].trigger()
    assert sheet.character.image_path is None and picture.exists()
    assert portrait._image_label.isHidden()


def test_tab_picker_and_block_actions_are_keyboard_reachable(sheet):
    canvas = sheet.canvas
    canvas.merge_blocks("skills", "advantages")
    _settle()
    group = canvas.group_for("skills")
    group.resize(145, group.height())
    buttons = group._buttons
    assert buttons._more.isVisible()
    assert group._handle.caption.isVisible() and group._bar.isHidden()
    assert not buttons._tabs.icon().isNull()
    QTest.keyClick(buttons._tabs, Qt.Key.Key_Return)
    menu = QApplication.activePopupWidget()
    assert [a.text() for a in menu.actions()] == [sheet.block_frame(k).title for k in group.keys]
    target = 1 - group.active_index()
    menu.actions()[target].trigger()
    menu.close()
    assert group.active_index() == target
    QTest.keyClick(buttons._more, Qt.Key.Key_Return)
    menu = QApplication.activePopupWidget()
    assert "Hide block" in [a.text() for a in menu.actions()]
    menu.close()


def test_pin_float_and_keep_on_top_have_distinct_actions(sheet):
    bar = sheet.block_frame("skills").title_bar
    assert bar._pin_button.accessibleName() == "Pin to sheet"
    assert bar._float_button.accessibleName() == "Float block"
    assert bar._close_button.accessibleName() == "Hide block"
    pin = bar._pin_button.icon().pixmap(16, 16).toImage()
    assert not pin.isNull()
    QTest.keyClick(bar._pin_button, Qt.Key.Key_Return)
    _settle()
    assert bar._pin_button.accessibleName() == "Unpin from sheet"
    sheet.float_block("skills")
    _settle()
    assert bar._pin_button.icon().pixmap(16, 16).toImage() != pin
    assert "on top" in bar._pin_button.accessibleName()
    bar.resize(90, bar.height())
    assert bar._more.isVisible() and bar._close_button.isHidden()


@pytest.mark.parametrize("kind", [AbilitiesSection, ResistancesSection])
def test_stat_details_follow_edits_and_inspection_does_not_roll(qapp, kind):
    data = load_game_data()
    character = Character.new_default(data)
    if kind is AbilitiesSection:
        effect = PowerEffectInstance(
            "enhanced_trait", rank=4, config={"traits": [{"trait": "STR", "ranks": 4}]}
        )
        character.powers.append(Power(name="Might", effects=[effect]))
    section = kind(data, character)
    section.resize(125, 410)
    section.show()
    _settle()
    table = section.table
    rolls = []
    section.rollRequested.connect(rolls.append)
    assert table.isColumnHidden(COL_ABBR)
    table.cellWidget(0, COL_RANK).setValue(3)
    table.setCurrentCell(0, COL_NAME if table.isColumnHidden(COL_TOTAL) else COL_TOTAL)
    table.setFocus(Qt.FocusReason.TabFocusReason)
    QTest.keyClick(table, Qt.Key.Key_Space)
    _settle()
    details = table.row_details(0)
    assert table.item(0, COL_NAME).text() in details and "Rank: 3" in details
    if kind is AbilitiesSection:
        assert "Might" in details and "Total: 7" in details
    assert not rolls
    QTest.keyClick(table, Qt.Key.Key_Return)
    assert len(rolls) == 1
    section.resize(680, 410)
    _settle()
    assert not table.isColumnHidden(COL_ABBR)
    assert table.row_details(0) == details
    section.close()


@pytest.mark.parametrize("width", [180, 240])
def test_system_fields_and_wrapped_pips_stay_in_view(qapp, width):
    data = load_game_data()
    section = SystemInfoSection(data, Character.new_default(data))
    section.set_hero_points(10)
    section.set_pool_current("power_points", 123)
    section.resize(width, 700)
    section.show()
    _settle()
    assert section.width() == width
    assert section._form.wrapped
    pips = section._hero_points._buttons
    assert pips[-1].y() > pips[0].y()
    pips[-1].click()
    assert section._hero_points.value() == 9
    section._power_points.setValue(170)
    assert section._power_points.value() == 170
    for control in (section._power_points, section._speed, *pips):
        assert control.parentWidget().rect().contains(control.geometry())
    first = section._speed.rendered_text()
    section._speed._unit_button.click()
    assert first != section._speed.rendered_text()
    section.close()
