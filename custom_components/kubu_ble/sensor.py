"""Sensor entities: state, battery, signal."""

from __future__ import annotations

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorStateClass,
)
from homeassistant.const import (
    SIGNAL_STRENGTH_DECIBELS_MILLIWATT,
    EntityCategory,
    UnitOfElectricPotential,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import KubuConfigEntry
from .entity import KubuEntity
from .parser import BATTERY_LEVELS, STATES


async def async_setup_entry(
    hass: HomeAssistant, entry: KubuConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    device = entry.runtime_data
    async_add_entities(
        [
            KubuStatusSensor(device, "status"),
            KubuBatteryLevelSensor(device, "battery_level"),
            KubuBatteryVoltageSensor(device, "battery_voltage"),
            KubuRssiSensor(device, "signal_strength"),
        ]
    )


class KubuStatusSensor(KubuEntity, SensorEntity):
    _attr_device_class = SensorDeviceClass.ENUM
    _attr_options = STATES

    @property
    def native_value(self) -> str | None:
        return self._device.state.status if self._device.state else None

    @property
    def extra_state_attributes(self) -> dict:
        st = self._device.state
        return {"frame": st.raw_hex, "frame_type": st.frame_type} if st else {}


class KubuBatteryLevelSensor(KubuEntity, SensorEntity):
    _attr_device_class = SensorDeviceClass.ENUM
    _attr_options = BATTERY_LEVELS

    @property
    def native_value(self) -> str | None:
        return self._device.state.battery_level if self._device.state else None


class KubuBatteryVoltageSensor(KubuEntity, SensorEntity):
    _attr_device_class = SensorDeviceClass.VOLTAGE
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_native_unit_of_measurement = UnitOfElectricPotential.VOLT
    _attr_suggested_display_precision = 2
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    @property
    def native_value(self) -> float | None:
        st = self._device.state
        if st is None or st.battery_mv == 0:
            return None
        return st.battery_mv / 1000


class KubuRssiSensor(KubuEntity, SensorEntity):
    _attr_device_class = SensorDeviceClass.SIGNAL_STRENGTH
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_native_unit_of_measurement = SIGNAL_STRENGTH_DECIBELS_MILLIWATT
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_entity_registry_enabled_default = False

    @property
    def available(self) -> bool:
        return self._device.available

    @property
    def native_value(self) -> int | None:
        return self._device.rssi
