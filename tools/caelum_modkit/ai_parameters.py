"""Verified AIPrm record chain and signed parameter edits; no recipe changes."""
import hashlib
import json
from pathlib import Path
import struct

from .formats import FormatError, ascii_fold

SIZE, HEADER = 8190, 0x18
PAYLOAD = {0: 0xF2, 1: 0x100}
FACTIONS = ("Hunters", "Arkz")
STOCK_SHA256 = "b39b3d807b75249f4ed8b92da45dd6756a28d47f1f140d70721353953afbc395"


def is_asset(asset):
    # Also recognize older, saved inventories that classified this as unresolved.
    return (asset["depth"] == 0 and ascii_fold(asset["name"]) == "aiprm.dat"
            and len(asset["locator"]) == 1 and ascii_fold(asset["locator"][0]["path"]) == "aiprm.dat")


def profile(report, asset, stock):
    profiles = json.loads(Path(__file__).with_name("source_profiles.json").read_text())["profiles"]
    keys = ("disc_id", "revision", "header_sha256", "fst_sha256")
    known = any(all(p["identity"][k] == report["identity"].get(k) for k in keys) for p in profiles)
    if not known or not is_asset(asset) or hashlib.sha256(stock).hexdigest() != STOCK_SHA256:
        raise FormatError("AI authoring requires a verified PAL/USA/Japan stock AIPrm.dat profile")
    records(stock)


def records(data):
    if len(data) != SIZE:
        raise FormatError("Expected the complete 8190-byte AIPrm table")
    result, offset = [], 0
    while offset + HEADER <= len(data):
        size, faction, next_record = struct.unpack_from(">Ihh", data, offset)
        if faction not in PAYLOAD or size != PAYLOAD[faction] or next_record not in (0, 1):
            raise FormatError("Invalid AI record size, faction or chain flag")
        end = offset + HEADER + size
        if end > len(data):
            raise FormatError("Truncated AI parameter record")
        name = data[offset+8:offset+HEADER]
        if b"\0" not in name:
            raise FormatError("Unterminated AI personality name")
        try:
            decoded_name = name.split(b"\0", 1)[0].decode("ascii", "strict")
        except UnicodeError as error:
            raise FormatError("Unsupported AI personality name encoding") from error
        result.append({"index": len(result), "offset": offset, "faction": faction,
                       "name": decoded_name,
                       "weights": struct.unpack_from(">"+str(size//2)+"h", data, offset+HEADER)})
        offset = end
        if not next_record:
            break
    if offset != len(data) or len(result) != 30 or sum(r["faction"] == 0 for r in result) != 15:
        raise FormatError("AI chain must contain all 30 original parameter sets and consume the file")
    return result


def recipe_start(faction):
    return 0x74 if faction == 0 else 0x7B


def role(faction, ident):
    if ident >= recipe_start(faction):
        return "Combo recipe reference (read-only)"
    base = 0x67 if faction == 0 else 0x6D
    labels = ("Slot roll: code 2", "Slot roll: code 3", "Slot roll: code 4", "Slot roll: code 5 / first",
              "Slot roll: code 5 / second", "Planner roll: code 1", "Planner roll: code 3",
              "Planner roll: code 4", "Planner roll: code 5 / first", "Planner roll: code 5 / second",
              "Final roll: ordinary", "Final roll: last card", "Shared roll bonus")
    if base <= ident < base+len(labels):
        return labels[ident-base]
    if ident < 4:
        return ("Own option count: 1", "Own option count: 2", "Own option count: 3", "Own option count: 4+")[ident]
    return "Scoring / strategy parameter (context-dependent)"


def update(data, record_index, changes):
    table = records(data)
    if type(record_index) is not int or not 0 <= record_index < len(table):
        raise FormatError("Select an existing AI parameter set by its index")
    row = table[record_index]
    output = bytearray(data)
    for ident, value in changes.items():
        if type(ident) is not int or not 0 <= ident < recipe_start(row["faction"]):
            raise FormatError("Select an existing score/probability parameter; combo references are read-only")
        if type(value) is not int or not -32768 <= value <= 32767:
            raise FormatError("AI parameters must be signed 16-bit integers (-32768..32767)")
        struct.pack_into(">h", output, row["offset"]+HEADER+ident*2, value)
    return bytes(output)


def validate(stock, edited):
    original, current = records(stock), records(edited)
    for before, after in zip(original, current):
        if (before["offset"], before["faction"], before["name"]) != (after["offset"], after["faction"], after["name"]):
            raise FormatError("AI record identities and structure must remain unchanged")
        start = before["offset"]
        if stock[start:start+HEADER] != edited[start:start+HEADER]:
            raise FormatError("AI headers, names, flags and padding must remain unchanged")
        end = start + HEADER + recipe_start(before["faction"])*2
        if stock[end:start+HEADER+len(before["weights"])*2] != edited[end:start+HEADER+len(before["weights"])*2]:
            raise FormatError("Combo recipe references are read-only")
