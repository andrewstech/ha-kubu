"""Base entity for Kubu sensors."""

from __future__ import annotations

from homeassistant.helpers.device_registry import CONNECTION_BLUETOOTH, DeviceInfo
from homeassistant.helpers.entity import Entity

from .const import DOMAIN
from .device import KubuDevice


class KubuEntity(Entity):
    _attr_has_entity_name = True
    _attr_should_poll = False

    def __init__(self, device: KubuDevice, key: str) -> None:
        self._device = device
        self._attr_unique_id = f"{device.address}_{key}"
        self._attr_translation_key = key
        model = (
            "Smart Door sensor"
            if device.sensor_class == "door"
            else f"BLE sensor (logic {device.logic})"
        )
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, device.address)},
            connections={(CONNECTION_BLUETOOTH, device.address)},
            manufacturer="Kubu",
            model=model,
            name=device.entry.title,
        )

    @property
    def available(self) -> bool:
        return self._device.available and self._device.state is not None

    async def async_added_to_hass(self) -> None:
        self.async_on_remove(self._device.async_add_listener(self.async_write_ha_state))
