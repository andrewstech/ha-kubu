# Kubu Smart BLE for Home Assistant

[![Open your Home Assistant instance and add this repository to HACS.](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=andrewstech&repository=ha-kubu&category=integration)

Reads Kubu Smart Bluetooth door and window sensors **locally** in Home Assistant. It decodes the status the
sensors already broadcast, so it never connects to them. It only uses the internet if you sign in to your Kubu
account during setup to fetch the sensors' keys.

> [!NOTE]
> This is an unofficial project. It isn't made, supported or endorsed by Kubu or Avantis. "Kubu" and its logo
> belong to their owner. Don't rely on it as your only alarm or security system.

## What you need
- Home Assistant 2026.12 or later.
- A Bluetooth adapter on Home Assistant or an [ESPHome Bluetooth proxy](https://esphome.io/projects/?type=bluetooth) near the sensors.
- Sensors that are already set up in the Kubu app.

## Install
**With HACS:** use the button above, or in HACS open **⋮ → Custom repositories**, add
`https://github.com/andrewstech/ha-kubu` as an **Integration**, then download **Kubu Smart BLE**.

**By hand:** copy `custom_components/kubu_ble` into your Home Assistant `config/custom_components/` folder.

Then restart Home Assistant. Sensors in range show up under **Settings → Devices & services → Discovered**. You can
also use **Add integration → Kubu Smart BLE**.

## Set up
Each sensor's broadcast is encrypted with its own key, which Kubu's cloud holds.

**Sign in to Kubu (easiest).** Enter the email and password you use in the Kubu app, then pick the sensors to add.
They're named after the door or window they're on in the app. Your password is sent only to Kubu, used once and not
saved. Accounts that sign in with Google aren't supported.

**Enter a key by hand.** For each sensor you need three fields from your own account's `bleNodes` list (see the
[protocol notes](docs/PROTOCOL.md#account-api)):
- `dpKey`: 32 hex characters. Keep it private.
- `class`: if it's `door`, pick **Smart Door sensor**.
- `type`: otherwise pick **Logic N**, where N is this number.

## Entities
| Entity | Notes |
|---|---|
| Status | open, closed, secure, locked, unlocked, tilted, tampered or unknown |
| Opening | on = open or tilted |
| Tamper | on = tampered |
| Lock | Smart Door and Logic 8 sensors only; on = unlocked |
| Battery | good, low or critical, using the same thresholds as the Kubu app |
| Battery voltage | diagnostic |
| Vibration | event for SureShield vibration alerts, with `level` 1 or 2 (not on Smart Door sensors) |
| Signal strength | diagnostic, off by default |

## Slow, missed or no updates
Sensors only send their status to a scanner that's scanning **actively**. With a scanner in the default **Auto**
mode, the integration asks for 30 seconds of active scanning every minute. A change can take around 30 seconds to
show, and one that's undone quickly can be missed.

For the fastest updates, set the receiver nearest the sensors to **Active** under **Settings → Devices & services**:
in the device's options in **ESPHome** for a proxy, or in **Bluetooth** for Home Assistant's own adapter. This uses a
little more of the sensors' battery.

If a sensor goes **unavailable**, Home Assistant has stopped hearing it. Move a Bluetooth proxy closer or check the battery.

## Tested sensors
| Sensor | Result |
|---|---|
| RetroPro, Logic 8 | Open, closed and locked confirmed on a real door |
| Smart Door, Logic 2, 3, 4, 5, 9, 10, 11, 12, 40 and 41 | Decoded from how the Kubu app does it, not yet tried on a real sensor |

If you have one of the untested types, please [open an issue](https://github.com/andrewstech/ha-kubu/issues) to say
whether it works.

## Limitations
- SureShield "attack" alerts aren't available yet. Only vibration is.
- Firmware updates and calibration stay in the Kubu app.
- Signing in depends on Kubu's private API, which could change. Sensors you've already added would keep working.

## Development
```
pip install aiohttp cryptography
python -m unittest discover -s tests
```

## License
[MIT](LICENSE). The license covers this project's code, not Kubu's name or logo.
