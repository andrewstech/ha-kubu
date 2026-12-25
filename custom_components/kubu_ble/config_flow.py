"""Config flow: get sensor keys from a Kubu account, or enter a dpKey by hand."""

from __future__ import annotations

import logging
from typing import Any

import voluptuous as vol

from homeassistant.components import bluetooth
from homeassistant.components.bluetooth import BluetoothServiceInfoBleak
from homeassistant.config_entries import SOURCE_IMPORT, ConfigFlow, ConfigFlowResult
from homeassistant.const import CONF_ADDRESS, CONF_EMAIL, CONF_NAME, CONF_PASSWORD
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

from .cloud import (
    KubuAuthError,
    KubuCloudError,
    KubuEmailNotVerified,
    KubuNode,
    async_fetch_nodes,
)
from .const import (
    CONF_DP_KEY,
    CONF_SENSOR_TYPE,
    CONF_SENSORS,
    CONF_SKIP_KEY_CHECK,
    DOMAIN,
    SENSOR_TYPES,
)
from .parser import (
    MANUFACTURER_ID,
    PAYLOAD_LEN,
    Frame,
    InvalidKey,
    decrypt,
    is_setup_advertisement,
    parse_key,
)

_LOGGER = logging.getLogger(__name__)

_TYPE_SELECTOR = SelectSelector(
    SelectSelectorConfig(
        options=list(SENSOR_TYPES),
        mode=SelectSelectorMode.DROPDOWN,
        translation_key=CONF_SENSOR_TYPE,
    )
)

_EMAIL_SELECTOR = TextSelector(
    TextSelectorConfig(type=TextSelectorType.EMAIL, autocomplete="username")
)
_PASSWORD_SELECTOR = TextSelector(
    TextSelectorConfig(type=TextSelectorType.PASSWORD, autocomplete="current-password")
)


def _default_name(address: str) -> str:
    return f"Kubu {address[-5:].replace(':', '')}"


def _payload(info: BluetoothServiceInfoBleak | None) -> bytes | None:
    if info is None:
        return None
    data = info.manufacturer_data.get(MANUFACTURER_ID)
    return bytes(data) if data and len(data) == PAYLOAD_LEN else None


class KubuBleConfigFlow(ConfigFlow, domain=DOMAIN):
    VERSION = 1

    def __init__(self) -> None:
        self._discovery: BluetoothServiceInfoBleak | None = None
        self._discovered: dict[str, BluetoothServiceInfoBleak] = {}
        self._nodes: dict[str, KubuNode] = {}

    def _validate(self, address: str, user_input: dict[str, Any]) -> dict[str, str]:
        try:
            key = parse_key(user_input[CONF_DP_KEY])
        except InvalidKey:
            return {CONF_DP_KEY: "invalid_key_format"}
        payload = _payload(
            bluetooth.async_last_service_info(self.hass, address, connectable=False)
        )
        if payload is None:
            return {}
        if is_setup_advertisement(payload, address):
            return {"base": "not_provisioned"}
        if not user_input.get(CONF_SKIP_KEY_CHECK) and not Frame.from_plain(
            decrypt(payload, key)
        ).plausible():
            return {CONF_DP_KEY: "wrong_key"}
        return {}

    def _create(self, address: str, user_input: dict[str, Any]) -> ConfigFlowResult:
        return self.async_create_entry(
            title=user_input.get(CONF_NAME) or _default_name(address),
            data={
                CONF_ADDRESS: address,
                CONF_DP_KEY: user_input[CONF_DP_KEY].strip().replace(" ", ""),
                CONF_SENSOR_TYPE: user_input[CONF_SENSOR_TYPE],
            },
        )

    @staticmethod
    def _key_schema(defaults: dict[str, Any]) -> dict:
        return {
            vol.Optional(CONF_NAME, default=defaults.get(CONF_NAME, "")): str,
            vol.Required(CONF_DP_KEY, default=defaults.get(CONF_DP_KEY, "")): str,
            vol.Required(
                CONF_SENSOR_TYPE, default=defaults.get(CONF_SENSOR_TYPE, "logic_9")
            ): _TYPE_SELECTOR,
            vol.Optional(
                CONF_SKIP_KEY_CHECK, default=defaults.get(CONF_SKIP_KEY_CHECK, False)
            ): bool,
        }

    # -- discovered by Home Assistant's bluetooth integration --------------
    async def async_step_bluetooth(
        self, discovery_info: BluetoothServiceInfoBleak
    ) -> ConfigFlowResult:
        await self.async_set_unique_id(discovery_info.address.upper())
        self._abort_if_unique_id_configured()
        self._discovery = discovery_info
        self.context["title_placeholders"] = {"address": discovery_info.address}
        return await self.async_step_bluetooth_confirm()

    async def async_step_bluetooth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        assert self._discovery is not None
        return self.async_show_menu(
            step_id="bluetooth_confirm",
            menu_options=["account", "manual_key"],
            description_placeholders={"address": self._discovery.address},
        )

    async def async_step_manual_key(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        assert self._discovery is not None
        address = self._discovery.address.upper()
        errors: dict[str, str] = {}
        if user_input is not None:
            errors = self._validate(address, user_input)
            if not errors:
                return self._create(address, user_input)
        return self.async_show_form(
            step_id="manual_key",
            data_schema=vol.Schema(self._key_schema(user_input or {})),
            description_placeholders={"address": address},
            errors=errors,
        )

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        return self.async_show_menu(step_id="user", menu_options=["account", "manual"])

    # -- keys fetched from the Kubu account --------------------------------
    async def async_step_account(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Sign in once to read the keys. The password isn't stored."""
        errors: dict[str, str] = {}
        if user_input is not None:
            try:
                nodes = await async_fetch_nodes(
                    async_get_clientsession(self.hass),
                    user_input[CONF_EMAIL].strip(),
                    user_input[CONF_PASSWORD],
                )
            except KubuEmailNotVerified:
                errors["base"] = "email_not_verified"
            except KubuAuthError:
                errors["base"] = "invalid_auth"
            except KubuCloudError as err:
                _LOGGER.warning("Couldn't read sensors from the Kubu account: %s", err)
                errors["base"] = "cannot_connect"
            else:
                return await self._async_account_nodes(nodes)
        return self.async_show_form(
            step_id="account",
            data_schema=vol.Schema(
                {
                    vol.Required(
                        CONF_EMAIL, default=(user_input or {}).get(CONF_EMAIL, "")
                    ): _EMAIL_SELECTOR,
                    vol.Required(CONF_PASSWORD): _PASSWORD_SELECTOR,
                }
            ),
            errors=errors,
        )

    async def _async_account_nodes(self, nodes: list[KubuNode]) -> ConfigFlowResult:
        if not nodes:
            return self.async_abort(reason="no_account_sensors")
        for node in nodes:
            if node.sensor_type not in SENSOR_TYPES:
                _LOGGER.warning(
                    "Kubu sensor %s has unsupported type %s; skipping it",
                    node.address,
                    node.sensor_type,
                )
        supported = {n.address: n for n in nodes if n.sensor_type in SENSOR_TYPES}
        if not supported:
            return self.async_abort(reason="unsupported_sensors")
        if self._discovery and self._discovery.address.upper() not in supported:
            return self.async_abort(reason="sensor_not_in_account")
        configured = self._async_current_ids(include_ignore=False)
        self._nodes = {a: n for a, n in supported.items() if a not in configured}
        renamed = self._async_update_names(supported)
        if not self._nodes:
            return self.async_abort(
                reason="names_updated" if renamed else "all_configured"
            )
        return await self.async_step_sensors()

    def _async_update_names(self, nodes: dict[str, KubuNode]) -> bool:
        """Rename sensors still named after their serial number or address."""
        renamed = False
        for entry in self._async_current_entries(include_ignore=False):
            node = nodes.get(entry.unique_id or "")
            if (
                node is None
                or not node.name
                or entry.title == node.name
                or entry.title not in (node.serial, _default_name(node.address))
            ):
                continue
            self.hass.config_entries.async_update_entry(entry, title=node.name)
            self.hass.config_entries.async_schedule_reload(entry.entry_id)
            renamed = True
        return renamed

    async def async_step_sensors(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Choose which of the account's sensors to add."""
        errors: dict[str, str] = {}
        if user_input is not None:
            chosen = [a for a in user_input[CONF_SENSORS] if a in self._nodes]
            if chosen:
                return await self._async_add_nodes(chosen)
            errors["base"] = "no_sensor_selected"
        return self.async_show_form(
            step_id="sensors",
            data_schema=vol.Schema(
                {
                    vol.Required(
                        CONF_SENSORS, default=list(self._nodes)
                    ): SelectSelector(
                        SelectSelectorConfig(
                            options=[
                                SelectOptionDict(
                                    value=a, label=f"{n.name or _default_name(a)} ({a})"
                                )
                                for a, n in self._nodes.items()
                            ],
                            multiple=True,
                            mode=SelectSelectorMode.LIST,
                        )
                    )
                }
            ),
            errors=errors,
        )

    async def _async_add_nodes(self, chosen: list[str]) -> ConfigFlowResult:
        # A flow can only create one entry, so the others get a flow of their own.
        first = chosen[0]
        if self._discovery and self._discovery.address.upper() in chosen:
            first = self._discovery.address.upper()
        await self.async_set_unique_id(first, raise_on_progress=False)
        self._abort_if_unique_id_configured()
        for address in chosen:
            if address != first:
                self.hass.async_create_task(
                    self.hass.config_entries.flow.async_init(
                        DOMAIN,
                        context={"source": SOURCE_IMPORT},
                        data=self._node_input(address),
                    )
                )
        return self._create(first, self._node_input(first))

    def _node_input(self, address: str) -> dict[str, Any]:
        node = self._nodes[address]
        return {
            CONF_ADDRESS: address,
            CONF_NAME: node.name,
            CONF_DP_KEY: node.dp_key,
            CONF_SENSOR_TYPE: node.sensor_type,
        }

    async def async_step_import(self, import_data: dict[str, Any]) -> ConfigFlowResult:
        """Add one more sensor picked in the sensors step."""
        address = import_data[CONF_ADDRESS]
        await self.async_set_unique_id(address, raise_on_progress=False)
        self._abort_if_unique_id_configured()
        return self._create(address, import_data)

    # -- key entered by hand -----------------------------------------------
    async def async_step_manual(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            address = user_input[CONF_ADDRESS].upper()
            await self.async_set_unique_id(address, raise_on_progress=False)
            self._abort_if_unique_id_configured()
            errors = self._validate(address, user_input)
            if not errors:
                return self._create(address, user_input)

        configured = self._async_current_ids(include_ignore=False)
        for info in bluetooth.async_discovered_service_info(self.hass, connectable=False):
            address = info.address.upper()
            if address not in configured and _payload(info) is not None:
                self._discovered[address] = info
        if not self._discovered:
            return self.async_abort(reason="no_devices_found")

        schema = {
            vol.Required(CONF_ADDRESS): vol.In(
                {
                    addr: f"{addr} ({info.name or 'Kubu'}, {info.rssi} dBm)"
                    for addr, info in self._discovered.items()
                }
            ),
            **self._key_schema(user_input or {}),
        }
        return self.async_show_form(
            step_id="manual", data_schema=vol.Schema(schema), errors=errors
        )
