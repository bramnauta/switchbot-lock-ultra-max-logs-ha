"""When the door was last opened at the keypad, and how, as far as the log has been read."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.restore_state import RestoreEntity

from . import LockLogsConfigEntry
from .entity import LockLogsEntity
from .log import merged

PARALLEL_UPDATES = 0

MOST_OPENINGS = 20


async def async_setup_entry(
    hass: HomeAssistant, entry: LockLogsConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    """Add the sensor."""
    async_add_entities([LastOpeningSensor(entry, "last_opening")])


class LastOpeningSensor(LockLogsEntity, RestoreEntity, SensorEntity):
    """The last opening, with the ones before it as an attribute."""

    _attr_device_class = SensorDeviceClass.TIMESTAMP
    _attr_should_poll = False
    # Each state would hold the whole list again.
    _unrecorded_attributes = frozenset({"openings"})

    _openings: list[dict[str, Any]] = []

    async def async_added_to_hass(self) -> None:
        """Take up what was known before the restart, and listen."""
        await super().async_added_to_hass()

        if (last := await self.async_get_last_state()) is not None:
            self._openings = [
                {"timestamp": int(datetime.fromisoformat(o["time"]).timestamp()), "kind": o["kind"], "credential": o["credential"]}
                for o in last.attributes.get("openings", [])
            ]

        self.async_on_remove(self._reader.async_listen(self._read))

    @callback
    def _read(self, openings: list[dict[str, Any]]) -> None:
        self._openings = merged(self._openings, openings, MOST_OPENINGS)
        self.async_write_ha_state()

    @property
    def native_value(self) -> datetime | None:
        """When the door was last opened."""
        return _time_of(self._openings[0]) if self._openings else None

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        """How that was done, and the openings before it."""
        if not self._openings:
            return None

        return {
            "kind": self._openings[0]["kind"],
            "credential": self._openings[0]["credential"],
            "openings": [
                {"time": _time_of(o).isoformat(), "kind": o["kind"], "credential": o["credential"]} for o in self._openings
            ],
        }


def _time_of(opening: dict[str, Any]) -> datetime:
    return datetime.fromtimestamp(opening["timestamp"], UTC)
