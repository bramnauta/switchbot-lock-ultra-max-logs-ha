"""Adding the lock: found over Bluetooth, with its key from the SwitchBot account, typed in, or from the official integration.

The login is used once, to fetch the key, and is not kept.
"""

from __future__ import annotations

import asyncio
import logging
from typing import Any

from bleak.exc import BleakError
from switchbot import (
    SwitchbotAccountConnectionError,
    SwitchbotApiError,
    SwitchbotAuthenticationError,
    SwitchbotLock,
    SwitchbotModel,
    parse_advertisement_data,
)
import voluptuous as vol

from homeassistant.components import bluetooth
from homeassistant.config_entries import ConfigEntry, ConfigFlow, ConfigFlowResult
from homeassistant.const import CONF_ADDRESS, CONF_PASSWORD, CONF_USERNAME
from homeassistant.core import callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.selector import TextSelector, TextSelectorConfig, TextSelectorType

from .const import CONF_ENCRYPTION_KEY, CONF_KEY_ID, CONF_MODEL, DOMAIN, SWITCHBOT_DOMAIN
from .options_flow import LockLogsOptionsFlow

_LOGGER = logging.getLogger(__name__)

# How the official integration names the model.
OFFICIAL_MODEL = "lock_ultra_max"

VERIFY_SECONDS = 40

SECRET = TextSelector(TextSelectorConfig(type=TextSelectorType.PASSWORD))


class SwitchbotLockUltraMaxLogsConfigFlow(ConfigFlow, domain=DOMAIN):
    """Choose the lock, then get its key."""

    VERSION = 1

    def __init__(self) -> None:
        self._locks: dict[str, str] = {}
        self._keys: dict[str, dict[str, str]] = {}
        self._address = ""

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> LockLogsOptionsFlow:
        """Where the names are given."""
        return LockLogsOptionsFlow()

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Choose one of the locks that are around."""
        if self._async_current_entries():
            return self.async_abort(reason="single_instance_allowed")

        if user_input is not None:
            self._address = user_input[CONF_ADDRESS]
            await self.async_set_unique_id(self._address, raise_on_progress=False)
            self._abort_if_unique_id_configured()

            if (key := self._keys.get(self._address)) is not None:
                return self._create(key)

            return await self.async_step_key()

        self._find()

        if not self._locks:
            return self.async_abort(reason="no_lock")

        return self.async_show_form(
            step_id="user",
            data_schema=vol.Schema({vol.Required(CONF_ADDRESS, default=next(iter(self._locks))): vol.In(self._locks)}),
        )

    async def async_step_key(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Choose where the key comes from."""
        return self.async_show_menu(step_id="key", menu_options=["account", "manual"])

    async def async_step_account(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Log in to the SwitchBot account, only to fetch the key."""
        errors: dict[str, str] = {}

        if user_input is not None:
            try:
                key = await SwitchbotLock.async_retrieve_encryption_key(
                    async_get_clientsession(self.hass), self._address, user_input[CONF_USERNAME], user_input[CONF_PASSWORD]
                )
            except SwitchbotAuthenticationError as err:
                _LOGGER.debug("Logging in to SwitchBot failed: %s", err)
                errors["base"] = "invalid_auth"
            except (SwitchbotApiError, SwitchbotAccountConnectionError) as err:
                _LOGGER.debug("SwitchBot did not give the key: %s", err)
                errors["base"] = "no_key"
            else:
                return self._create(key)

        return self.async_show_form(
            step_id="account",
            data_schema=self.add_suggested_values_to_schema(
                vol.Schema({vol.Required(CONF_USERNAME): str, vol.Required(CONF_PASSWORD): SECRET}),
                {CONF_USERNAME: (user_input or {}).get(CONF_USERNAME)},
            ),
            errors=errors,
        )

    async def async_step_manual(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Type in the key; the lock itself says whether it is right."""
        errors: dict[str, str] = {}

        if user_input is not None:
            key = {name: user_input[name].strip() for name in (CONF_KEY_ID, CONF_ENCRYPTION_KEY)}

            if (error := await self._check(key)) is None:
                return self._create(key)

            errors["base"] = error

        return self.async_show_form(
            step_id="manual",
            data_schema=self.add_suggested_values_to_schema(
                vol.Schema({vol.Required(CONF_KEY_ID): str, vol.Required(CONF_ENCRYPTION_KEY): SECRET}),
                {CONF_KEY_ID: (user_input or {}).get(CONF_KEY_ID)},
            ),
            errors=errors,
        )

    def _find(self) -> None:
        """The locks within reach of Bluetooth, and those the official integration has the key of (also when switched off)."""
        for info in bluetooth.async_discovered_service_info(self.hass, connectable=True):
            found = parse_advertisement_data(info.device, info.advertisement)

            if found is not None and found.data.get("modelName") == SwitchbotModel.LOCK_ULTRA_MAX:
                address = info.address.upper()
                self._locks[address] = f"Lock Ultra Max {address}"

        for entry in self.hass.config_entries.async_entries(SWITCHBOT_DOMAIN):
            if entry.data.get(CONF_MODEL) != OFFICIAL_MODEL or not all(
                entry.data.get(name) for name in (CONF_ADDRESS, CONF_KEY_ID, CONF_ENCRYPTION_KEY)
            ):
                continue

            address = entry.data[CONF_ADDRESS].upper()
            self._locks[address] = entry.title
            self._keys[address] = {name: entry.data[name] for name in (CONF_KEY_ID, CONF_ENCRYPTION_KEY)}

    async def _check(self, key: dict[str, str]) -> str | None:
        """What is wrong with a key, or None. Connects with the lock for a moment."""
        device = bluetooth.async_ble_device_from_address(self.hass, self._address, connectable=True)

        if device is None:
            return "cannot_connect"

        try:
            async with asyncio.timeout(VERIFY_SECONDS):
                valid = await SwitchbotLock.verify_encryption_key(
                    device, key[CONF_KEY_ID], key[CONF_ENCRYPTION_KEY], model=SwitchbotModel.LOCK_ULTRA_MAX
                )
        except (BleakError, TimeoutError) as err:
            _LOGGER.debug("Could not reach the lock: %s", err)
            return "cannot_connect"

        return None if valid else "invalid_key"

    def _create(self, key: dict[str, Any]) -> ConfigFlowResult:
        return self.async_create_entry(
            title=self._locks[self._address],
            data={
                CONF_ADDRESS: self._address,
                CONF_KEY_ID: key[CONF_KEY_ID],
                CONF_ENCRYPTION_KEY: key[CONF_ENCRYPTION_KEY],
            },
        )
