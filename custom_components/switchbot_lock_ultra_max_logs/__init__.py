"""SwitchBot Lock Ultra Max Logs: reads who opened the door from the log in the lock, only when asked.

Nothing listens or polls: a connection over Bluetooth keeps the keypad from reaching the lock, so there is
one only during a read. The only commands ever sent are the two that read the log.
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Callable
from typing import Any

import voluptuous as vol
from switchbot import SwitchbotLock, SwitchbotModel

from homeassistant.components import bluetooth
from homeassistant.config_entries import ConfigEntry, ConfigEntryState
from homeassistant.const import CONF_ADDRESS, Platform
from homeassistant.core import HomeAssistant, ServiceCall, callback
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.typing import ConfigType

from .const import CONF_ENCRYPTION_KEY, CONF_KEY_ID, DOMAIN, EVENT_READ, SERVICE_READ
from .log import READ_NEXT, SET_CURSOR, LogError, opening_of, record_of, time_of

_LOGGER = logging.getLogger(__name__)

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)

READ_SCHEMA = vol.Schema({
    vol.Optional("request_id"): vol.All(cv.string, vol.Length(max=64)),
    vol.Optional("since"): vol.All(vol.Coerce(int), vol.Range(min=0, max=0xFFFFFFFF)),
})

# The keypad has to wait for as long as this takes. What was read by then is kept.
READ_SECONDS = 40
CONNECT_SECONDS = 25
DISCONNECT_SECONDS = 8

MAX_RECORDS = 1000

# How far back the first reading goes when nobody says.
FIRST_SECONDS = 24 * 60 * 60

PLATFORMS = [Platform.BUTTON, Platform.SENSOR]


class LogReader:
    """Reads the log of one lock, one reading at a time, and tells what came of it as events."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        self._hass = hass
        self._entry = entry
        self._busy = asyncio.Lock()
        # The newest record seen, by the clock of the lock. Forgotten at a restart; then a day is read back.
        self._newest: int | None = None
        self._listeners: list[Callable[[list[dict[str, Any]]], None]] = []

    @callback
    def async_listen(self, listener: Callable[[list[dict[str, Any]]], None]) -> Callable[[], None]:
        """Hear what every reading found, whoever asked for it."""
        self._listeners.append(listener)
        return lambda: self._listeners.remove(listener)

    async def read(self, request_id: str | None = None, since: int | None = None) -> str | None:
        """Read back to a moment, or else to where the previous reading was. Returns what went wrong, or None."""

        def tell(status: str, **data: Any) -> None:
            self._hass.bus.async_fire(EVENT_READ, {"request_id": request_id, "status": status, **data})

        tell("started")

        async with self._busy:
            back_to = since

            if back_to is None:
                back_to = self._newest + 1 if self._newest is not None else int(time.time()) - FIRST_SECONDS

            try:
                openings, complete, newest = await _read(self._hass, self._entry, back_to)
            except LogError as err:
                _LOGGER.warning("Could not read the log of the lock: %s", err)
                error = "lock"
            except Exception:  # noqa: BLE001 - Bluetooth fails in many ways, and whoever asked has to hear it.
                _LOGGER.warning("Could not read the log of the lock", exc_info=True)
                error = "bluetooth"
            else:
                # Not after someone asked for a moment of their own, or the next reading would skip what only they were told.
                if since is None and complete and newest is not None:
                    self._newest = newest

                for listener in self._listeners:
                    listener(openings)

                tell("done", openings=openings, complete=complete)
                return None

        tell("failed", error=error)
        return error


type LockLogsConfigEntry = ConfigEntry[LogReader]


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Register the one action."""

    async def read(call: ServiceCall) -> None:
        request_id = call.data.get("request_id")
        entry = next((e for e in hass.config_entries.async_entries(DOMAIN) if e.state is ConfigEntryState.LOADED), None)

        if entry is None:
            hass.bus.async_fire(EVENT_READ, {"request_id": request_id, "status": "failed", "error": "not_configured"})
            return

        await entry.runtime_data.read(request_id, call.data.get("since"))

    hass.services.async_register(DOMAIN, SERVICE_READ, read, schema=READ_SCHEMA)

    return True


async def async_setup_entry(hass: HomeAssistant, entry: LockLogsConfigEntry) -> bool:
    """Only a button and what it found: the lock is left alone until someone asks."""
    entry.runtime_data = LogReader(hass, entry)
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: LockLogsConfigEntry) -> bool:
    """Take the entities away."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)


async def _read(hass: HomeAssistant, entry: ConfigEntry, since: int) -> tuple[list[dict[str, Any]], bool, int | None]:
    """The openings since a moment, newest first, whether the log was read that far back, and the time of its newest record."""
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
    newest: int | None = None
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

                    if record is not None and newest is None:
                        newest = time_of(record)

                    if record is None or time_of(record) < since:
                        return found, True, newest

                    if (opening := opening_of(record)) is not None:
                        found.append(opening)
        except TimeoutError:
            _LOGGER.debug("Stopped reading after %s seconds", READ_SECONDS)

        return found, False, newest
    finally:
        try:
            async with asyncio.timeout(DISCONNECT_SECONDS):
                await lock._execute_forced_disconnect()  # noqa: SLF001 - else it stays connected for another 8.5 seconds.
        except Exception:  # noqa: BLE001
            _LOGGER.warning("Could not end the connection with the lock", exc_info=True)

        _LOGGER.debug("Connected with the lock for %.1f seconds", time.monotonic() - started)
