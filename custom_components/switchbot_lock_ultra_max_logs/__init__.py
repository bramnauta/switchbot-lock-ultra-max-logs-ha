"""SwitchBot Lock Ultra Max Logs: reads who opened the door from the log in the lock, and keeps it.

Nothing listens: a connection over Bluetooth keeps the keypad from reaching the lock, so there is one only during a read. That is
when someone asks, and otherwise once a day: the lock keeps at least a month, but it does forget. The only commands ever sent
are the two that read the log.
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Callable
from datetime import datetime
from typing import Any

import voluptuous as vol
from switchbot import SwitchbotLock, SwitchbotModel

from homeassistant.components import bluetooth
from homeassistant.config_entries import ConfigEntry, ConfigEntryState
from homeassistant.const import CONF_ADDRESS, CONF_PASSWORD, CONF_USERNAME, Platform
from homeassistant.core import HomeAssistant, ServiceCall, ServiceResponse, SupportsResponse, callback
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.event import async_call_later
from homeassistant.helpers.storage import Store
from homeassistant.helpers.typing import ConfigType

from .account import AccountError, LoginError, async_fetch_names
from .const import (
    CONF_AUTO_READ,
    CONF_ENCRYPTION_KEY,
    CONF_KEY_ID,
    DOMAIN,
    EVENT_READ,
    SERVICE_GET_CREDENTIALS,
    SERVICE_GET_OPENINGS,
    SERVICE_READ,
    SERVICE_SET_PERSON,
)
from .log import PAIR_SECONDS, KEY_LENGTH, READ_NEXT, SET_CURSOR, LogError, key_of, kind_of, merged, openings_of, record_of, time_of

_LOGGER = logging.getLogger(__name__)

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)

MOMENT = vol.All(vol.Coerce(int), vol.Range(min=0, max=0xFFFFFFFF))

READ_SCHEMA = vol.Schema({
    vol.Optional("request_id"): vol.All(cv.string, vol.Length(max=64)),
    vol.Optional("since"): MOMENT,
})

GET_OPENINGS_SCHEMA = vol.Schema({
    vol.Optional("since"): MOMENT,
    vol.Optional("until"): MOMENT,
    vol.Optional("person"): cv.string,
    vol.Optional("limit", default=100): vol.All(vol.Coerce(int), vol.Range(min=1, max=1000)),
})

SET_PERSON_SCHEMA = vol.Schema({
    vol.Required("person"): vol.All(cv.string, vol.Strip, vol.Length(min=1, max=50)),
    vol.Required("credentials"): vol.All(cv.ensure_list, [vol.All(cv.string, vol.Match(rf"^[0-9a-f]{{{KEY_LENGTH}}}$"))]),
})

# The keypad has to wait for as long as this takes. What was read by then is kept.
READ_SECONDS = 40
CONNECT_SECONDS = 25
DISCONNECT_SECONDS = 8

# For the whole log, only when someone chooses that: it takes the keypad for as long as it lasts.
WHOLE_SECONDS = 10 * 60
# In the event about the whole log; Home Assistant does not keep large events.
WHOLE_TOLD = 100

# The log goes back in time, but the clock can have been put right. A bigger step means that it began again.
CLOCK_SECONDS = 24 * 60 * 60

# After this the library ends the connection by itself.
IDLE_SECONDS = 9

# By itself it reads this long after the last time that worked, whoever asked for that.
AUTO_READ_SECONDS = 24 * 60 * 60
RETRY_SECONDS = 60 * 60
# Not while Home Assistant is still starting.
START_SECONDS = 2 * 60

# The clock of the lock can be some minutes off and then be put right, so a bit of what is known is read again.
OVERLAP_SECONDS = 10 * 60

# With a login that is kept: how often the names are fetched, and how soon again for something without a name.
NAMES_SECONDS = 24 * 60 * 60
NAMES_SOON_SECONDS = 60 * 60

STORAGE_VERSION = 1

MOST_OPENINGS = 20

PLATFORMS = [Platform.BINARY_SENSOR, Platform.BUTTON, Platform.SENSOR]


class LogReader:
    """Reads the log of one lock, one reading at a time, and keeps all of it, with whose is what."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        self._hass = hass
        self._entry = entry
        self._busy = asyncio.Lock()
        self._closed = False
        self._names_asked: float | None = None
        # Whether the last reading came as far back as it wanted.
        self.complete = False
        self._refused: tuple[str, str] | None = None
        self._store = _store_of(hass, entry)
        self._cancel_next: Callable[[], None] | None = None
        self._listeners: list[Callable[[], None]] = []
        # The newest record seen, by the clock of the lock.
        self._newest: int | None = None
        # When the log was last read to the end of what is new, by the clock of Home Assistant.
        self._read_at: float | None = None
        # Everything ever read, newest first.
        self._log: list[dict[str, Any]] = []
        # Per credential: whose it is, and what it is called in the SwitchBot app.
        self.persons: dict[str, str] = {}
        self.names: dict[str, str] = {}
        # From the first attempt to connect until the connection is gone.
        self.connected = False

    async def async_load(self) -> None:
        """Take up what was known before the restart."""
        if (known := await self._store.async_load()) is not None:
            self._newest = known["newest"]
            self._read_at = known["read_at"]
            self._log = [{"timestamp": at, "credential": credential} for at, credential in known["log"]]
            self.persons = known["persons"]
            self.names = known["names"]

    @property
    def count(self) -> int:
        """How many openings are kept."""
        return len(self._log)

    @property
    def oldest(self) -> int | None:
        """When the first opening was that is kept."""
        return self._log[-1]["timestamp"] if self._log else None

    async def _save(self) -> None:
        # A reading can outlast the entry. It must not bring back what was erased, and after a reload it is read again.
        if self._closed:
            return

        await self._store.async_save({
            "newest": self._newest,
            "read_at": self._read_at,
            "log": [[o["timestamp"], o["credential"]] for o in self._log],
            "persons": self.persons,
            "names": self.names,
        })
        self._changed()

    @callback
    def async_listen(self, listener: Callable[[], None]) -> Callable[[], None]:
        """Hear when something here changed."""
        self._listeners.append(listener)
        return lambda: self._listeners.remove(listener)

    @callback
    def _changed(self) -> None:
        for listener in list(self._listeners):
            listener()

    @callback
    def _set_connected(self, connected: bool) -> None:
        self.connected = connected
        self._changed()

    @callback
    def async_plan(self, at_least: int = START_SECONDS) -> None:
        """Plan the next reading by itself, unless that is switched off."""
        self.async_stop()

        if self._closed or not self._entry.options.get(CONF_AUTO_READ, True):
            return

        left = AUTO_READ_SECONDS - (time.time() - self._read_at) if self._read_at is not None else 0

        async def read(_: datetime) -> None:
            self._cancel_next = None
            # On its own: it takes a while, and it ends with the entry.
            self._entry.async_create_background_task(self._hass, self.read(), f"{DOMAIN} read")

        self._cancel_next = async_call_later(self._hass, min(max(left, at_least), AUTO_READ_SECONDS), read)

    @callback
    def async_stop(self) -> None:
        """Forget the planned reading."""
        if self._cancel_next is not None:
            self._cancel_next()
            self._cancel_next = None

    @callback
    def async_close(self) -> None:
        """The entry goes away: plan and keep nothing more."""
        self._closed = True
        self.async_stop()

    def _describe(self, opening: dict[str, Any]) -> dict[str, Any]:
        key = key_of(opening["credential"])
        return {
            "timestamp": opening["timestamp"],
            "person": self.persons.get(key),
            "name": self.names.get(key),
            "kind": kind_of(key),
            "credential": key,
        }

    @property
    def last_openings(self) -> list[dict[str, Any]]:
        """The last ones, newest first."""
        return [self._describe(o) for o in self._log[:MOST_OPENINGS]]

    def openings(self, since: int | None, until: int | None, person: str | None, limit: int) -> dict[str, Any]:
        """The openings from a moment until just before another, newest first, and whether there are more before those."""
        found: list[dict[str, Any]] = []

        for opening in self._log:
            if until is not None and opening["timestamp"] >= until:
                continue

            if since is not None and opening["timestamp"] < since:
                break

            if person is not None and self.persons.get(key_of(opening["credential"])) != person:
                continue

            # Never between two of the same second: whoever asks for what is before it would miss the other.
            if len(found) >= limit and found[-1]["timestamp"] != opening["timestamp"]:
                return {"openings": found, "more": True}

            found.append(self._describe(opening))

        return {"openings": found, "more": False}

    def credentials(self) -> list[dict[str, Any]]:
        """Everything that opened the door or is in the SwitchBot app, those of nobody first, and then the last used."""
        last: dict[str, int] = {}

        for opening in self._log:
            last.setdefault(key_of(opening["credential"]), opening["timestamp"])

        return [
            {"credential": c, "kind": kind_of(c), "name": self.names.get(c), "person": self.persons.get(c), "last_used": last.get(c)}
            for c in sorted({*last, *self.names, *self.persons}, key=lambda c: (c in self.persons, -last.get(c, 0), c))
        ]

    async def async_set_person(self, person: str, credentials: list[str]) -> None:
        """Say what is all of one person. Something belongs to one person at a time; a person without anything is forgotten."""
        self.persons = {c: p for c, p in self.persons.items() if p != person} | dict.fromkeys(credentials, person)
        await self._save()

    async def async_add_names(self, names: dict[str, str]) -> None:
        """Keep what the SwitchBot app calls them. What is gone there still is in the log, so it keeps its name."""
        self.names = {**self.names, **names}
        self._names_asked = time.time()
        self._refused = None
        await self._save()

    @callback
    def _plan_names(self, nameless: bool) -> None:
        """Fetch the names again, when the login is kept and it is time."""
        data = self._entry.data

        if self._closed or CONF_PASSWORD not in data:
            return

        login = (data[CONF_USERNAME], data[CONF_PASSWORD])
        wait = NAMES_SOON_SECONDS if nameless else NAMES_SECONDS

        # The same login would be refused again.
        if login == self._refused or (self._names_asked is not None and time.time() - self._names_asked < wait):
            return

        self._names_asked = time.time()
        # On its own: whoever asked for the reading does not have to wait for SwitchBot.
        self._entry.async_create_background_task(self._hass, self._fetch_names(login), f"{DOMAIN} names")

    async def _fetch_names(self, login: tuple[str, str]) -> None:
        try:
            names = await async_fetch_names(async_get_clientsession(self._hass), *login, self._entry.data[CONF_ADDRESS])
        except LoginError:
            self._refused = login
            self._entry.async_start_reauth(self._hass)
        except AccountError as err:
            _LOGGER.warning("SwitchBot did not give the names: %s", err)
        else:
            await self.async_add_names(names)

    async def read(self, request_id: str | None = None, since: int | None = None, whole: bool = False) -> str | None:
        """Read what is new, and further back or the whole log when asked. Returns what went wrong, or None.

        The first time that is as far as the time allows.
        """

        def tell(status: str, **data: Any) -> None:
            self._hass.bus.async_fire(EVENT_READ, {"request_id": request_id, "status": status, **data})

        tell("started")

        async with self._busy:
            # Never less than what is new, or there would be a gap.
            back_to = max(self._newest - OVERLAP_SECONDS, 0) if self._newest is not None else 0

            if since is not None and self._newest is not None:
                back_to = min(back_to, since)

            if whole:
                back_to = 0

            try:
                read, complete, newest = await _read(
                    self._hass, self._entry, back_to, self._set_connected, WHOLE_SECONDS if whole else READ_SECONDS
                )
            except LogError as err:
                _LOGGER.warning("Could not read the log of the lock: %s", err)
                error = "lock"
            except Exception:  # noqa: BLE001 - Bluetooth fails in many ways, and whoever asked has to hear it.
                _LOGGER.warning("Could not read the log of the lock", exc_info=True)
                error = "bluetooth"
            else:
                # The first reading may stop halfway: what is older than that is let go.
                # Later it has to come back to what was known, or there would be a gap.
                done = complete or self._newest is None or (bool(read) and read[-1]["timestamp"] < self._newest)
                self.complete = complete

                if done:
                    self._read_at = time.time()
                    self._newest = newest if newest is not None else self._newest

                known = {(o["timestamp"], o["credential"]) for o in self._log}
                self._log = merged(self._log, read)
                await self._save()
                self.async_plan(START_SECONDS if done else RETRY_SECONDS)

                # Who asks for a moment gets all since then, and otherwise it is what is new.
                told = [
                    self._describe(o)
                    for o in self._log
                    if (o["timestamp"] >= since if since is not None else (o["timestamp"], o["credential"]) not in known)
                ]
                tell("done", openings=told[:WHOLE_TOLD] if whole else told, complete=complete)
                self._plan_names(any(key_of(o["credential"]) not in self.names for o in read))
                return None

            self.async_plan(RETRY_SECONDS)

        tell("failed", error=error)
        return error


type LockLogsConfigEntry = ConfigEntry[LogReader]


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Register the actions."""

    def loaded() -> LogReader | None:
        return next((e.runtime_data for e in hass.config_entries.async_entries(DOMAIN) if e.state is ConfigEntryState.LOADED), None)

    def reader() -> LogReader:
        if (found := loaded()) is None:
            raise ServiceValidationError(translation_domain=DOMAIN, translation_key="not_configured")

        return found

    async def read(call: ServiceCall) -> None:
        request_id = call.data.get("request_id")

        if (found := loaded()) is None:
            hass.bus.async_fire(EVENT_READ, {"request_id": request_id, "status": "failed", "error": "not_configured"})
            return

        await found.read(request_id, call.data.get("since"))

    async def get_openings(call: ServiceCall) -> ServiceResponse:
        return reader().openings(call.data.get("since"), call.data.get("until"), call.data.get("person"), call.data["limit"])

    async def get_credentials(call: ServiceCall) -> ServiceResponse:
        return {"credentials": reader().credentials()}

    async def set_person(call: ServiceCall) -> ServiceResponse:
        found = reader()
        await found.async_set_person(call.data["person"], call.data["credentials"])
        return {"credentials": found.credentials()}

    hass.services.async_register(DOMAIN, SERVICE_READ, read, schema=READ_SCHEMA)
    hass.services.async_register(
        DOMAIN, SERVICE_GET_OPENINGS, get_openings, schema=GET_OPENINGS_SCHEMA, supports_response=SupportsResponse.ONLY
    )
    hass.services.async_register(
        DOMAIN, SERVICE_GET_CREDENTIALS, get_credentials, schema=vol.Schema({}), supports_response=SupportsResponse.ONLY
    )
    hass.services.async_register(
        DOMAIN, SERVICE_SET_PERSON, set_person, schema=SET_PERSON_SCHEMA, supports_response=SupportsResponse.OPTIONAL
    )

    return True


async def async_setup_entry(hass: HomeAssistant, entry: LockLogsConfigEntry) -> bool:
    """Take up what is known and plan the next reading."""
    entry.runtime_data = LogReader(hass, entry)
    await entry.runtime_data.async_load()
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    entry.runtime_data.async_plan()
    entry.async_on_unload(entry.runtime_data.async_close)
    entry.async_on_unload(entry.add_update_listener(_async_options_changed))
    return True


async def _async_options_changed(hass: HomeAssistant, entry: LockLogsConfigEntry) -> None:
    """Reading by itself was switched on or off."""
    entry.runtime_data.async_plan()


async def async_unload_entry(hass: HomeAssistant, entry: LockLogsConfigEntry) -> bool:
    """Take the entities away."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)


async def async_remove_entry(hass: HomeAssistant, entry: LockLogsConfigEntry) -> None:
    """Erase the log, the names and the persons: it tells who was home and when."""
    await _store_of(hass, entry).async_remove()


def _store_of(hass: HomeAssistant, entry: ConfigEntry) -> Store[dict[str, Any]]:
    return Store(hass, STORAGE_VERSION, f"{DOMAIN}.{entry.entry_id}", private=True, atomic_writes=True)


async def _read(
    hass: HomeAssistant, entry: ConfigEntry, since: int, set_connected: Callable[[bool], None], seconds: float
) -> tuple[list[dict[str, Any]], bool, int | None]:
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
    records: list[bytes] = []
    complete = False
    newest: int | None = None
    before: int | None = None
    started = time.monotonic()
    set_connected(True)

    try:
        async with asyncio.timeout(CONNECT_SECONDS):
            cursor = await lock._send_command(SET_CURSOR)  # noqa: SLF001 - the library has no log of its own.

        if not cursor or cursor[0] not in (1, 6):
            raise LogError("It refused to open its log")

        try:
            async with asyncio.timeout(seconds):
                while True:
                    record = record_of(await lock._send_command(READ_NEXT))  # noqa: SLF001

                    if record is not None and newest is None:
                        newest = time_of(record)

                    # A bit further, for an opening that began just before.
                    if record is None or time_of(record) < since - PAIR_SECONDS:
                        complete = True
                        break

                    if before is not None and time_of(record) > before + CLOCK_SECONDS:
                        _LOGGER.debug("The log began again, probably after a new connection")
                        break

                    before = time_of(record)

                    records.append(record)
        except TimeoutError:
            _LOGGER.debug("Stopped reading after %s seconds", seconds)
        except Exception:  # noqa: BLE001 - Bluetooth fails in many ways, and what was read is worth keeping.
            if not records:
                raise

            _LOGGER.warning("The reading stopped halfway; what was read is kept", exc_info=True)

        return [o for o in openings_of(records, complete) if o["timestamp"] >= since], complete, newest
    finally:
        try:
            async with asyncio.timeout(DISCONNECT_SECONDS):
                await lock._execute_forced_disconnect()  # noqa: SLF001 - else it stays connected for another 8.5 seconds.
        except Exception:  # noqa: BLE001
            _LOGGER.warning("Could not end the connection with the lock", exc_info=True)
            await asyncio.sleep(IDLE_SECONDS)
        finally:
            set_connected(False)

        _LOGGER.debug("Connected with the lock for %.1f seconds", time.monotonic() - started)
