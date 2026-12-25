"""Kubu Smart BLE sensors, decoded locally from their advertisements."""

from __future__ import annotations

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant

from .device import KubuDevice

PLATFORMS = [Platform.BINARY_SENSOR, Platform.EVENT, Platform.SENSOR]

type KubuConfigEntry = ConfigEntry[KubuDevice]


async def async_setup_entry(hass: HomeAssistant, entry: KubuConfigEntry) -> bool:
    device = KubuDevice(hass, entry)
    entry.runtime_data = device
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    device.async_start()
    return True


async def async_unload_entry(hass: HomeAssistant, entry: KubuConfigEntry) -> bool:
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
