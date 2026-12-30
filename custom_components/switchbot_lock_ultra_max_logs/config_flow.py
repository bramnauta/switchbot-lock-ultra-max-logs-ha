"""Adding the lock: its key is copied from the official SwitchBot Bluetooth integration, which can then be switched off."""

from __future__ import annotations

from typing import Any

import voluptuous as vol

from homeassistant.config_entries import ConfigFlow, ConfigFlowResult
from homeassistant.const import CONF_ADDRESS

from .const import CONF_ENCRYPTION_KEY, CONF_KEY_ID, CONF_MODEL, DOMAIN, SWITCHBOT_DOMAIN

CONF_LOCK = "lock"

# Other locks may answer to the same commands, but this is the only one it is meant for.
MODEL = "lock_ultra_max"


class SwitchbotLockUltraMaxLogsConfigFlow(ConfigFlow, domain=DOMAIN):
    """Choose the lock."""

    VERSION = 1

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if self._async_current_entries():
            return self.async_abort(reason="single_instance_allowed")

        # Also when it is switched off: the key is still there.
        locks = {
            entry.entry_id: entry
            for entry in self.hass.config_entries.async_entries(SWITCHBOT_DOMAIN)
            if entry.data.get(CONF_MODEL) == MODEL
            and all(entry.data.get(key) for key in (CONF_ADDRESS, CONF_KEY_ID, CONF_ENCRYPTION_KEY))
        }

        if not locks:
            return self.async_abort(reason="no_lock")

        if user_input is not None:
            source = locks[user_input[CONF_LOCK]]

            await self.async_set_unique_id(source.data[CONF_ADDRESS])
            self._abort_if_unique_id_configured()

            return self.async_create_entry(
                title=source.title,
                data={key: source.data[key] for key in (CONF_ADDRESS, CONF_KEY_ID, CONF_ENCRYPTION_KEY)},
            )

        return self.async_show_form(
            step_id="user",
            data_schema=vol.Schema({
                vol.Required(CONF_LOCK, default=next(iter(locks))): vol.In({key: entry.title for key, entry in locks.items()}),
            }),
        )
