"""The bar to switch between the screens, with the key for each one."""

from __future__ import annotations

from collections.abc import Sequence

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtGui import QKeySequence
from PyQt6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QWidget

from sb.ui.theme import Colour

STYLE = f"""
QWidget#navigation {{ background: {Colour.BACKGROUND}; }}
QPushButton {{
    background: {Colour.CARD}; color: {Colour.TEXT}; border: none; border-radius: 10px;
    font: bold 22px "Helvetica Neue"; padding: 14px;
}}
QPushButton:hover {{ background: {Colour.TRACK}; }}
QPushButton:checked {{ background: {Colour.SELECTED}; }}
"""


KEY_LINE_STYLE = f'color: {Colour.DIM}; font: 500 22px "Helvetica Neue"; padding: 4px 0 10px 0;'


class KeyLine(QLabel):
    """The keys of the current screen, at its lower edge"""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setStyleSheet(KEY_LINE_STYLE)
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)

    def show_keys(self, *keys: str) -> None:
        """Hidden without keys, for a screen that shows its own"""
        self.setText("      ".join(keys))
        self.setVisible(bool(keys))


def full_screen_key() -> str:
    return QKeySequence(QKeySequence.StandardKey.FullScreen).toString(QKeySequence.SequenceFormat.NativeText)


class NavigationBar(QWidget):
    """Buttons do not take the focus, so that all keys keep working on the screen below"""

    selected = pyqtSignal(int)

    def __init__(self, names: Sequence[str], parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("navigation")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self.setStyleSheet(STYLE)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(16, 12, 16, 4)
        layout.setSpacing(12)
        self.buttons = [self._add_button(index, name) for index, name in enumerate(names)]

    def show_selected(self, index: int) -> None:
        for number, button in enumerate(self.buttons):
            button.setChecked(number == index)

    def _add_button(self, index: int, name: str) -> QPushButton:
        button = QPushButton(f"{index + 1}   {name}")
        button.setCheckable(True)
        button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        button.clicked.connect(lambda: self.selected.emit(index))
        self.layout().addWidget(button)
        return button
