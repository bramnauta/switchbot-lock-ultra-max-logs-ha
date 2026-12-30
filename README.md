# SwitchBot Lock Ultra Max Logs

A minimal Home Assistant integration that reads from the log of a **SwitchBot Lock Ultra Max** which fingerprint opened the door, and when. The SwitchBot cloud and its API do not tell you that; it is only in the lock itself.

> **Not yet confirmed on a real lock.** The format of the log was worked out by others on a Lock Ultra. It has only been tried against a simulated Lock Ultra Max. If it does not work for you, please open an issue.

- **Only connected while reading.** A lasting Bluetooth connection with the lock can disturb the keypad. So there are no entities, and nothing listens or polls. It connects when you ask, and disconnects right after; that takes about a minute at most.
- **Read-only.** It sends two commands: go to the start of the log, and give the next record. It cannot lock or unlock.
- **Fingerprints only.** Codes, cards and the app are skipped. The lock knows a fingerprint by number, not by the name you gave it in the SwitchBot app.

<!-- ha-marketplace:exclude-start -->
## Installation

In Home Assistant: *Settings > Marketplace*, add `https://github.com/bramnauta/switchbot-lock-ultra-max-logs-ha` as a custom repository and install *SwitchBot Lock Ultra Max Logs*. Or copy `custom_components/switchbot_lock_ultra_max_logs` to `custom_components` in your configuration folder. Restart Home Assistant afterwards.

[![Start setting up SwitchBot Lock Ultra Max Logs in your Home Assistant.](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=switchbot_lock_ultra_max_logs)
<!-- ha-marketplace:exclude-end -->

## Setup

You need Bluetooth in Home Assistant (an adapter or a proxy that allows active connections) within reach of the lock.

1. Add the **lock**, not the keypad, to the official *SwitchBot Bluetooth* integration.
2. *Settings > Devices & services > Add integration > SwitchBot Lock Ultra Max Logs*, and choose the lock. Its key is copied once.
3. **Disable** the lock in *SwitchBot Bluetooth* (three dots > *Disable*) if the keypad suffers from the connection. Do not delete it if you may want to add the lock here again.

## Use

Call the action `switchbot_lock_ultra_max_logs.read`:

| Field | |
|---|---|
| `request_id` | any text of up to 64 characters; it comes back in the answer |
| `since` | how far to read back, as a Unix time in seconds |

The answer comes as events `switchbot_lock_ultra_max_logs_read`, first one with `status: started`, then one of these:

```yaml
request_id: evening
status: done
complete: true        # false when it ran out of time before reaching "since"
fingerprints:         # newest first
  - timestamp: 1767258000
    fingerprint: "99030201"
```

```yaml
request_id: evening
status: failed
error: bluetooth      # or: lock, not_configured
```

To find out whose fingerprint is whose, compare the times with the log in the SwitchBot app.

## Credits

The format of the log comes from [switchbot-ledger-ha](https://github.com/heheitme/switchbot-ledger-ha/blob/main/docs/protocol.md) and [ha-switchbot-lock-logs-companion](https://github.com/kaikretzberg/ha-switchbot-lock-logs-companion). Bluetooth goes through [PySwitchbot](https://github.com/sblibs/pySwitchbot).

Not affiliated with SwitchBot.
