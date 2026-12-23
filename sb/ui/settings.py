"""The settings of the app, and the dialog to change them. The old app's settings are only ever read."""

from __future__ import annotations

from ipaddress import AddressValueError, IPv4Address
from pathlib import Path

from PyQt6.QtCore import QSettings
from PyQt6.QtWidgets import QCheckBox, QDialog, QDialogButtonBox, QFormLayout, QLabel, QLineEdit, QWidget

ORGANISATION = "pitstop.profittlich.com"
OLD_APPLICATION = "GT7 SpeedBoard"
APPLICATION = "GT7 SpeedBoard Drive"
SETTINGS_FILE = "settings.ini"

IP, SAVES_LAPS, HAS_INSTRUCTIONS, HAS_ENGINEER = "ip", "savesLaps", "hasInstructions", "hasEngineer"
INVALID_IP = "This is not an address like 192.168.1.20. The PS5 shows it under Settings, Network, Connection Status."


class AppSettings:
    def __init__(self, store: QSettings, old_store: QSettings | None = None) -> None:
        self._store = store
        if old_store is not None and not store.contains(IP) and old_store.value(IP):
            self.ip = old_store.value(IP)

    @property
    def ip(self) -> str:
        return self._store.value(IP, "")

    @ip.setter
    def ip(self, ip: str) -> None:
        self._store.setValue(IP, ip)

    @property
    def saves_laps(self) -> bool:
        return self._store.value(SAVES_LAPS, True, type=bool)

    @saves_laps.setter
    def saves_laps(self, is_on: bool) -> None:
        self._store.setValue(SAVES_LAPS, is_on)

    @property
    def has_instructions(self) -> bool:
        return self._store.value(HAS_INSTRUCTIONS, True, type=bool)

    @has_instructions.setter
    def has_instructions(self, is_on: bool) -> None:
        self._store.setValue(HAS_INSTRUCTIONS, is_on)

    @property
    def has_engineer(self) -> bool:
        return self._store.value(HAS_ENGINEER, True, type=bool)

    @has_engineer.setter
    def has_engineer(self, is_on: bool) -> None:
        self._store.setValue(HAS_ENGINEER, is_on)


def open_settings(directory: Path | None = None) -> AppSettings:
    """With a directory everything stays inside it, and the old app is not asked for anything"""
    if directory is not None:
        return AppSettings(QSettings(str(directory / SETTINGS_FILE), QSettings.Format.IniFormat))
    return AppSettings(QSettings(ORGANISATION, APPLICATION), QSettings(ORGANISATION, OLD_APPLICATION))


class SettingsDialog(QDialog):
    def __init__(self, settings: AppSettings, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Settings")
        self._settings = settings
        self.ip = QLineEdit(settings.ip)
        self.ip.setPlaceholderText("192.168.1.20")
        self.saves_laps = QCheckBox("Save every valid lap")
        self.saves_laps.setChecked(settings.saves_laps)
        self.has_instructions = QCheckBox("Show driving instructions: tips, countdown and braking points")
        self.has_instructions.setChecked(settings.has_instructions)
        self.has_engineer = QCheckBox("Engineer speaks: corner tips, fuel, pit stops and lap times")
        self.has_engineer.setChecked(settings.has_engineer)
        self.problem = QLabel()
        self.problem.setWordWrap(True)
        self.problem.hide()

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout = QFormLayout(self)
        layout.addRow("PlayStation address", self.ip)
        for widget in (self.problem, self.saves_laps, self.has_instructions, self.has_engineer, buttons):
            layout.addRow(widget)

    def accept(self) -> None:
        ip = self.ip.text().strip()
        if ip and not _is_address(ip):
            self.problem.setText(INVALID_IP)
            self.problem.show()
            return
        self._settings.ip = ip
        self._settings.saves_laps = self.saves_laps.isChecked()
        self._settings.has_instructions = self.has_instructions.isChecked()
        self._settings.has_engineer = self.has_engineer.isChecked()
        super().accept()


def _is_address(text: str) -> bool:
    try:
        IPv4Address(text)
    except AddressValueError:
        return False
    return True
