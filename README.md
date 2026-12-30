# SwitchBot Lock Ultra Max Logs

A minimal Home Assistant integration that reads from the log of a **SwitchBot Lock Ultra Max** who opened the door at the keypad, and when: by fingerprint, code, card, face or palm. The SwitchBot cloud and its API do not tell you that; it is only in the lock itself.

> **Not yet confirmed on a real lock.** The format of the log was worked out by others on a Lock Ultra. It has only been tried against a simulated Lock Ultra Max. If it does not work for you, please open an issue.

- **Only connected while reading.** A lasting Bluetooth connection with the lock can disturb the keypad. So nothing listens or polls. It connects when you ask, and disconnects right after; that takes about a minute at most.
- **Read-only.** It sends two commands: go to the start of the log, and give the next record. It cannot lock or unlock.
- **Keypad only.** Opening with the app, a key or by hand is skipped. The lock knows a fingerprint or code by number, not by the name you gave it in the SwitchBot app. It does not log the digits of a code.

<!-- ha-marketplace:exclude-start -->
## Installation

In Home Assistant: *Settings > Marketplace*, add `https://github.com/bramnauta/switchbot-lock-ultra-max-logs-ha` as a custom repository and install *SwitchBot Lock Ultra Max Logs*. Or copy `custom_components/switchbot_lock_ultra_max_logs` to `custom_components` in your configuration folder. Restart Home Assistant afterwards.

[![Start setting up SwitchBot Lock Ultra Max Logs in your Home Assistant.](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=switchbot_lock_ultra_max_logs)
<!-- ha-marketplace:exclude-end -->

## Setup

You need Bluetooth in Home Assistant (an adapter or a proxy that allows active connections) within reach of the lock. The official *SwitchBot Bluetooth* integration is not needed.

1. *Settings > Devices & services > Add integration > SwitchBot Lock Ultra Max Logs*, and choose the lock.
2. Get its key, in one of two ways:
   - **Log in to SwitchBot**: the login is used once to fetch the key, and is not kept. An account that signs in with Google or Apple may have no password.
   - **Enter the key yourself**: the key ID and encryption key, if you already have them. The lock is asked whether they are right.

If the lock is in *SwitchBot Bluetooth* already, its key is copied from there and there is no second step. That integration stays connected with the lock; disable the lock there if the keypad suffers from it.

## Use

The sensor *Last opening* has the time of the last opening that was read. Its attributes tell the `kind` and `credential`, and the last twenty `openings`. It only changes when the log is read.

To read it, press the button *Read log* of the lock, for example in an automation. It reads what is new since the previous time, or a day back the first time:

```yaml
triggers:
  - trigger: state
    entity_id: binary_sensor.front_door
    to: "off"
    for: "00:02:00"
actions:
  - action: button.press
    target:
      entity_id: button.front_door_read_log
```

Or call the action `switchbot_lock_ultra_max_logs.read`, with these optional fields:

| Field | |
|---|---|
| `request_id` | any text of up to 64 characters; it comes back in the answer (`null` for the button) |
| `since` | how far to read back, as a Unix time in seconds; without it the same as the button |

The answer comes as events `switchbot_lock_ultra_max_logs_read`, first one with `status: started`, then one of these:

```yaml
request_id: evening
status: done
complete: true        # false when it ran out of time before reaching "since"
openings:             # newest first
  - timestamp: 1767258000
    kind: fingerprint # or: pin, nfc, face, palm, unknown
    credential: "99030201"
```

```yaml
request_id: evening
status: failed
error: bluetooth      # or: lock, not_configured
```

To find out which `credential` is whose, compare the times with the log in the SwitchBot app. One opening can be in the log twice, a few seconds apart.

The numbers for `face` and `palm` are derived from what the keypad sends to the lock, and have not been seen in a log yet. If yours come out as `unknown`, please open an issue with the `credential`.

Before 2.0.0 the list was called `fingerprints` and held only those.

## Credits

The format of the log comes from [switchbot-ledger-ha](https://github.com/heheitme/switchbot-ledger-ha/blob/main/docs/protocol.md) and [ha-switchbot-lock-logs-companion](https://github.com/kaikretzberg/ha-switchbot-lock-logs-companion), the kinds of credential from [switchbot-keypad-bridge](https://github.com/pierluigizagaria/switchbot-keypad-bridge). Bluetooth goes through [PySwitchbot](https://github.com/sblibs/pySwitchbot).

Not affiliated with SwitchBot.
