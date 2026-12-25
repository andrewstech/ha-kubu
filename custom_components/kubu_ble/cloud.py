"""One-time lookup of sensor keys from a Kubu account.

Only used while adding sensors. Nothing here is needed once a sensor is set up,
and neither the password nor the tokens are kept. No Home Assistant imports, so
it can be unit tested on its own.
"""

from __future__ import annotations

import asyncio
from collections import Counter
from dataclasses import dataclass, replace
import json
import re
from typing import Any

import aiohttp

BASE_URL = "https://api-green.kubusmart.com"
TIMEOUT = 20

_CODE_EMAIL_NOT_VERIFIED = 1141
_MAC = re.compile(r"[0-9A-F]{12}")
_KEY = re.compile(r"[0-9A-Fa-f]{32}")


class KubuCloudError(Exception):
    """The Kubu cloud couldn't be reached or gave an unexpected answer."""


class KubuAuthError(KubuCloudError):
    """Wrong email or password."""


class KubuEmailNotVerified(KubuCloudError):
    """The account's email address hasn't been verified yet."""


@dataclass(frozen=True)
class KubuNode:
    """One Bluetooth sensor of the account."""

    address: str  # AA:BB:CC:DD:EE:FF
    dp_key: str
    sensor_type: str  # "door" or "logic_<n>"
    name: str  # the door or window it's on, else its serial number
    serial: str = ""


def _parse_node(node: Any) -> KubuNode | None:
    if not isinstance(node, dict):
        return None
    for field in ("sNo", "nodeMac"):
        mac = re.sub(r"[:\-\s]", "", str(node.get(field) or "")).upper()
        if _MAC.fullmatch(mac):
            break
    else:
        return None
    key = str(node.get("dpKey") or "").strip()
    if not _KEY.fullmatch(key):
        return None
    # The app's model calls this field sensorClass, but its JSON name is "class".
    if node.get("class") == "door" or node.get("sensorClass") == "door":
        sensor_type = "door"
    else:
        sensor_type = f"logic_{node.get('type')}"
    return KubuNode(
        address=":".join(mac[i : i + 2] for i in range(0, 12, 2)),
        dp_key=key,
        sensor_type=sensor_type,
        name=(serial := _text(node, "name") or _text(node, "devAlias")),
        serial=serial,
    )


def _text(item: dict[str, Any], field: str) -> str:
    return str(item.get(field) or "").strip()


def _dicts(dashboard: dict[str, Any], field: str) -> list[dict[str, Any]]:
    return [i for i in dashboard.get(field) or [] if isinstance(i, dict)]


def _entity_names(dashboard: dict[str, Any]) -> tuple[dict[str, str], dict[str, str]]:
    """Map entity id and node id -> name of the door or window.

    A sensor's own name is only its serial number. The name given in the app
    belongs to the entity (door or window) it's on. Names used more than once,
    such as "Window 1" in two rooms, get the room's name in front.
    """
    rooms: dict[str, str] = {}  # room id and entity id -> room name
    for room in _dicts(dashboard, "rooms"):
        for key in (room.get("id"), *(room.get("entities") or [])):
            if isinstance(key, str):
                rooms[key] = _text(room, "name")
    entities = {
        str(e["id"]): e
        for field in ("entities", "ungroupedEntities")
        for e in _dicts(dashboard, field)
        if e.get("id") and _text(e, "name")
    }
    used = Counter(_text(e, "name").casefold() for e in entities.values())
    by_entity: dict[str, str] = {}
    by_node: dict[str, str] = {}
    for entity_id, entity in entities.items():
        name = _text(entity, "name")
        room = rooms.get(entity_id) or rooms.get(str(entity.get("roomId"))) or ""
        if used[name.casefold()] > 1 and room:
            name = f"{room} {name}"
        by_entity[entity_id] = name
        for node_id in entity.get("nodes") or []:
            by_node[str(node_id)] = name
    return by_entity, by_node


def parse_nodes(dashboard: Any) -> list[KubuNode]:
    """Pick the usable Bluetooth sensors out of a /view/rooms response."""
    if not isinstance(dashboard, dict):
        raise KubuCloudError("unexpected dashboard response")
    by_entity, by_node = _entity_names(dashboard)
    nodes: list[KubuNode] = []
    for raw in _dicts(dashboard, "bleNodes"):
        if (node := _parse_node(raw)) is None:
            continue
        name = by_entity.get(str(raw.get("entityId"))) or by_node.get(str(raw.get("id")))
        nodes.append(replace(node, name=name) if name else node)
    # Several sensors on one door or window: tell them apart by serial number.
    shared = Counter(n.name for n in nodes)
    return [
        replace(n, name=f"{n.name} {n.serial}")
        if shared[n.name] > 1 and n.serial and n.serial != n.name
        else n
        for n in nodes
    ]


async def _request(
    session: aiohttp.ClientSession, method: str, path: str, **kwargs: Any
) -> tuple[int, Any]:
    """Return (HTTP status, decoded JSON or None)."""
    try:
        async with asyncio.timeout(TIMEOUT):
            async with session.request(method, BASE_URL + path, **kwargs) as resp:
                try:
                    body = await resp.json(content_type=None)
                except ValueError:
                    body = None
                return resp.status, body
    except (aiohttp.ClientError, TimeoutError) as err:
        # Only the error type: the message could contain request details.
        raise KubuCloudError(type(err).__name__) from err


async def _login(
    session: aiohttp.ClientSession, email: str, password: str
) -> tuple[str, list[str]]:
    """Return the id token and the account's home ids."""
    status, body = await _request(
        session, "POST", "/oauth/login", json={"email": email, "password": password}
    )
    if status in (400, 401, 403):
        if f'"code": {_CODE_EMAIL_NOT_VERIFIED}' in json.dumps(body):
            raise KubuEmailNotVerified
        raise KubuAuthError
    if status != 200 or not isinstance(body, dict) or not body.get("idToken"):
        raise KubuCloudError(f"login failed with HTTP {status}")
    homes = [
        str(h["id"])
        for h in body.get("homes") or []
        if isinstance(h, dict) and h.get("id")
    ]
    return body["idToken"], homes


async def async_fetch_nodes(
    session: aiohttp.ClientSession, email: str, password: str
) -> list[KubuNode]:
    """Sign in and return the Bluetooth sensors of every home in the account."""
    token, homes = await _login(session, email, password)
    found: dict[str, KubuNode] = {}
    error: KubuCloudError | None = None
    answered = False
    for home in homes:
        try:
            status, body = await _request(
                session,
                "GET",
                "/view/rooms",
                params={"homeId": home},
                headers={"Authorization": f"Bearer {token}"},
            )
            if status != 200:
                raise KubuCloudError(f"dashboard failed with HTTP {status}")
            nodes = parse_nodes(body)
        except KubuCloudError as err:
            # E.g. a shared home that was never accepted. Try the others.
            error = err
            continue
        answered = True
        for node in nodes:
            found.setdefault(node.address, node)
    if error is not None and not answered:
        raise error
    return list(found.values())
