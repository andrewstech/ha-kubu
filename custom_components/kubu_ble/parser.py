"""Decoder for Kubu Smart BLE sensor advertisements.

Pure Python (no Home Assistant imports) so it can be unit tested on its own.
Ported from the Kubu Smart Android app 8.0.10 (BLEScannerService).
"""

from __future__ import annotations

from dataclasses import dataclass, field

from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

MANUFACTURER_ID = 3535  # 0x0DCF
PAYLOAD_LEN = 16
FRAME_STATUS = 0x10  # "live" status frame; the app only raises alerts on these
FRAME_PERIODIC = 0x20  # routine repeat of the status, about every 30 s
SETUP_MARKER = 0x0F  # plaintext advertisement of a sensor that is not provisioned yet

SENSOR_CLASS_DOOR = "door"

STATE_OPEN = "open"
STATE_CLOSED = "closed"
STATE_SECURE = "secure"
STATE_LOCKED = "locked"
STATE_UNLOCKED = "unlocked"
STATE_TILT = "tilt"
STATE_TAMPERED = "tampered"
STATE_UNKNOWN = "unknown"
STATES = [
    STATE_OPEN,
    STATE_CLOSED,
    STATE_SECURE,
    STATE_LOCKED,
    STATE_UNLOCKED,
    STATE_TILT,
    STATE_TAMPERED,
    STATE_UNKNOWN,
]

BATTERY_GOOD = "good"
BATTERY_LOW = "low"
BATTERY_CRITICAL = "critical"
BATTERY_UNKNOWN = "unknown"
BATTERY_LEVELS = [BATTERY_GOOD, BATTERY_LOW, BATTERY_CRITICAL, BATTERY_UNKNOWN]

SUPPORTED_LOGIC = (2, 3, 4, 5, 8, 9, 10, 11, 12, 40, 41)

# Logic 9 / 10 lookup tables (value = status word & 0xFF).
_L9_SECURE = {253, 189, 245, 181, 213, 149, 229, 165, 173}
_L9_TILT_FIXED = {247, 183, 231, 167, 219, 155, 217, 153, 251, 187, 249, 185}
_L9_OPEN = {235, 171, 234, 170, 233, 169, 239, 175, 237, 191, 255}
_L10_SECURE = {235, 171, 234, 170, 233, 169, 239, 175, 237, 173, 191}
_L10_TILT_FIXED = {183, 231, 167, 219, 155, 217, 153, 251, 187, 249, 185}
_L10_OPEN = {253, 189, 245, 181, 213, 149, 229, 165, 247, 255}
_TILT_MOVABLE = {
    215, 151, 223, 159, 246, 182, 230, 166, 214,
    150, 222, 158, 254, 190, 218, 154, 250, 186,
}


class InvalidKey(ValueError):
    """The dpKey is not 32 hex characters."""


def parse_key(key_hex: str) -> bytes:
    """Turn a dpKey hex string into 16 key bytes."""
    cleaned = key_hex.strip().replace(" ", "").replace(":", "")
    try:
        key = bytes.fromhex(cleaned)
    except ValueError as err:
        raise InvalidKey("key is not hex") from err
    if len(key) != 16:
        raise InvalidKey("key must be 16 bytes (32 hex characters)")
    return key


def decrypt(payload: bytes, key: bytes) -> bytes:
    """AES-128-ECB decrypt one 16-byte advertisement payload."""
    if len(payload) != PAYLOAD_LEN:
        raise ValueError(f"payload must be {PAYLOAD_LEN} bytes, got {len(payload)}")
    dec = Cipher(algorithms.AES(key), modes.ECB()).decryptor()
    return dec.update(payload) + dec.finalize()


def encrypt(plain: bytes, key: bytes) -> bytes:
    """AES-128-ECB encrypt (used by tests)."""
    enc = Cipher(algorithms.AES(key), modes.ECB()).encryptor()
    return enc.update(plain) + enc.finalize()


def mac_to_bytes(address: str) -> bytes:
    return bytes.fromhex(address.replace(":", "").replace("-", ""))


def is_setup_advertisement(payload: bytes, address: str | None = None) -> bool:
    """True if this is the plaintext advert of an unprovisioned sensor."""
    if len(payload) != PAYLOAD_LEN or payload[0] != SETUP_MARKER:
        return False
    if address is None:
        return True
    return payload[10:16] == mac_to_bytes(address)


@dataclass
class Frame:
    """Fields of a decrypted 16-byte block."""

    raw: bytes
    frame_type: int
    battery_mv: int
    status_word: int
    event: int

    @classmethod
    def from_plain(cls, plain: bytes) -> "Frame":
        return cls(
            raw=plain,
            frame_type=plain[0],
            battery_mv=int.from_bytes(plain[2:4], "big"),
            status_word=int.from_bytes(plain[8:10], "big"),
            event=plain[10],
        )

    @property
    def is_status(self) -> bool:
        return self.frame_type == FRAME_STATUS

    @property
    def vibration_level(self) -> int | None:
        """SureShield vibration level (1 or 2) on status frames, else None."""
        if not self.is_status:
            return None
        return {0x10: 1, 0x20: 2}.get(self.event)

    def plausible(self) -> bool:
        """Rough check that the key was right (used during setup)."""
        return self.frame_type in (FRAME_STATUS, FRAME_PERIODIC) and (
            self.battery_mv == 0 or 1500 <= self.battery_mv <= 3700
        )


def _bitfield_state(value: int, mirrored: bool) -> str:
    """Logic 4/11 (mirrored=True) and 5/12 (mirrored=False)."""
    s = value & 0x3F
    a = s & 3
    b = (s >> 2) & 3
    c = (s >> 4) & 3
    if s in (42, 21):
        return STATE_TAMPERED
    if s == 63:
        return STATE_OPEN
    if mirrored:
        a, c = c, a
    # Non-mirrored table (logic 5 / 12).
    if a == 3 and b != 3 and c != 3:
        return STATE_SECURE
    if a == 3 and b == 3 and c != 3:
        return STATE_SECURE
    if c == 3 or a != 3:
        return STATE_CLOSED
    return STATE_TAMPERED


@dataclass
class SensorDecoder:
    """Turns frames into states. Keeps the per-sensor memory the app keeps."""

    logic: int
    sensor_class: str = ""
    tilt_movable: bool = False
    battery_level: str = BATTERY_UNKNOWN
    _seen_battery: bool = field(default=False, repr=False)

    def state(self, frame: Frame) -> str:
        v = frame.status_word
        if self.sensor_class == SENSOR_CLASS_DOOR:
            return {
                0xFF01: STATE_UNLOCKED,
                0xFF10: STATE_LOCKED,
                0xFF11: STATE_OPEN,
                0xFFFF: STATE_TAMPERED,
            }.get(v, STATE_UNKNOWN)

        logic = self.logic
        if logic in (2, 3):
            return STATE_OPEN if (v & 0x3F) in (55, 59, 63) else STATE_CLOSED
        if logic in (4, 11):
            return _bitfield_state(v, mirrored=True)
        if logic in (5, 12):
            return _bitfield_state(v, mirrored=False)
        if logic == 8:
            s = v & 0x3F
            if s in (42, 43, 46):
                return STATE_LOCKED
            if s in (58, 59, 62):
                return STATE_CLOSED
            return STATE_OPEN if s == 63 else STATE_TAMPERED
        if logic in (9, 10):
            secure, fixed, opened = (
                (_L9_SECURE, _L9_TILT_FIXED, _L9_OPEN)
                if logic == 9
                else (_L10_SECURE, _L10_TILT_FIXED, _L10_OPEN)
            )
            s = v & 0xFF
            if s == 255 and self.tilt_movable:
                return STATE_TILT
            if s in secure:
                self.tilt_movable = False
                return STATE_SECURE
            if s in _TILT_MOVABLE:
                self.tilt_movable = True
                return STATE_TILT
            if s in fixed:
                self.tilt_movable = False
                return STATE_TILT
            return STATE_OPEN if s in opened else STATE_TAMPERED
        if logic in (40, 41):
            return {1: STATE_OPEN, 2: STATE_CLOSED, 3: STATE_SECURE}.get(
                v & 0xFF, STATE_UNKNOWN
            )
        return STATE_UNKNOWN

    def battery(self, frame: Frame) -> str:
        """Battery level with the app's hysteresis (once low, stays low until > 2600 mV)."""
        mv = frame.battery_mv
        prev = self.battery_level
        weak = prev in (BATTERY_LOW, BATTERY_CRITICAL)
        if mv == 0:
            level = BATTERY_UNKNOWN
        elif mv <= 2134:
            level = BATTERY_CRITICAL
        elif mv < 2181:
            level = BATTERY_CRITICAL if prev == BATTERY_CRITICAL else BATTERY_LOW
        elif mv <= 2600:
            level = prev if weak else BATTERY_GOOD
        else:
            level = BATTERY_GOOD
        self.battery_level = level
        return level
