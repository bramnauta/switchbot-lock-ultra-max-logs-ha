"""SwitchBot Lock Ultra Max Logs: reads who opened the door from the log in the lock, only when asked.

There are no entities and nothing listens or polls: a connection over Bluetooth keeps the keypad from reaching the lock, so there is
one only during a read. The only commands ever sent are the two that read the log.
"""

from __future__ import annotations

import asyncio
import logging
import time
from typing import Any

import voluptuous as vol
from switchbot import SwitchbotLock, SwitchbotModel

from homeassistant.components import bluetooth
from homeassistant.config_entries import ConfigEntry, ConfigEntryState
from homeassistant.const import CONF_ADDRESS
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.typing import ConfigType

from .const import CONF_ENCRYPTION_KEY, CONF_KEY_ID, DOMAIN, EVENT_READ, SERVICE_READ
from .log import READ_NEXT, SET_CURSOR, LogError, fingerprint_of, record_of, time_of

_LOGGER = logging.getLogger(__name__)

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)

READ_SCHEMA = vol.Schema({
    vol.Required("request_id"): vol.All(cv.string, vol.Length(max=64)),
    vol.Required("since"): vol.All(vol.Coerce(int), vol.Range(min=0, max=0xFFFFFFFF)),
})

# The keypad has to wait for as long as this takes. What was read by then is kept.
READ_SECONDS = 40
CONNECT_SECONDS = 25
DISCONNECT_SECONDS = 8

MAX_RECORDS = 1000


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Register the one action."""
    busy = asyncio.Lock()

    async def read(call: ServiceCall) -> None:
        request_id = call.data["request_id"]

        def tell(status: str, **data: Any) -> None:
            hass.bus.async_fire(EVENT_READ, {"request_id": request_id, "status": status, **data})

        entry = next((e for e in hass.config_entries.async_entries(DOMAIN) if e.state is ConfigEntryState.LOADED), None)

        if entry is None:
            tell("failed", error="not_configured")
            return

        tell("started")

        async with busy:
            try:
                fingerprints, complete = await _read(hass, entry, call.data["since"])
            except LogError as err:
                _LOGGER.warning("Could not read the log of the lock: %s", err)
                tell("failed", error="lock")
            except Exception:  # noqa: BLE001 - Bluetooth fails in many ways, and whoever asked has to hear it.
                _LOGGER.warning("Could not read the log of the lock", exc_info=True)
                tell("failed", error="bluetooth")
            else:
                tell("done", fingerprints=fingerprints, complete=complete)

    hass.services.async_register(DOMAIN, SERVICE_READ, read, schema=READ_SCHEMA)

    return True


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Nothing to start: the lock is left alone until someone asks."""
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Nothing to stop."""
    return True


async def _read(hass: HomeAssistant, entry: ConfigEntry, since: int) -> tuple[list[dict[str, Any]], bool]:
    """The fingerprints since a moment, newest first, and whether the log was read that far back."""
    device = bluetooth.async_ble_device_from_address(hass, entry.data[CONF_ADDRESS].upper(), connectable=True)

    if device is None:
        raise LogError("It is not within reach of Bluetooth")

    lock = SwitchbotLock(
        device,
        key_id=entry.data[CONF_KEY_ID],
        encryption_key=entry.data[CONF_ENCRYPTION_KEY],
        model=SwitchbotModel.LOCK_ULTRA_MAX,
        retry_count=1,
    )
    found: list[dict[str, Any]] = []
    started = time.monotonic()

    try:
        async with asyncio.timeout(CONNECT_SECONDS):
            cursor = await lock._send_command(SET_CURSOR)  # noqa: SLF001 - the library has no log of its own.

        if not cursor or cursor[0] not in (1, 6):
            raise LogError("It refused to open its log")

        try:
            async with asyncio.timeout(READ_SECONDS):
                for _ in range(MAX_RECORDS):
                    record = record_of(await lock._send_command(READ_NEXT))  # noqa: SLF001

                    if record is None or time_of(record) < since:
                        return found, True

                    if (fingerprint := fingerprint_of(record)) is not None:
                        found.append(fingerprint)
        except TimeoutError:
            _LOGGER.debug("Stopped reading after %s seconds", READ_SECONDS)

        return found, False
    finally:
        try:
            async with asyncio.timeout(DISCONNECT_SECONDS):
                await lock._execute_forced_disconnect()  # noqa: SLF001 - else it stays connected for another 8.5 seconds.
        except Exception:  # noqa: BLE001
            _LOGGER.warning("Could not end the connection with the lock", exc_info=True)

        _LOGGER.debug("Connected with the lock for %.1f seconds", time.monotonic() - started)
