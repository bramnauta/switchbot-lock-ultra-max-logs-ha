"""When the door was last opened at the keypad, and how, as far as the log has been read."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import LockLogsConfigEntry
from .entity import LockLogsEntity

PARALLEL_UPDATES = 0

ATTRIBUTES = ("person", "name", "kind", "credential")


async def async_setup_entry(
    hass: HomeAssistant, entry: LockLogsConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    """Add the sensor."""
    async_add_entities([LastOpeningSensor(entry, "last_opening")])


class LastOpeningSensor(LockLogsEntity, SensorEntity):
    """The last opening, with the ones before it as an attribute."""

    _attr_device_class = SensorDeviceClass.TIMESTAMP
    _attr_should_poll = False
    # Each state would hold the whole list again.
    _unrecorded_attributes = frozenset({"openings"})

    async def async_added_to_hass(self) -> None:
        """Listen."""
        await super().async_added_to_hass()
        self.async_on_remove(self._reader.async_listen(self.async_write_ha_state))

    @property
    def native_value(self) -> datetime | None:
        """When the door was last opened."""
        return _time_of(last[0]) if (last := self._reader.last_openings) else None

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        """Who did that and how, and the openings before it."""
        openings = [
            {"time": _time_of(o).isoformat(), **{key: o[key] for key in ATTRIBUTES}}
            for o in self._reader.last_openings
        ]

        if not openings:
            return None

        return {key: openings[0][key] for key in ATTRIBUTES} | {"openings": openings}


def _time_of(opening: dict[str, Any]) -> datetime:
    return datetime.fromtimestamp(opening["timestamp"], UTC)
