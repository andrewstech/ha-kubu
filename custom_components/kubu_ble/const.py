"""Constants for the Kubu Smart BLE integration."""

DOMAIN = "kubu_ble"

CONF_DP_KEY = "dp_key"
CONF_SENSOR_TYPE = "sensor_type"
CONF_SENSORS = "sensors"
CONF_SKIP_KEY_CHECK = "skip_key_check"

# Sensor type option -> (sensorClass, logic). "door" = Kubu Smart Door sensor
# (bleNodes.sensorClass == "door"); the rest follow bleNodes.type.
SENSOR_TYPE_DOOR = "door"
SENSOR_TYPES: dict[str, tuple[str, int]] = {
    SENSOR_TYPE_DOOR: ("door", 0),
    **{f"logic_{n}": ("", n) for n in (2, 3, 4, 5, 8, 9, 10, 11, 12, 40, 41)},
}

SIGNAL_UPDATE = f"{DOMAIN}_update_{{}}"
