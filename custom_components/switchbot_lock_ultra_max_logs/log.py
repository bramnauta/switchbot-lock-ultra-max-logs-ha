"""What the lock keeps in its own log. Nothing of Home Assistant or Bluetooth in here.

A record is fourteen bytes: the time (4, big-endian, UTC), 0, phase, what did it, result, keypad, kind of credential, its number,
a flag, and two zeroes. Newest first; a record of only zeroes is the end.
"""

from __future__ import annotations

from typing import Any

SET_CURSOR = "57001401" + "00000000"
READ_NEXT = "57001405"

# 1 is fine, 6 is fine with a battery that gets low.
ACCEPTED = (1, 6)

PHASE_COMPLETED = 1
PHASE_VERIFIED = 2
SOURCE_KEYPAD = 0x0F

# How someone opened the door at the keypad. The first three were seen in the log of a lock. For a face and a palm that is not so: the
# keypad sends 0x04, 0x08, 0x0C, 0x18 and 0x20 to the lock for these five, which is four times the number in the log for the first three.
KINDS = {
    0x01: "pin",
    0x02: "nfc",
    0x03: "fingerprint",
    0x06: "face",
    0x08: "palm",
}
KIND_UNKNOWN = "unknown"

RECORD_LENGTH = 14

# Of a credential: the keypad, the kind and the number. The flag after it says nothing about whose it is.
KEY_LENGTH = 6

SAME_SECONDS = 10


class LogError(Exception):
    """The lock did not answer the way it should."""


def record_of(answer: bytes | None) -> bytes | None:
    """The record in an answer, or None at the end of the log."""
    if not answer or answer[0] not in ACCEPTED:
        raise LogError("The lock refused to read its log")

    record = bytes(answer[1:])

    if not any(record):
        return None

    if len(record) < RECORD_LENGTH:
        raise LogError("The lock sent a record that is too short")

    return record


def time_of(record: bytes) -> int:
    """When it happened, as a Unix timestamp."""
    return int.from_bytes(record[:4], "big")


def key_of(credential: str) -> str:
    """What tells one credential from another."""
    return credential[:KEY_LENGTH]


def kind_of(credential: str) -> str:
    """The kind that is in the number of a credential."""
    return KINDS.get(bytes.fromhex(credential)[1], KIND_UNKNOWN)


def merged(openings: list[dict[str, Any]], more: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The openings of both, newest first. The lock can write one opening twice, a few seconds apart; the first one stays."""
    result: list[dict[str, Any]] = []

    for opening in sorted(openings + more, key=lambda o: o["timestamp"]):
        if not any(
            o["credential"] == opening["credential"] and opening["timestamp"] - o["timestamp"] <= SAME_SECONDS for o in result[-3:]
        ):
            result.append(opening)

    return result[::-1]


def opening_of(record: bytes) -> dict[str, Any] | None:
    """How the door was opened at the keypad, or None when the record is about something else.

    The credential is the keypad, the kind, the number and the flag together, as it is in the lock. A kind that is not known is told all the same. The lock does not
    keep the digits of a code, only its number.
    """
    if record[5] not in (PHASE_COMPLETED, PHASE_VERIFIED) or record[6] != SOURCE_KEYPAD or record[9] == 0:
        return None

    return {"timestamp": time_of(record), "credential": record[8:12].hex()}
