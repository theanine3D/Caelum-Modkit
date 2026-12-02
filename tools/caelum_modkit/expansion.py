"""Detached stock+1 experiment. This is deliberately not a playable mod builder."""
from __future__ import annotations

import hashlib
import struct
from pathlib import Path

from .catalog import atomic_json, resolve
from .formats import FormatError

STRIDE = 0x128


def card_records(data):
    records = []
    for offset in range(0, len(data) - STRIDE + 1, STRIDE):
        record = data[offset:offset + STRIDE]
        if record[0x44] >= 128:
            if not records:
                raise FormatError("Card table starts with sentinel")
            ids = [struct.unpack_from(">I", r)[0] for r in records]
            if len(ids) != len(set(ids)) or any(not 0 < i < 65536 for i in ids):
                raise FormatError("Invalid/duplicate card IDs")
            return records, data[offset:]
        if record[0x44] > 5:
            raise FormatError("Unrecognized card type before sentinel")
        records.append(record)
    raise FormatError("No full negative-type sentinel record; growth unsafe")


def grow_cards(data):
    records, tail = card_records(data)
    maximum = max(struct.unpack_from(">I", r)[0] for r in records)
    new_id = maximum + 1
    if new_id >= 65536:
        raise FormatError("No representable new card ID")
    prototype = bytearray(next((r for r in records if r[0x44] == 4), records[-1]))
    struct.pack_into(">I", prototype, 0, new_id)
    prototype[4:0x44] = b"MODKIT EXPANSION PROBE\0".ljust(0x40, b"\0")
    grown = b"".join(records) + prototype + tail
    result, newtail = card_records(grown)
    assert result[:-1] == records and newtail == tail
    return grown, {"stock_count": len(records), "expanded_count": len(result), "stock_max_id": maximum,
                   "new_id": new_id, "stock_records_preserved": True, "sentinel_and_tail_preserved": True,
                   "source_sha256": hashlib.sha256(data).hexdigest(), "expanded_sha256": hashlib.sha256(grown).hexdigest(),
                   "status": "Detached catalog prototype; NOT a playable mod", "runtime_validated": False,
                   "required_checks": ["original sentinel-loader probe", "canonical normalization", "art/text and menu registries",
                                       "save/deck/network ID limits", "new resource registration", "playable battle flow"]}


def export_probe(report, destination):
    target = Path(destination).resolve()
    if target.exists():
        raise FormatError("Choose a new expansion-probe directory")
    candidates = [a for a in report["assets"] if a["kind"] == "Card definitions" and a["depth"] > 0]
    if not candidates:
        raise FormatError("No decompressed card definition table found")
    source = resolve(report, candidates[0]["id"])
    grown, result = grow_cards(source)
    result["identity"] = report["identity"]
    result["asset"] = candidates[0]["id"]
    target.mkdir(parents=True)
    (target / "stock.bin").write_bytes(source)
    (target / "expanded-experiment.bin").write_bytes(grown)
    atomic_json(target / "probe.json", result)
    return result
