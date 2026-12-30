# SwitchBot Lock Ultra Max Logs

A minimal Home Assistant integration that reads from the log of a **SwitchBot Lock Ultra Max** who opened the door at the keypad, and when: by fingerprint, code, card, face or palm. The SwitchBot cloud and its API do not tell you that; it is only in the lock itself.

> Confirmed on one Lock Ultra Max, for fingerprints, codes and palms. If it does not work for you, please open an issue.

- **Only connected while reading.** A lasting Bluetooth connection with the lock can disturb the keypad. So nothing listens. It connects when you ask, and otherwise a day after the last reading, and disconnects right after; that takes about a minute at most.
- **Keeps everything.** The lock does not keep its log forever (at least a month on the lock it was tried on). The first reading goes back as far as it gets in 40 seconds. To get what is older, choose *Configure > Read the whole log once*. That takes up to 10 minutes, and the keypad may not work well meanwhile. What was read stays in Home Assistant, with whose it is.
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
   - **Log in to SwitchBot**: the login is used once to fetch the key, unless you choose to keep it (see [Names and persons](#names-and-persons)). An account that signs in with Google or Apple may have no password.
   - **Enter the key yourself**: the key ID and encryption key, if you already have them. The lock is asked whether they are right.

If the lock is in *SwitchBot Bluetooth* already, its key is copied from there and there is no second step. That integration stays connected with the lock; disable the lock there if the keypad suffers from it.

## Use

The sensor *Last opening* has the time of the last opening that was read. Its attributes tell the `person`, `name`, `kind` and `credential`, and the last twenty `openings`. It only changes when the log is read.

By itself it reads a day after the last reading, whoever asked for that one, and an hour later again when it fails. Switch that off with *Configure > Reading by itself*.

To read it sooner, press the button *Read log* of the lock, for example in an automation. It reads what is new since the previous time, or as far back as it gets in 40 seconds the first time:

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
| `since` | a Unix time in seconds; the answer then has everything since that moment, and not only what is new |

The answer comes as events `switchbot_lock_ultra_max_logs_read`, first one with `status: started`, then one of these:

```yaml
request_id: evening
status: done
complete: true        # false when it ran out of time before reaching "since"
openings:             # newest first
  - timestamp: 1767258000
    person: Alex      # null when you did not say whose it is
    name: Right thumb # in the SwitchBot app; null when it is not known
    kind: fingerprint # or: pin, nfc, face, palm, unknown
    credential: "990302"
```

```yaml
request_id: evening
status: failed
error: bluetooth      # or: lock, not_configured
```

### Names and persons

The lock knows only numbers. Choose *Configure* at the integration:

- **Fetch the names from SwitchBot**: log in once to fetch the names you gave in the SwitchBot app, also of what was never used yet. The digits of codes are not kept. Do it again when you add something in the app, or choose *Keep this login*. This uses what the app itself uses, which is not documented, so it can stop working.
- **Keep this login** is off unless you tick it. With it the names are fetched again by themselves after a reading: once a day, and at most once an hour when something without a name was read. Home Assistant stores the password readable in its configuration and backups, as it does for other integrations. When SwitchBot refuses it, Home Assistant asks you to log in again. *Forget the SwitchBot login* erases it and leaves the names.
- **Say whose they are**: choose or type a name, and select everything of that person. It does not have to be someone in Home Assistant. For someone new, what is called after them in the SwitchBot app is selected already. It also counts for what was logged before.

### Everything that was read

These actions answer from what is kept, without connecting with the lock:

| Action | |
|---|---|
| `get_openings` | who opened the door, newest first; optional `since`, `until` (Unix times), `person` and `limit` (100, at most 1000). `more` in the answer says whether there are older ones |
| `get_credentials` | everything that opened the door or is in the SwitchBot app, with `name`, `person` and `last_used` |
| `set_person` | `person` and a list of `credentials`: these are now all of that person. An empty list forgets the person |

Removing the integration erases the log, the names and the persons. Backups of Home Assistant can still have them.

### Is it Bluetooth?

The diagnostic sensor *Bluetooth connection* is on from the first attempt to connect until the connection is gone. Compare its history with the moments the keypad was in trouble. It only knows about this integration.

### Good to know

One opening can be two records in the lock: the credential was recognised, and then the door was opened. These are told as one opening. Someone who opens the door twice within a few seconds is in the log twice.

A number that you give to someone else later also changes who is shown at its older openings.

The number for `face` is derived from what the keypad sends to the lock, and has not been seen in a log yet. If yours comes out as `unknown`, please open an issue with the `credential`.

Before 2.0.0 the list was called `fingerprints` and held only those. Before 2.2.0 the `credential` had two more digits.

## Credits

The format of the log comes from [switchbot-ledger-ha](https://github.com/heheitme/switchbot-ledger-ha/blob/main/docs/protocol.md) and [ha-switchbot-lock-logs-companion](https://github.com/kaikretzberg/ha-switchbot-lock-logs-companion), the kinds of credential from [switchbot-keypad-bridge](https://github.com/pierluigizagaria/switchbot-keypad-bridge). How the app gets its names comes from [ha-switchbot-ble](https://github.com/KifKick/ha-switchbot-ble). Bluetooth goes through [PySwitchbot](https://github.com/sblibs/pySwitchbot).

Not affiliated with SwitchBot.
