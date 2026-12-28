"""Memory evidence contract shared by the standalone adapter and broker."""

import re
from datetime import UTC, datetime

LIMITS = "One sample cannot establish a leak. Working sets can share pages."
NAME = "processes.name"
WORKING_SET = "processes.working_set_bytes"


def accepts(fields):
    # A name alone would turn a resource question into a process inventory.
    return not fields or (
        bool(fields & {"total_bytes", "available_bytes", WORKING_SET})
        and (NAME not in fields or WORKING_SET in fields)
    )


def valid_name(value):
    # Only short executable basenames. Even a matching name is untrusted text.
    return type(value) is str and bool(
        re.fullmatch(r"\w[\w.-]{0,59}\.exe", value, re.IGNORECASE)
    )


def valid_bytes(value, maximum=2**64 - 1):
    return type(value) is int and 0 <= value <= maximum


def project(args, data, fields):
    """Build fresh scalars and rows. Never forward provider-supplied caveats."""
    result = {}
    if "at" in fields:
        at = data["at"]
        if type(at) is not str or len(at) > 32:
            raise ValueError
        stamp = datetime.fromisoformat(at)
        if stamp.tzinfo is not UTC or stamp.isoformat() != at:
            raise ValueError
        result["at"] = at
    for key in ("total_bytes", "available_bytes"):
        if key in fields:
            size = data[key]
            if not valid_bytes(size, result.get("total_bytes", 2**64 - 1)):
                raise ValueError
            result[key] = size
    if result.get("total_bytes") == 0:
        raise ValueError
    if "partial" in fields:
        partial = data["partial"]
        if type(partial) is not bool:
            raise ValueError
        result["partial"] = partial or WORKING_SET not in fields
    if "limits" in fields:
        result["limits"] = LIMITS
    if WORKING_SET in fields:
        rows = data["processes"]
        if type(rows) is not list:
            raise ValueError
        rows = rows[: args["limit"] + 1]
        if len(rows) > args["limit"]:
            raise ValueError
        maximum = result.get("total_bytes", 2**64 - 1)
        selected = []
        for item in rows:
            if type(item) is not dict:
                raise ValueError
            size = item["working_set_bytes"]
            if not valid_bytes(size, maximum):
                raise ValueError
            maximum = size  # Descending, never sum shared pages.
            row = {"working_set_bytes": size}
            if NAME in fields:
                name = item["name"]
                if not valid_name(name):
                    raise ValueError
                row["name"] = name
            selected.append(row)
        result["processes"] = selected
        if not selected:
            if not fields & {"total_bytes", "available_bytes"}:
                raise ValueError
            if "partial" in fields:
                result["partial"] = True
    return result
