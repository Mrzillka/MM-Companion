"""The Portrait block (key ``character_image``): a user-loadable character image.

Split out of the former base-info block so the portrait can be arranged
independently. The image fills the whole block and rescales with it — keeping its
aspect ratio, so a non-square picture letterboxes rather than crops. The chosen
image path is written to the shared :class:`Character` (``save_character`` later
copies it into the workspace and rewrites it to a bare filename); :attr:`edited`
fires on a user change for unsaved-change tracking.
"""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QPixmap, QResizeEvent
from PySide6.QtWidgets import (
    QFileDialog,
    QGroupBox,
    QLabel,
    QMenu,
    QMessageBox,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from mm_companion.core.character import Character
from mm_companion.core.data_loader import GameData
from mm_companion.core.library import resolve_image_path
from mm_companion.ui.sections.titled_section import strip_groupbox_caption

#: The smallest a portrait is worth drawing at. Not a floor on the *block* —
#: nothing is, any more — but the size below which the label stops asking for
#: room and simply takes whatever is left, so the block can be dragged to a
#: sliver and the picture goes with it instead of holding it open.
MIN_IMAGE_SIZE = 48


class ScalingImageLabel(QLabel):
    """A label that scales its source pixmap to fill itself, keeping aspect ratio.

    Holds the original pixmap and re-scales it to the label's current size on every
    resize, so the portrait grows and shrinks with the block. ``Ignored`` size policy
    lets it take whatever space the layout offers without the pixmap's own size
    feeding back into the layout.
    """

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._source = QPixmap()
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        # A hint, not a minimum: an Ignored size policy already lets the layout
        # give this label anything, and a real minimum would climb back out
        # through the block and stop it being dragged narrow.
        self.setMinimumSize(MIN_IMAGE_SIZE, MIN_IMAGE_SIZE)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Ignored)

    def set_source(self, pixmap: QPixmap) -> None:
        """Show a pixmap, scaled to the current size."""
        self._source = pixmap
        self._rescale()

    def clear_source(self, text: str) -> None:
        """Drop any image and show placeholder text instead."""
        self._source = QPixmap()
        self.setText(text)

    def resizeEvent(self, event: QResizeEvent) -> None:  # noqa: N802 - Qt override
        super().resizeEvent(event)
        self._rescale()

    def _rescale(self) -> None:
        if self._source.isNull():
            return
        self.setPixmap(
            self._source.scaled(
                self.size(),
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
        )


class CharacterImageSection(QGroupBox):
    """A character portrait with a load button, backed by the shared :class:`Character`."""

    #: The portrait rescales to whatever room it is given, so it takes the height
    #: rather than sitting at the top of it (see
    #: :meth:`~mm_companion.ui.block_frame.InnerScroll.set_section`).
    fills_height = True

    edited = Signal()

    def __init__(self, data: GameData, character: Character, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        strip_groupbox_caption(self)

        self._loading = True
        self._data = data
        self._character = character
        self._locked = False
        self._small = False

        layout = QVBoxLayout(self)
        self._image_label = ScalingImageLabel()
        self._image_label.clear_source("No image")
        self._image_label.setFrameShape(QLabel.Shape.Box)
        layout.addWidget(self._image_label, stretch=1)

        self._load_button = QPushButton("Image")
        self._load_button.setAccessibleName("Portrait image options")
        self._load_button.setToolTip("Choose or remove the portrait")
        menu = QMenu(self._load_button)
        menu.addAction("Load image…", self._load_image)
        remove = menu.addAction("Remove portrait", self._remove_image)
        remove.setToolTip("Remove the portrait from this character and keep the image file")
        menu.aboutToShow.connect(self._sync_menu)
        self._load_button.setMenu(menu)
        layout.addWidget(self._load_button, alignment=Qt.AlignmentFlag.AlignHCenter)

        # Reflect any image a loaded character already carries.
        self.reseed()
        self._loading = False

    def set_small_screen(self, small: bool) -> None:
        if self._small == small:
            return
        self._small = small
        self._sync_portrait()

    def small_screen_width(self) -> int | None:
        """Give an empty portrait just enough space for its menu in a new pair."""
        if self._character.image_path:
            return None
        button = self._load_button
        extra = button.fontMetrics().horizontalAdvance("Add ") if button.text() == "Image" else 0
        margins = self.layout().contentsMargins()
        return button.sizeHint().width() + extra + margins.left() + margins.right()

    def _sync_portrait(self) -> None:
        empty = not self._character.image_path
        self._load_button.setText("Add image" if self._small and empty else "Image")
        self._image_label.setVisible(not (self._small and empty and not self._locked))

    def _sync_menu(self) -> None:
        # Reparenting a floated block can invalidate a borrowed action wrapper.
        load, remove = self._load_button.menu().actions()
        load.setEnabled(not self._locked)
        remove.setEnabled(bool(self._character.image_path) and not self._locked)

    def _remove_image(self) -> None:
        if self._locked or not self._character.image_path:
            return
        self._character.image_path = None
        self.reseed()
        self.edited.emit()

    def _load_image(self) -> None:
        if self._locked:
            return
        path, _ = QFileDialog.getOpenFileName(
            self,
            "Select character image",
            "",
            "Images (*.png *.jpg *.jpeg *.bmp *.gif *.webp)",
        )
        if path:
            self._set_image(path)

    def _set_image(self, path: str) -> None:
        """Record a newly chosen image on the model and display it (a user edit).

        A file that isn't a readable image is *rejected*: the model keeps the portrait
        it had and the block re-renders it, so the block never shows an empty frame
        while the character still carries (and would re-save) the old picture.
        """
        if not self._show_image(path):
            QMessageBox.warning(
                self,
                "Invalid image",
                f"{path}\n\nThis file could not be read as an image; "
                "the previous portrait was kept.",
            )
            self._show_image(resolve_image_path(self._character.image_path))
            return
        self._character.image_path = path
        self._sync_portrait()
        if not self._loading:
            self.edited.emit()

    def _show_image(self, path: str | None) -> bool:
        """Render *path* in the image label; return whether it was a valid image."""
        pixmap = QPixmap(path) if path else QPixmap()
        if pixmap.isNull():
            self._image_label.clear_source("Invalid image" if path else "No image")
            return False
        self._image_label.set_source(pixmap)
        return True

    def reseed(self) -> None:
        """Show whatever portrait the model now carries (the sheet restored a state).

        No guard needed: :meth:`_show_image` touches neither the model nor a signal,
        and a ``None`` path renders the "No image" placeholder.
        """
        self._show_image(resolve_image_path(self._character.image_path))
        self._sync_portrait()

    def set_locked(self, locked: bool) -> None:
        """Hide the image loader while locked; the portrait stays visible."""
        self._locked = locked
        self._load_button.setVisible(not locked)
        self._sync_portrait()
