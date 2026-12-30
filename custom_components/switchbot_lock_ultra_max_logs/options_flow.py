"""Says whose fingerprint, code, card, face or palm it is. The lock knows only numbers."""

from __future__ import annotations

from datetime import UTC, datetime
import logging
from typing import Any

import voluptuous as vol

from homeassistant.config_entries import ConfigEntryState, ConfigFlowResult, OptionsFlow
from homeassistant.const import CONF_ADDRESS, CONF_PASSWORD, CONF_USERNAME
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.selector import (
    SelectOptionDict,
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)
from homeassistant.helpers.translation import async_get_translations
from homeassistant.util import dt as dt_util

from .account import AccountError, LoginError, async_fetch_names
from .const import CONF_AUTO_READ, DOMAIN

_LOGGER = logging.getLogger(__name__)

SECRET = TextSelector(TextSelectorConfig(type=TextSelectorType.PASSWORD))


class LockLogsOptionsFlow(OptionsFlow):
    """The names from the SwitchBot app, whose is what, and reading by itself."""

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Choose what to set."""
        if self.config_entry.state is not ConfigEntryState.LOADED:
            return self.async_abort(reason="not_loaded")

        return self.async_show_menu(step_id="init", menu_options=["account", "persons", "reading"])

    async def async_step_account(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Log in to the SwitchBot account, only to fetch the names."""
        errors: dict[str, str] = {}

        if user_input is not None:
            try:
                names = await async_fetch_names(
                    async_get_clientsession(self.hass),
                    user_input[CONF_USERNAME],
                    user_input[CONF_PASSWORD],
                    self.config_entry.data[CONF_ADDRESS],
                )
            except LoginError:
                errors["base"] = "invalid_auth"
            except AccountError as err:
                _LOGGER.warning("SwitchBot did not give the names: %s", err)
                errors["base"] = "no_names"
            else:
                if names:
                    await self.config_entry.runtime_data.async_add_names(names)
                    return self.async_create_entry(data=dict(self.config_entry.options))

                errors["base"] = "no_names"

        return self.async_show_form(
            step_id="account",
            data_schema=self.add_suggested_values_to_schema(
                vol.Schema({vol.Required(CONF_USERNAME): str, vol.Required(CONF_PASSWORD): SECRET}),
                {CONF_USERNAME: (user_input or {}).get(CONF_USERNAME)},
            ),
            errors=errors,
        )

    async def async_step_persons(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """What is all of one person. With nothing chosen the person is forgotten."""
        reader = self.config_entry.runtime_data

        if user_input is not None:
            await reader.async_set_person(user_input["person"].strip(), user_input["credentials"])
            return self.async_create_entry(data=dict(self.config_entry.options))

        credentials = reader.credentials()

        if not credentials:
            return self.async_abort(reason="nothing_read")

        texts = await async_get_translations(self.hass, self.hass.config.language, "entity", [DOMAIN])

        def label(credential: dict[str, Any]) -> str:
            kind = texts.get(
                f"component.{DOMAIN}.entity.sensor.last_opening.state_attributes.kind.state.{credential['kind']}", credential["kind"]
            )
            parts = [credential["name"] or credential["credential"], kind]

            if credential["last_used"] is not None:
                parts.append(f"{dt_util.as_local(datetime.fromtimestamp(credential['last_used'], UTC)):%d-%m %H:%M}")

            return f"{credential['person'] or '?'}: {', '.join(parts)}"

        people = {state.name for state in self.hass.states.async_all("person")} | set(reader.persons.values())

        return self.async_show_form(
            step_id="persons",
            data_schema=vol.Schema({
                vol.Required("person"): SelectSelector(SelectSelectorConfig(
                    options=sorted(people), custom_value=True, mode=SelectSelectorMode.DROPDOWN,
                )),
                vol.Optional("credentials", default=[]): SelectSelector(SelectSelectorConfig(
                    options=[SelectOptionDict(value=c["credential"], label=label(c)) for c in credentials],
                    multiple=True,
                    mode=SelectSelectorMode.LIST,
                )),
            }),
        )

    async def async_step_reading(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Whether it reads by itself."""
        if user_input is not None:
            return self.async_create_entry(data=user_input)

        return self.async_show_form(
            step_id="reading",
            data_schema=vol.Schema({
                vol.Required(CONF_AUTO_READ, default=self.config_entry.options.get(CONF_AUTO_READ, True)): bool,
            }),
        )
