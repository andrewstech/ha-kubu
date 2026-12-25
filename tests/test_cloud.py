"""Tests for the Kubu account lookup. Run: python -m unittest discover -s tests"""

import importlib.util
from pathlib import Path
import sys
import unittest

import aiohttp

_PATH = Path(__file__).resolve().parents[1] / "custom_components" / "kubu_ble" / "cloud.py"
_spec = importlib.util.spec_from_file_location("kubu_cloud", _PATH)
c = importlib.util.module_from_spec(_spec)
sys.modules["kubu_cloud"] = c  # dataclasses looks the module up
_spec.loader.exec_module(c)

KEY = "00112233445566778899aabbccddeeff"


def node(**kw):
    return {"sNo": "C0FFEE123456", "dpKey": KEY, "type": 9, "class": "window", "name": "Kitchen", **kw}


class FakeResponse:
    def __init__(self, status, body):
        self.status, self._body = status, body

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    async def json(self, content_type=None):
        if isinstance(self._body, Exception):
            raise self._body
        return self._body


class FakeSession:
    """Answers /oauth/login and /view/rooms (per homeId)."""

    def __init__(self, login, rooms=None):
        self.login, self.rooms, self.calls = login, rooms or {}, []

    def request(self, method, url, **kw):
        self.calls.append((method, url, kw))
        answer = self.login if url.endswith("/oauth/login") else self.rooms[kw["params"]["homeId"]]
        if isinstance(answer, Exception):
            raise answer
        return FakeResponse(*answer)


def login(*homes):
    return 200, {"idToken": "TOKEN", "homes": [{"id": h} for h in homes]}


class TestParse(unittest.TestCase):
    def test_fields(self):
        (n,) = c.parse_nodes({"bleNodes": [node()]})
        self.assertEqual(n, c.KubuNode("C0:FF:EE:12:34:56", KEY, "logic_9", "Kitchen", "Kitchen"))

    def test_door(self):
        for kw in ({"class": "door"}, {"class": None, "sensorClass": "door"}):
            (n,) = c.parse_nodes({"bleNodes": [node(**kw)]})
            self.assertEqual(n.sensor_type, "door")

    def test_mac_falls_back_to_node_mac(self):
        (n,) = c.parse_nodes({"bleNodes": [node(sNo="AVR001", nodeMac="aa:bb:cc:dd:ee:ff")]})
        self.assertEqual(n.address, "AA:BB:CC:DD:EE:FF")

    def test_unusable_nodes_are_skipped(self):
        bad = [node(dpKey=None), node(dpKey="xyz"), node(sNo=None), None]
        self.assertEqual(c.parse_nodes({"bleNodes": bad}), [])
        self.assertEqual(c.parse_nodes({"bleNodes": None}), [])

    def names(self, nodes, **dashboard):
        return [n.name for n in c.parse_nodes({"bleNodes": nodes, **dashboard})]

    def test_name_comes_from_the_door_or_window(self):
        a = node(id="n1", name="AVR1", entityId="e1")
        b = node(id="n2", name="AVR2", entityId=None)
        d = node(id="n3", name="AVR3", entityId="gone")
        self.assertEqual(
            self.names(
                [a, b, d],
                entities=[{"id": "e1", "name": " Front door ", "nodes": None}],
                ungroupedEntities=[{"id": "e2", "name": "Shed", "nodes": ["n2"]}],
            ),
            ["Front door", "Shed", "AVR3"],
        )
        self.assertEqual(c.parse_nodes({"bleNodes": [a]})[0].serial, "AVR1")

    def test_room_is_added_when_names_repeat(self):
        self.assertEqual(
            self.names(
                [node(name=f"AVR{i}", entityId=f"e{i}") for i in range(3)],
                entities=[
                    {"id": "e0", "name": "Window 1", "roomId": "r1"},
                    {"id": "e1", "name": "Window 1"},
                    {"id": "e2", "name": "Back door", "roomId": "r1"},
                ],
                rooms=[{"id": "r1", "name": "Kitchen"}, {"id": "r2", "name": "Lounge", "entities": ["e1"]}],
            ),
            ["Kitchen Window 1", "Lounge Window 1", "Back door"],
        )

    def test_two_sensors_on_one_door(self):
        nodes = [node(name="AVR1", entityId="e"), node(name="AVR2", entityId="e")]
        self.assertEqual(
            self.names(nodes, entities=[{"id": "e", "name": "Door"}]), ["Door AVR1", "Door AVR2"]
        )

    def test_not_a_dashboard(self):
        with self.assertRaises(c.KubuCloudError):
            c.parse_nodes([])


class TestFetch(unittest.IsolatedAsyncioTestCase):
    async def fetch(self, session):
        return await c.async_fetch_nodes(session, "me@example.com", "pw")

    async def test_all_homes(self):
        s = FakeSession(
            login("h1", "h2"),
            {
                "h1": (200, {"bleNodes": [node()]}),
                "h2": (200, {"bleNodes": [node(), node(sNo="C0FFEE000001")]}),
            },
        )
        nodes = await self.fetch(s)
        self.assertEqual([n.address for n in nodes], ["C0:FF:EE:12:34:56", "C0:FF:EE:00:00:01"])
        self.assertEqual(s.calls[0][2]["json"], {"email": "me@example.com", "password": "pw"})
        self.assertEqual(s.calls[1][2]["headers"], {"Authorization": "Bearer TOKEN"})

    async def test_one_home_failing_is_not_fatal(self):
        s = FakeSession(login("h1", "h2"), {"h1": (403, {}), "h2": (200, {"bleNodes": [node()]})})
        self.assertEqual(len(await self.fetch(s)), 1)

    async def test_every_home_failing(self):
        with self.assertRaises(c.KubuCloudError):
            await self.fetch(FakeSession(login("h1"), {"h1": (500, None)}))

    async def test_login_errors(self):
        cases = [
            ((401, {"code": 1005}), c.KubuAuthError),
            ((400, {"message": "Invalid request body"}), c.KubuAuthError),
            ((401, {"code": 1141}), c.KubuEmailNotVerified),
            ((401, {"error": {"code": 1141}}), c.KubuEmailNotVerified),
            ((500, None), c.KubuCloudError),
            ((200, ValueError()), c.KubuCloudError),
            ((200, {}), c.KubuCloudError),
            (aiohttp.ClientConnectionError("x"), c.KubuCloudError),
            (TimeoutError(), c.KubuCloudError),
        ]
        for answer, want in cases:
            with self.subTest(answer=answer), self.assertRaises(c.KubuCloudError) as cm:
                await self.fetch(FakeSession(answer))
            self.assertIs(type(cm.exception), want)


if __name__ == "__main__":
    unittest.main()
