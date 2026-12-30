"""The button that reads the log of the lock."""

from __future__ import annotations

from homeassistant.components.button import ButtonEntity
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import LockLogsConfigEntry
from .const import DOMAIN
from .entity import LockLogsEntity

PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant, entry: LockLogsConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    """Add the button."""
    async_add_entities([ReadLogButton(entry, "read_log")])


class ReadLogButton(LockLogsEntity, ButtonEntity):
    """Reads what is new in the log. What it finds goes to the sensor and comes as an event."""

    async def async_press(self) -> None:
        """Read, and say so when that did not work."""
        if await self._reader.read() is not None:
            raise HomeAssistantError(translation_domain=DOMAIN, translation_key="read_failed")
