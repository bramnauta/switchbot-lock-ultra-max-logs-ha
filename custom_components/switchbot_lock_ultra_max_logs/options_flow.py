"""Says whose fingerprint, code, card, face or palm it is. The lock knows only numbers."""

from __future__ import annotations

import asyncio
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
)
from homeassistant.helpers.translation import async_get_translations
from homeassistant.util import dt as dt_util

from .account import LOGIN_SCHEMA, AccountError, LoginError, async_fetch_names, with_login
from .const import CONF_AUTO_READ, CONF_KEEP_LOGIN, DOMAIN

_LOGGER = logging.getLogger(__name__)


def _first(name: str) -> str:
    return name.split()[0].casefold()


class LockLogsOptionsFlow(OptionsFlow):
    """The names from the SwitchBot app, whose is what, and reading by itself."""

    _person = ""
    _reading: asyncio.Task[str | None] | None = None
    _before = 0

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Choose what to set."""
        if self.config_entry.state is not ConfigEntryState.LOADED:
            return self.async_abort(reason="not_loaded")

        options = ["account", "persons", "reading", "whole"]

        if CONF_PASSWORD in self.config_entry.data:
            options.append("forget_login")

        return self.async_show_menu(step_id="init", menu_options=options)

    async def async_step_forget_login(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Erase the login; the names stay."""
        self._keep_login(None)
        return self.async_create_entry(data=dict(self.config_entry.options))

    def _keep_login(self, login: dict[str, Any] | None) -> None:
        self.hass.config_entries.async_update_entry(self.config_entry, data=with_login(self.config_entry.data, login))

    async def async_step_account(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Log in to the SwitchBot account to fetch the names, and keep the login only when asked."""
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
                    self._keep_login(user_input if user_input[CONF_KEEP_LOGIN] else None)
                    await self.config_entry.runtime_data.async_add_names(names)
                    return self.async_create_entry(data=dict(self.config_entry.options))

                errors["base"] = "no_names"

        return self.async_show_form(
            step_id="account",
            data_schema=self.add_suggested_values_to_schema(
                LOGIN_SCHEMA,
                {
                    CONF_USERNAME: (user_input or self.config_entry.data).get(CONF_USERNAME),
                    CONF_KEEP_LOGIN: (user_input or {}).get(CONF_KEEP_LOGIN, CONF_PASSWORD in self.config_entry.data),
                },
            ),
            errors=errors,
        )

    async def async_step_persons(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Whose; any name will do."""
        if user_input is not None and (person := user_input["person"].strip()):
            self._person = person
            return await self.async_step_credentials()

        credentials = self.config_entry.runtime_data.credentials()

        if not credentials:
            return self.async_abort(reason="nothing_read")

        people = {c["person"] for c in credentials if c["person"]} | {state.name for state in self.hass.states.async_all("person")}
        known = {_first(name) for name in people}
        # Whoever has something in the SwitchBot app: "Alex" for "Alex right thumb".
        called = {c["name"].split()[0] for c in credentials if c["name"] and not c["person"] and _first(c["name"]) not in known}

        return self.async_show_form(
            step_id="persons",
            data_schema=vol.Schema({
                vol.Required("person"): SelectSelector(SelectSelectorConfig(
                    options=sorted(people | called, key=str.casefold), custom_value=True, mode=SelectSelectorMode.DROPDOWN,
                )),
            }),
        )

    async def async_step_credentials(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """What is all of this person. With nothing chosen the person is forgotten."""
        reader = self.config_entry.runtime_data

        if user_input is not None:
            await reader.async_set_person(self._person, user_input["credentials"])
            return await self.async_step_linked()

        credentials = reader.credentials()
        texts = await async_get_translations(self.hass, self.hass.config.language, "entity", [DOMAIN])

        def label(credential: dict[str, Any]) -> str:
            kind = texts.get(
                f"component.{DOMAIN}.entity.sensor.last_opening.state_attributes.kind.state.{credential['kind']}", credential["kind"]
            )
            parts = [credential["name"] or credential["credential"], kind]

            if credential["last_used"] is not None:
                parts.append(f"{dt_util.as_local(datetime.fromtimestamp(credential['last_used'], UTC)):%d-%m %H:%M}")

            return ", ".join(parts) + (f" ({credential['person']})" if credential["person"] not in (None, self._person) else "")

        chosen = [c["credential"] for c in credentials if c["person"] == self._person]

        # Someone new: what is called after them, to be checked.
        if not chosen:
            chosen = [
                c["credential"] for c in credentials if c["person"] is None and c["name"] and _first(c["name"]) == _first(self._person)
            ]

        # Theirs on top, and what is of someone else at the end.
        credentials.sort(key=lambda c: (c["credential"] not in chosen, c["person"] not in (None, self._person)))

        return self.async_show_form(
            step_id="credentials",
            data_schema=vol.Schema({
                vol.Optional("credentials", default=chosen): SelectSelector(SelectSelectorConfig(
                    options=[SelectOptionDict(value=c["credential"], label=label(c)) for c in credentials],
                    multiple=True,
                    mode=SelectSelectorMode.LIST,
                )),
            }),
            description_placeholders={"person": self._person},
        )

    async def async_step_linked(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Whether there is someone else."""
        return self.async_show_menu(step_id="linked", menu_options=["persons", "done"])

    async def async_step_done(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Nobody else."""
        return self.async_create_entry(data=dict(self.config_entry.options))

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

    async def async_step_whole(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Read everything that is still in the lock, after saying what that does to the keypad."""
        if user_input is None:
            return self.async_show_form(step_id="whole", data_schema=vol.Schema({}))

        reader = self.config_entry.runtime_data
        self._before = reader.count
        self._reading = self.config_entry.async_create_background_task(self.hass, reader.read(whole=True), f"{DOMAIN} whole log")
        return await self.async_step_whole_busy()

    async def async_step_whole_busy(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Wait for it. Closing the window does not stop the reading."""
        reading = self._reading

        if reading is not None and not reading.done():

            async def wait() -> None:
                await asyncio.wait([reading])

            return self.async_show_progress(
                step_id="whole_busy", progress_action="whole", progress_task=self.hass.async_create_task(wait(), eager_start=False)
            )

        return self.async_show_progress_done(next_step_id="whole_done")

    async def async_step_whole_done(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """What came of it."""
        reading, reader = self._reading, self.config_entry.runtime_data

        if reading is None or reading.cancelled() or reading.exception() is not None or reading.result() is not None:
            return self.async_abort(reason="whole_failed")

        return self.async_abort(
            reason="whole_read" if reader.complete else "whole_partly",
            description_placeholders={
                "added": str(reader.count - self._before),
                "oldest": f"{dt_util.as_local(datetime.fromtimestamp(reader.oldest, UTC)):%d-%m-%Y}" if reader.oldest is not None else "-",
            },
        )
