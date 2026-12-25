"""Binary sensors: open/closed, lock, tamper."""

from __future__ import annotations

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import KubuConfigEntry
from .entity import KubuEntity
from .parser import (
    STATE_CLOSED,
    STATE_LOCKED,
    STATE_OPEN,
    STATE_SECURE,
    STATE_TAMPERED,
    STATE_TILT,
    STATE_UNLOCKED,
)

# Which states mean "open" / "closed" for the opening sensor. "tilt" is a
# tilted (ajar) window, so it counts as open. Tampered/unknown -> no value.
_OPEN = {STATE_OPEN, STATE_TILT}
_CLOSED = {STATE_CLOSED, STATE_SECURE, STATE_LOCKED, STATE_UNLOCKED}


async def async_setup_entry(
    hass: HomeAssistant, entry: KubuConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    device = entry.runtime_data
    entities: list[BinarySensorEntity] = [
        KubuOpeningSensor(device, "opening"),
        KubuTamperSensor(device, "tamper"),
    ]
    if device.sensor_class == "door" or device.logic == 8:
        entities.append(KubuLockSensor(device, "lock"))
    async_add_entities(entities)


class KubuOpeningSensor(KubuEntity, BinarySensorEntity):
    @property
    def device_class(self) -> BinarySensorDeviceClass:
        if self._device.sensor_class == "door" or self._device.logic == 8:
            return BinarySensorDeviceClass.DOOR
        return BinarySensorDeviceClass.WINDOW

    @property
    def is_on(self) -> bool | None:
        st = self._device.state
        if st is None:
            return None
        if st.status in _OPEN:
            return True
        if st.status in _CLOSED:
            return False
        return None


class KubuTamperSensor(KubuEntity, BinarySensorEntity):
    _attr_device_class = BinarySensorDeviceClass.TAMPER

    @property
    def is_on(self) -> bool | None:
        st = self._device.state
        return None if st is None else st.status == STATE_TAMPERED


class KubuLockSensor(KubuEntity, BinarySensorEntity):
    """On = unlocked (Home Assistant's lock device class convention)."""

    _attr_device_class = BinarySensorDeviceClass.LOCK

    @property
    def is_on(self) -> bool | None:
        st = self._device.state
        if st is None:
            return None
        if st.status == STATE_LOCKED:
            return False
        # Logic 8 has no "unlocked" status: it reports "closed" when shut but not locked.
        if st.status in (STATE_UNLOCKED, STATE_OPEN, STATE_CLOSED):
            return True
        return None
