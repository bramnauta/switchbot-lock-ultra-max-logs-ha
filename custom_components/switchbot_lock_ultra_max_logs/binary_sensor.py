"""Whether this integration is connected with the lock, to compare with trouble at the keypad."""

from __future__ import annotations

from homeassistant.components.binary_sensor import BinarySensorDeviceClass, BinarySensorEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import LockLogsConfigEntry
from .entity import LockLogsEntity

PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant, entry: LockLogsConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    """Add the sensor."""
    async_add_entities([ConnectedSensor(entry, "bluetooth")])


class ConnectedSensor(LockLogsEntity, BinarySensorEntity):
    """On from the first attempt to connect until the connection is gone. Other integrations are not seen here."""

    _attr_device_class = BinarySensorDeviceClass.CONNECTIVITY
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_should_poll = False

    async def async_added_to_hass(self) -> None:
        """Listen."""
        await super().async_added_to_hass()
        self.async_on_remove(self._reader.async_listen(self.async_write_ha_state))

    @property
    def is_on(self) -> bool:
        """Whether there is a connection."""
        return self._reader.connected
