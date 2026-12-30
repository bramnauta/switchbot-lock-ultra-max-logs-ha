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
CREDENTIAL_FINGERPRINT = 0x03

RECORD_LENGTH = 14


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


def fingerprint_of(record: bytes) -> dict[str, Any] | None:
    """The fingerprint that opened the door, or None when the record is about something else.

    The keypad, the number and the flag together are the id: whether the flag belongs to the number is not known, and taking one
    finger for another would be worse than missing it.
    """
    if (
        record[5] not in (PHASE_COMPLETED, PHASE_VERIFIED)
        or record[6] != SOURCE_KEYPAD
        or record[9] != CREDENTIAL_FINGERPRINT
    ):
        return None

    return {"timestamp": time_of(record), "fingerprint": record[8:12].hex()}
