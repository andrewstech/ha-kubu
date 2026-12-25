"""Listens for one Kubu sensor's advertisements and keeps its decoded state."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
import logging

from homeassistant.components import bluetooth
from homeassistant.components.bluetooth import (
    BluetoothCallbackMatcher,
    BluetoothChange,
    BluetoothScanningMode,
    BluetoothServiceInfoBleak,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_ADDRESS
from homeassistant.core import HomeAssistant, callback

from .const import CONF_DP_KEY, CONF_SENSOR_TYPE, SENSOR_TYPES
from .parser import (
    MANUFACTURER_ID,
    PAYLOAD_LEN,
    Frame,
    SensorDecoder,
    decrypt,
    is_setup_advertisement,
    parse_key,
)

_LOGGER = logging.getLogger(__name__)

# The advertisement itself only holds the sensor's name. The status is in the
# scan response, which a scanner only gets while it scans actively. Ask for that
# as often as Home Assistant allows (60 s, 35 s at most per scan), leaving the
# scanners some passive time. A scanner set to Active hears every update.
ACTIVE_SCAN_INTERVAL = 60.0
ACTIVE_SCAN_DURATION = 30.0


@dataclass
class KubuState:
    status: str
    battery_level: str
    battery_mv: int
    frame_type: int
    raw_hex: str


class KubuDevice:
    """One configured sensor."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        self.hass = hass
        self.entry = entry
        self.address: str = entry.data[CONF_ADDRESS].upper()
        self.sensor_type: str = entry.data[CONF_SENSOR_TYPE]
        sensor_class, logic = SENSOR_TYPES[self.sensor_type]
        self.sensor_class = sensor_class
        self.logic = logic
        self._key = parse_key(entry.data[CONF_DP_KEY])
        self._decoder = SensorDecoder(logic=logic, sensor_class=sensor_class)
        self.state: KubuState | None = None
        self.rssi: int | None = None
        self.available = False
        self._last_payload: bytes | None = None
        self._listeners: list[Callable[[], None]] = []
        self._event_listeners: list[Callable[[str, dict], None]] = []
        self._warned_setup = False
        self._replaying = False

    # -- listener plumbing -------------------------------------------------
    @callback
    def async_add_listener(self, cb: Callable[[], None]) -> Callable[[], None]:
        self._listeners.append(cb)
        return lambda: self._listeners.remove(cb)

    @callback
    def async_add_event_listener(
        self, cb: Callable[[str, dict], None]
    ) -> Callable[[], None]:
        self._event_listeners.append(cb)
        return lambda: self._event_listeners.remove(cb)

    @callback
    def _notify(self) -> None:
        for cb in list(self._listeners):
            cb()

    # -- bluetooth ---------------------------------------------------------
    @callback
    def async_start(self) -> None:
        # Registering replays Home Assistant's cached advertisement, as does the
        # explicit lookup below. Take the state from it, but don't fire events:
        # a cached vibration already happened before this restart or reload.
        self._replaying = True
        try:
            self._async_subscribe()
        finally:
            self._replaying = False

    @callback
    def _async_subscribe(self) -> None:
        self.entry.async_on_unload(
            bluetooth.async_register_callback(
                self.hass,
                self._async_handle_advertisement,
                BluetoothCallbackMatcher(
                    address=self.address,
                    manufacturer_id=MANUFACTURER_ID,
                    connectable=False,
                ),
                BluetoothScanningMode.ACTIVE,
                scan_interval=ACTIVE_SCAN_INTERVAL,
                scan_duration=ACTIVE_SCAN_DURATION,
            )
        )
        self.entry.async_on_unload(
            bluetooth.async_track_unavailable(
                self.hass, self._async_unavailable, self.address, connectable=False
            )
        )
        # Use the last advertisement HA already has, if any.
        if info := bluetooth.async_last_service_info(
            self.hass, self.address, connectable=False
        ):
            self._async_handle_advertisement(info, BluetoothChange.ADVERTISEMENT)

    @callback
    def _async_unavailable(self, _info: BluetoothServiceInfoBleak) -> None:
        self.available = False
        self._notify()

    @callback
    def _async_handle_advertisement(
        self, info: BluetoothServiceInfoBleak, _change: BluetoothChange
    ) -> None:
        payload = info.manufacturer_data.get(MANUFACTURER_ID)
        if payload is None or len(payload) != PAYLOAD_LEN:
            return
        self.rssi = info.rssi
        self.available = True

        if payload == self._last_payload:
            self._notify()  # RSSI / availability only
            return
        self._last_payload = payload

        if is_setup_advertisement(payload, self.address):
            if not self._warned_setup:
                _LOGGER.warning(
                    "Kubu sensor %s is in setup mode (not provisioned); "
                    "add it in the Kubu app first",
                    self.address,
                )
                self._warned_setup = True
            self._notify()
            return

        frame = Frame.from_plain(decrypt(bytes(payload), self._key))
        status = self._decoder.state(frame)
        battery = self._decoder.battery(frame)
        _LOGGER.debug(
            "%s: frame=%s status=%s battery=%dmV (%s)",
            self.address,
            frame.raw.hex(),
            status,
            frame.battery_mv,
            battery,
        )
        self.state = KubuState(
            status=status,
            battery_level=battery,
            battery_mv=frame.battery_mv,
            frame_type=frame.frame_type,
            raw_hex=frame.raw.hex(),
        )
        if not self._replaying and (level := frame.vibration_level) is not None:
            for cb in list(self._event_listeners):
                cb("vibration", {"level": level})
        self._notify()
