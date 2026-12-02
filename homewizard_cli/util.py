"""Shared utilities for homewizard-cli."""

import json
from collections.abc import Callable
from datetime import datetime
from typing import Any

try:
    import orjson as _orjson

    _HAS_ORJSON = True
except ImportError:
    _HAS_ORJSON = False

from rich.console import Console


def _print_json(console: Console, data: Any, indent: bool = False) -> None:
    """Write a JSON payload to the console stream untouched.

    A payload written through ``Console.print`` is still parsed: rich reads the
    text for markup, so a meter string such as ``[red]Hunt[/red]`` lost its tags
    and an SSID of ``[/]`` raised ``MarkupError``, and the highlighter spent
    seconds over a multi-megabyte export (issue #66). Machine-readable output is
    data, so it goes to the stream directly. ``soft_wrap`` addressed only the
    wrapping half of this (issue #6). ``data`` may be a dict or an
    already-serialized JSON string.
    """
    text = data if isinstance(data, str) else _dumps_json(data, indent=indent)
    stream = console.file
    stream.write(text + "\n")
    stream.flush()


def _dumps_json(data: Any, indent: bool = False, default: Callable | None = str) -> str:
    """Fast JSON serialization using orjson with stdlib fallback."""
    if _HAS_ORJSON:
        opts = _orjson.OPT_INDENT_2 if indent else 0
        return _orjson.dumps(data, option=opts, default=default).decode("utf-8")
    return json.dumps(data, indent=2 if indent else None, default=default)


def _loads_json(data: str | bytes) -> Any:
    """Fast JSON deserialization using orjson with stdlib fallback."""
    if _HAS_ORJSON:
        if isinstance(data, str):
            data = data.encode("utf-8")
        return _orjson.loads(data)
    return json.loads(data)


def _iso_to_compact_timestamp(iso_str: str | None) -> int | None:
    """Convert ISO 8601 timestamp to v1 compact YYMMDDhhmmss int.

    The layout is checked before the slices are read: a long digit string is
    not a timestamp, and returning a fabricated value for one would store a
    plausible but wrong reading time (issue #48). The slicing stays manual
    because it is an order of magnitude faster than strptime (PERF-1).
    """
    if not iso_str or len(iso_str) < 19:
        return None
    if (
        iso_str[4] != "-"
        or iso_str[7] != "-"
        or iso_str[10] not in ("T", " ")
        or iso_str[13] != ":"
        or iso_str[16] != ":"
    ):
        return None
    try:
        y = int(iso_str[2:4])
        mo = int(iso_str[5:7])
        d = int(iso_str[8:10])
        h = int(iso_str[11:13])
        mi = int(iso_str[14:16])
        s = int(iso_str[17:19])
    except ValueError:
        return None
    if not (1 <= mo <= 12 and 1 <= d <= 31 and h <= 23 and mi <= 59 and s <= 59):
        return None
    # The slices above accept a day the month does not have: 2026-02-30 became
    # the meter time 260230120000 and every writer printed it as real (#80).
    try:
        datetime(int(iso_str[0:4]), mo, d, h, mi, s)
    except ValueError:
        return None
    return (
        y * 10_000_000_000
        + mo * 100_000_000
        + d * 1_000_000
        + h * 10_000
        + mi * 100
        + s
    )


def _meter_timestamp_with_offset(value: str | None) -> str | None:
    """Return *value* as an ISO instant that carries a UTC offset.

    The meter reports its reading time as local wall-clock time without an
    offset (``2026-05-29T12:00:00``), which cannot be converted back to an
    instant. Attach the host's zone when it is missing so a CSV/TSV export
    always names one instant (issue #39); an unparsable value yields ``None``
    and the caller falls back to its own clock.
    """
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.astimezone()
    return parsed.isoformat()


_CRC16_TABLE = [
    0x0000, 0xC0C1, 0xC181, 0x0140, 0xC301, 0x03C0, 0x0280, 0xC241,
    0xC601, 0x06C0, 0x0780, 0xC741, 0x0500, 0xC5C1, 0xC481, 0x0440,
    0xCC01, 0x0CC0, 0x0D80, 0xCD41, 0x0F00, 0xCFC1, 0xCE81, 0x0E40,
    0x0A00, 0xCAC1, 0xCB81, 0x0B40, 0xC901, 0x09C0, 0x0880, 0xC841,
    0xD801, 0x18C0, 0x1980, 0xD941, 0x1B00, 0xDBC1, 0xDA81, 0x1A40,
    0x1E00, 0xDEC1, 0xDF81, 0x1F40, 0xDD01, 0x1DC0, 0x1C80, 0xDC41,
    0x1400, 0xD4C1, 0xD581, 0x1540, 0xD701, 0x17C0, 0x1680, 0xD641,
    0xD201, 0x12C0, 0x1380, 0xD341, 0x1100, 0xD1C1, 0xD081, 0x1040,
    0xF001, 0x30C0, 0x3180, 0xF141, 0x3300, 0xF3C1, 0xF281, 0x3240,
    0x3600, 0xF6C1, 0xF781, 0x3740, 0xF501, 0x35C0, 0x3480, 0xF441,
    0x3C00, 0xFCC1, 0xFD81, 0x3D40, 0xFF01, 0x3FC0, 0x3E80, 0xFE41,
    0xFA01, 0x3AC0, 0x3B80, 0xFB41, 0x3900, 0xF9C1, 0xF881, 0x3840,
    0x2800, 0xE8C1, 0xE981, 0x2940, 0xEB01, 0x2BC0, 0x2A80, 0xEA41,
    0xEE01, 0x2EC0, 0x2F80, 0xEF41, 0x2D00, 0xEDC1, 0xEC81, 0x2C40,
    0xE401, 0x24C0, 0x2580, 0xE541, 0x2700, 0xE7C1, 0xE681, 0x2640,
    0x2200, 0xE2C1, 0xE381, 0x2340, 0xE101, 0x21C0, 0x2080, 0xE041,
    0xA001, 0x60C0, 0x6180, 0xA141, 0x6300, 0xA3C1, 0xA281, 0x6240,
    0x6600, 0xA6C1, 0xA781, 0x6740, 0xA501, 0x65C0, 0x6480, 0xA441,
    0x6C00, 0xACC1, 0xAD81, 0x6D40, 0xAF01, 0x6FC0, 0x6E80, 0xAE41,
    0xAA01, 0x6AC0, 0x6B80, 0xAB41, 0x6900, 0xA9C1, 0xA881, 0x6840,
    0x7800, 0xB8C1, 0xB981, 0x7940, 0xBB01, 0x7BC0, 0x7A80, 0xBA41,
    0xBE01, 0x7EC0, 0x7F80, 0xBF41, 0x7D00, 0xBDC1, 0xBC81, 0x7C40,
    0xB401, 0x74C0, 0x7580, 0xB541, 0x7700, 0xB7C1, 0xB681, 0x7640,
    0x7200, 0xB2C1, 0xB381, 0x7340, 0xB101, 0x71C0, 0x7080, 0xB041,
    0x5000, 0x90C1, 0x9181, 0x5140, 0x9301, 0x53C0, 0x5280, 0x9241,
    0x9601, 0x56C0, 0x5780, 0x9741, 0x5500, 0x95C1, 0x9481, 0x5440,
    0x9C01, 0x5CC0, 0x5D80, 0x9D41, 0x5F00, 0x9FC1, 0x9E81, 0x5E40,
    0x5A00, 0x9AC1, 0x9B81, 0x5B40, 0x9901, 0x59C0, 0x5880, 0x9841,
    0x8801, 0x48C0, 0x4980, 0x8941, 0x4B00, 0x8BC1, 0x8A81, 0x4A40,
    0x4E00, 0x8EC1, 0x8F81, 0x4F40, 0x8D01, 0x4DC0, 0x4C80, 0x8C41,
    0x4400, 0x84C1, 0x8581, 0x4540, 0x8701, 0x47C0, 0x4680, 0x8641,
    0x8201, 0x42C0, 0x4380, 0x8341, 0x4100, 0x81C1, 0x8081, 0x4040,
]


def _crc16(data: bytes) -> int:
    """Compute CRC16-IBM (CRC-16/ARC) checksum using lookup table."""
    crc = 0x0000
    for byte in data:
        crc = (crc >> 8) ^ _CRC16_TABLE[(crc ^ byte) & 0xFF]
    return crc


DEFAULT_TIMESTAMP_FORMAT = "%Y-%m-%d %H:%M:%S"


def format_p1_timestamp(ts: int | str | None, fmt: str | None = None) -> str:
    try:
        s = str(ts).zfill(12)
        dt = datetime(
            2000 + int(s[0:2]),
            int(s[2:4]),
            int(s[4:6]),
            int(s[6:8]),
            int(s[8:10]),
            int(s[10:12]),
        )
        return dt.strftime(fmt or DEFAULT_TIMESTAMP_FORMAT)
    except (ValueError, IndexError):
        return str(ts)
