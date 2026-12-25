"""Event entity for SureShield vibration alerts."""

from __future__ import annotations

from homeassistant.components.event import EventEntity
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import KubuConfigEntry
from .entity import KubuEntity


async def async_setup_entry(
    hass: HomeAssistant, entry: KubuConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    device = entry.runtime_data
    if device.sensor_class != "door":
        async_add_entities([KubuVibrationEvent(device, "vibration")])


class KubuVibrationEvent(KubuEntity, EventEntity):
    _attr_event_types = ["vibration"]

    @property
    def available(self) -> bool:
        return self._device.available

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        self.async_on_remove(self._device.async_add_event_listener(self._handle))

    @callback
    def _handle(self, event_type: str, attrs: dict) -> None:
        self._trigger_event(event_type, attrs)
        self.async_write_ha_state()
