"""Tests for the Kubu BLE decoder. Run: python -m unittest discover -s tests"""

import importlib.util
from pathlib import Path
import sys
import unittest

_PATH = Path(__file__).resolve().parents[1] / "custom_components" / "kubu_ble" / "parser.py"
_spec = importlib.util.spec_from_file_location("kubu_parser", _PATH)
p = importlib.util.module_from_spec(_spec)
sys.modules["kubu_parser"] = p  # dataclasses looks the module up
_spec.loader.exec_module(p)

KEY_HEX = "00112233445566778899AABBCCDDEEFF"
KEY = p.parse_key(KEY_HEX)
MAC = "C0:FF:EE:12:34:56"


def frame(status_word=0, battery_mv=2900, frame_type=0x10, event=0):
    b = bytearray(16)
    b[0] = frame_type
    b[2:4] = battery_mv.to_bytes(2, "big")
    b[8:10] = status_word.to_bytes(2, "big")
    b[10] = event
    return bytes(b)


# Expected state for each value of the low 6 status bits:
# c = closed, s = secure, t = tampered, o = open.
LOGIC_4_11 = "ccccccccccccccccccccctcccccccccccccccccccctcccccssscssscssscssso"
LOGIC_5_12 = "cccscccscccscccscccsctcscccscccscccscccscctscccsccccccccccccccco"
LETTERS = {"c": "closed", "s": "secure", "t": "tampered", "o": "open"}


class TestCrypto(unittest.TestCase):
    def test_round_trip(self):
        plain = frame(status_word=0xFF10)
        self.assertEqual(p.decrypt(p.encrypt(plain, KEY), KEY), plain)

    def test_key_parsing(self):
        self.assertEqual(p.parse_key("00 11 22 33 44 55 66 77 88 99 aa bb cc dd ee ff"), KEY)
        with self.assertRaises(p.InvalidKey):
            p.parse_key("1234")
        with self.assertRaises(p.InvalidKey):
            p.parse_key("zz" * 16)

    def test_setup_advert(self):
        adv = bytes([0x0F, 2]) + b"\xff" * 8 + p.mac_to_bytes(MAC)
        self.assertTrue(p.is_setup_advertisement(adv, MAC))
        self.assertFalse(p.is_setup_advertisement(adv, "11:22:33:44:55:66"))
        self.assertFalse(p.is_setup_advertisement(p.encrypt(frame(), KEY), MAC))


class TestFrame(unittest.TestCase):
    def test_fields(self):
        f = p.Frame.from_plain(frame(status_word=0x00ED, battery_mv=2950, event=0x20))
        self.assertEqual((f.frame_type, f.battery_mv, f.status_word), (0x10, 2950, 0xED))
        self.assertEqual(f.vibration_level, 2)
        self.assertTrue(f.plausible())

    def test_periodic_frame_passes_the_key_check(self):
        f = p.Frame.from_plain(frame(frame_type=0x20, event=0x10))
        self.assertTrue(f.plausible())
        self.assertIsNone(f.vibration_level)  # alerts only count on live frames

    def test_wrong_key_is_rejected(self):
        wrong = p.parse_key("FF" * 16)
        f = p.Frame.from_plain(p.decrypt(p.encrypt(frame(), KEY), wrong))
        self.assertFalse(f.plausible())


class TestStates(unittest.TestCase):
    def state(self, logic, v, cls=""):
        return p.SensorDecoder(logic=logic, sensor_class=cls).state(
            p.Frame.from_plain(frame(status_word=v))
        )

    def test_bitfield_logics(self):
        for logics, table in (((4, 11), LOGIC_4_11), ((5, 12), LOGIC_5_12)):
            for v in range(0x100):  # the top two bits are ignored
                for logic in logics:
                    with self.subTest(logic=logic, v=v):
                        self.assertEqual(self.state(logic, 0xFF00 | v), LETTERS[table[v & 0x3F]])

    def test_window_2_3(self):
        for logic in (2, 3):
            self.assertEqual(self.state(logic, 55), "open")
            self.assertEqual(self.state(logic, 0x3F), "open")
            self.assertEqual(self.state(logic, 0x2A), "closed")

    def test_logic8(self):
        self.assertEqual(self.state(8, 42), "locked")
        self.assertEqual(self.state(8, 62), "closed")
        self.assertEqual(self.state(8, 63), "open")
        self.assertEqual(self.state(8, 0), "tampered")

    def test_door(self):
        for v, want in ((0xFF01, "unlocked"), (0xFF10, "locked"), (0xFF11, "open"),
                        (0xFFFF, "tampered"), (0x1234, "unknown")):
            self.assertEqual(self.state(0, v, "door"), want)

    def test_logic40_41(self):
        for logic in (40, 41):
            self.assertEqual(self.state(logic, 0x0001), "open")
            self.assertEqual(self.state(logic, 0x0002), "closed")
            self.assertEqual(self.state(logic, 0x0003), "secure")
            self.assertEqual(self.state(logic, 0x0009), "unknown")

    def test_logic9_tilt_memory(self):
        d = p.SensorDecoder(logic=9)
        st = lambda v: d.state(p.Frame.from_plain(frame(status_word=v)))
        self.assertEqual(st(253), "secure")
        self.assertEqual(st(255), "open")        # not tilt-movable yet
        self.assertEqual(st(215), "tilt")        # sets tilt-movable
        self.assertEqual(st(255), "tilt")        # 255 now means tilt
        self.assertEqual(st(247), "tilt")        # fixed tilt clears flag
        self.assertEqual(st(255), "open")
        self.assertEqual(st(0), "tampered")

    def test_logic10_is_swapped(self):
        self.assertEqual(self.state(10, 235), "secure")
        self.assertEqual(self.state(10, 253), "open")
        self.assertEqual(self.state(9, 235), "open")
        self.assertEqual(self.state(9, 253), "secure")

    def test_unsupported_logic(self):
        self.assertEqual(self.state(99, 0), "unknown")


class TestBattery(unittest.TestCase):
    def test_levels_with_hysteresis(self):
        seqs = [
            [(3000, "good"), (2500, "good"), (2150, "low"), (2100, "critical"),
             (2150, "critical"), (2300, "critical"), (2600, "critical"), (2601, "good"), (2300, "good")],
            [(0, "unknown"), (2181, "good"), (2180, "low"), (2590, "low"), (2700, "good")],
            [(2134, "critical"), (2135, "critical"), (0, "unknown"), (2135, "low")],
        ]
        for seq in seqs:
            d = p.SensorDecoder(logic=9)
            for mv, want in seq:
                got = d.battery(p.Frame.from_plain(frame(battery_mv=mv)))
                self.assertEqual(got, want, f"{mv} in {seq}")


if __name__ == "__main__":
    unittest.main()
