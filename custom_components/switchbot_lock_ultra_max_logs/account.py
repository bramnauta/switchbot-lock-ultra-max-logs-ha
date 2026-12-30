"""The names that were given in the SwitchBot app. They are in the account; the lock and the keypad know only numbers.

This is what the app itself asks for. It is not documented, so it can stop working.
"""

from __future__ import annotations

import logging
from collections.abc import Mapping
from typing import Any

import aiohttp
import voluptuous as vol
from switchbot.api_config import SWITCHBOT_APP_API_BASE_URL, SWITCHBOT_APP_CLIENT_ID

from homeassistant.const import CONF_PASSWORD, CONF_USERNAME
from homeassistant.helpers.selector import TextSelector, TextSelectorConfig, TextSelectorType

from .const import CONF_KEEP_LOGIN

_LOGGER = logging.getLogger(__name__)

TIMEOUT = aiohttp.ClientTimeout(total=15)

# What the app calls a kind, the list it comes in, and its number in the log of the lock.
CATEGORIES = {
    "password": ("passwordList", 0x01),
    "nfc": ("nfcList", 0x02),
    "fingerprint": ("fingerprintList", 0x03),
    "face": ("faceList", 0x06),
    "vein": ("veinList", 0x08),
}


LOGIN_SCHEMA = vol.Schema({
    vol.Required(CONF_USERNAME): str,
    vol.Required(CONF_PASSWORD): TextSelector(TextSelectorConfig(type=TextSelectorType.PASSWORD)),
    vol.Required(CONF_KEEP_LOGIN, default=False): bool,
})


def with_login(data: Mapping[str, Any], login: Mapping[str, Any] | None) -> dict[str, Any]:
    """What is in the entry with this login, or without any."""
    kept = {key: value for key, value in data.items() if key not in (CONF_USERNAME, CONF_PASSWORD)}
    return kept if login is None else {**kept, CONF_USERNAME: login[CONF_USERNAME], CONF_PASSWORD: login[CONF_PASSWORD]}


class AccountError(Exception):
    """SwitchBot could not be reached, or gave something else than expected."""


class RefusedError(AccountError):
    """SwitchBot answered that it will not."""


class LoginError(AccountError):
    """The login was refused."""


async def async_fetch_names(session: aiohttp.ClientSession, username: str, password: str, address: str) -> dict[str, str]:
    """The names of what the keypads of a lock know, by the first six digits of the credential: keypad, kind and number."""
    try:
        login = await _post(session, "account", "account/api/v1/user/login", {
            "clientId": SWITCHBOT_APP_CLIENT_ID,
            "username": username,
            "password": password,
            "grantType": "password",
            "verifyCode": "",
        })
        headers = {"authorization": login["access_token"]}
    except (RefusedError, KeyError, TypeError) as err:
        raise LoginError("SwitchBot refused the login") from err

    user = await _post(session, "account", "account/api/v1/user/userinfo", {}, headers)
    host = f"wonderlabs.{(user.get('botRegion') if isinstance(user, dict) else None) or 'us'}"
    names: dict[str, str] = {}

    for keypad_id, keypad in (await _keypads(session, host, headers, _plain(address))).items():
        for category, (field, kind) in CATEGORIES.items():
            try:
                body = await _post(
                    session, host, "wonder/deviceInfo/v1/keypad/listKey", {"deviceID": keypad, "keyCategory": category}, headers
                )
            except AccountError as err:
                # Not every keypad knows every kind.
                _LOGGER.debug("No %s from SwitchBot: %s", field, err)
                continue

            for item in (body.get(field) if isinstance(body, dict) else None) or []:
                # Of a code the digits are in here too: nothing but the number and the name is looked at.
                name = item.get("name")

                if not isinstance(name, str) or not name.strip():
                    continue

                # A finger can have been read twice, with a number for each.
                for number in (item.get("id"), item.get("enhancedId")):
                    if isinstance(number, int) and 0 <= number <= 0xFF:
                        names[f"{keypad_id:02x}{kind:02x}{number:02x}"] = name.strip()

    return names


async def _keypads(session: aiohttp.ClientSession, host: str, headers: dict[str, str], lock: str) -> dict[int, str]:
    """The keypads of a lock: the number the lock has for them, and their address. The lock can be in any home of the account."""
    keypads: dict[int, str] = {}
    failed: AccountError | None = None

    for home in await _post(session, host, "groupshare/api/v2/group", {}, headers) or []:
        try:
            paired = await _post(
                session, host, "homepage/v1/lock/pairedDevices/detail", {"groupID": home["groupID"], "deviceID": lock}, headers
            )
        except AccountError as err:
            failed = err
            continue

        for item in paired or []:
            try:
                keypads[int(item["encryptKeyID"], 16)] = _plain(item["deviceID"])
            except (KeyError, TypeError, ValueError):
                continue

    if not keypads and failed is not None:
        raise failed

    return keypads


def _plain(address: str) -> str:
    return address.replace(":", "").replace("-", "").upper()


async def _post(
    session: aiohttp.ClientSession, host: str, path: str, data: dict[str, Any], headers: dict[str, str] | None = None
) -> Any:
    """What SwitchBot answers. Some answers have a statusCode and a body, others a resultCode and data."""
    try:
        async with session.post(
            f"https://{host}.{SWITCHBOT_APP_API_BASE_URL}/{path}", json=data, headers=headers, timeout=TIMEOUT
        ) as response:
            if response.status in (401, 403):
                raise LoginError(f"{path} was refused")

            if response.status > 299:
                raise AccountError(f"{path} gave HTTP {response.status}")

            answer = await response.json()
    except (aiohttp.ClientError, TimeoutError, ValueError) as err:
        raise AccountError(f"{path} could not be reached") from err

    if not isinstance(answer, dict) or answer.get("statusCode", answer.get("resultCode")) not in (100, 200):
        raise RefusedError(f"{path} gave an error")

    return answer.get("body", answer.get("data"))
