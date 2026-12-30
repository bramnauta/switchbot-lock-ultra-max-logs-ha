"""The button that reads the log of the lock."""

from __future__ import annotations

from homeassistant.components.button import ButtonEntity
from homeassistant.const import CONF_ADDRESS
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.device_registry import CONNECTION_BLUETOOTH, DeviceInfo
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import LockLogsConfigEntry
from .const import DOMAIN

PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant, entry: LockLogsConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    """Add the button."""
    async_add_entities([ReadLogButton(entry)])


class ReadLogButton(ButtonEntity):
    """Reads what is new in the log. What it finds comes as an event."""

    _attr_has_entity_name = True
    _attr_translation_key = "read_log"

    def __init__(self, entry: LockLogsConfigEntry) -> None:
        self._reader = entry.runtime_data
        address = entry.data[CONF_ADDRESS].upper()
        self._attr_unique_id = f"{address}_read_log"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, address)},
            connections={(CONNECTION_BLUETOOTH, address)},
            name=entry.title,
            manufacturer="SwitchBot",
            model="Lock Ultra Max",
        )

    async def async_press(self) -> None:
        """Read, and say so when that did not work."""
        if await self._reader.read() is not None:
            raise HomeAssistantError(translation_domain=DOMAIN, translation_key="read_failed")
