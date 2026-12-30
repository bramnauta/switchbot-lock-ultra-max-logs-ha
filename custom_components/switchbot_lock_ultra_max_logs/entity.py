"""What the entities have in common."""

from __future__ import annotations

from homeassistant.const import CONF_ADDRESS
from homeassistant.helpers.device_registry import CONNECTION_BLUETOOTH, DeviceInfo
from homeassistant.helpers.entity import Entity

from . import LockLogsConfigEntry
from .const import DOMAIN


class LockLogsEntity(Entity):
    """An entity of the lock."""

    _attr_has_entity_name = True

    def __init__(self, entry: LockLogsConfigEntry, key: str) -> None:
        self._reader = entry.runtime_data
        address = entry.data[CONF_ADDRESS].upper()
        self._attr_translation_key = key
        self._attr_unique_id = f"{address}_{key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, address)},
            connections={(CONNECTION_BLUETOOTH, address)},
            name=entry.title,
            manufacturer="SwitchBot",
            model="Lock Ultra Max",
        )
