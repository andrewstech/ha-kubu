# Kubu Smart Bluetooth sensors: broadcast format

These notes cover what the integration needs to read your own sensors. They were worked out by studying version 8.0.10
of the Kubu Smart Android app and checked against a real RetroPro (Logic 8) sensor.

## Broadcast
- Manufacturer data with company ID **3535 (0x0DCF)** and a 16-byte payload.
- The advertisement holds only flags and the name (such as `KubuRetroPro-XX-YY`, ending in the last two bytes of the
  address). The status isn't in it, so it must come in the scan response, which **needs active scanning**.
- The payload is one block of AES-128-ECB, encrypted with the sensor's own `dpKey`.
- A sensor that hasn't been set up yet sends plaintext instead: byte 0 is `0x0F` and bytes 10–15 are its address.

## Decrypted block
| Byte | Meaning |
|---|---|
| 0 | Frame type: `0x10` = live status, sent on a change; `0x20` = routine repeat, about every 30 seconds |
| 2–3 | Battery in mV, big-endian; 0 = unknown |
| 8–9 | Status word, big-endian |
| 10 | On `0x10` frames: SureShield event, where `0x10` / `0x20` = vibration level 1 / 2 |

Battery: 2134 mV and below is critical and 2135–2180 is low. Once low or critical, it stays that way until it's above 2600 mV.

## Status word
How `v` is read depends on the sensor's `class` and `type` ("logic") in the Kubu account.

- **class `door`**: `FF01` unlocked, `FF10` locked, `FF11` open, `FFFF` tampered.
- **2, 3**: `v & 0x3F` of 55, 59 or 63 = open, otherwise closed.
- **5, 12**: split `v & 0x3F` into three 2-bit fields, `a` (lowest), `b` and `c`. 63 = open; 21 or 42 = tampered;
  `a == 3` and `c != 3` = secure; anything else = closed.
- **4, 11**: the same with `a` and `c` swapped.
- **8**: `v & 0x3F` of 42, 43 or 46 = locked; 58, 59 or 62 = closed; 63 = open; otherwise tampered.
- **9, 10**: `v & 0xFF` is looked up in fixed tables, with a remembered "can tilt" flag. See
  [`parser.py`](../custom_components/kubu_ble/parser.py).
- **40, 41**: `v & 0xFF` of 1 = open, 2 = closed, 3 = secure.

## Account API
Used once, during setup, to read the keys of the sensors in your own account. Base URL `https://api-green.kubusmart.com`.

- `POST /oauth/login` with `{email, password}` returns `idToken` and `homes[]`.
- `GET /view/rooms?homeId=<id>` with `Authorization: Bearer <idToken>` returns `bleNodes[]`. Each has `sNo` (the
  address without colons), `dpKey`, `class`, `type`, `name` (the serial number) and `entityId`.
- The name shown in the app belongs to the door or window that `entityId` points to, in `entities[]` or `ungroupedEntities[]`.
