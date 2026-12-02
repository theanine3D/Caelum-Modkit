"""Read the characters stored in Caelum's memory-card saves (File > Savefile Tools).

A save is a folder of Dolphin-style .gci card files (one 0x40-byte directory entry + the card file), for example
saves/card_a/8P-GPSP-PSO3_CHARACTER.gci; the game code (GPSP / GPSE / GPSJ) is the disc's region. Episode III keeps
its characters in PSO3_CHARACTER and the encryption token in PSO3_SYSTEM of the same card and region
(pso_ep3_save_format.md):

PSO3_SYSTEM      system struct at file offset 0x2048; token = its u32 at +0x118 (file 0x2160) - [r13-0x5400]+0x118,
                 the value PSO3_DecryptBlock (0x80118E74) uses as both tokens.
PSO3_CHARACTER   0x2048-byte banner/icon header, then the 0x194B0-byte block: permute with token B
                 (PSO3_LFG_DecryptBuffer 0x8002A454 after PSO3_LFG_Init 0x8002A584), stream with token A
                 (PSO3_LFG_DecryptInPlace 0x8002A3EC: word = stream - word), then the V2 cipher (0x8002A6D4..) over all
                 but the last u32, keyed by that last u32. The block's first u32 is a CRC-32 over the block with it zeroed.
Block            7 slots of 0x39B4 bytes from +0 (slot i at i * 0x39B4):
                 +0x004  identity (0x41C bytes); its +0x370 is the 0x50-byte appearance record (name, section id +0x30,
                         class +0x31, parts +0x38, hair RGB +0x42, proportions +0x48 / +0x4C: the record the character
                         editor writes and PSO3_CharAppearance_ValidateAndFix 0x80186820 checks), native big-endian.
                 +0x420  game data (0x358C bytes); +0x008 = 0xA205B064 marks a used slot (the load check).
                 +0x420 + 0x1390  battle stats (PSO3_GetBattleStats 0x802A25A4); their +0x1FCC is the rating
                         (PSO3_LossRating_Get 0x802A0D98). The level the game shows (CLv) is rating / 100
                         (PSO3_LossRating_GetDisplay 0x802A1624, truncating); the game also copies it to identity +0x364
                         (PSO3_BattleStats_GetLossRatingDisplay 0x802A1344).
Read-only: nothing here writes a save.
"""
from __future__ import annotations

import struct
import zlib
from pathlib import Path

from .formats import FormatError

GCI_HEADER = 0x40
FILE_HEADER = 0x2048
BLOCK_SIZE = 0x194B0
SLOT_SIZE, SLOTS = 0x39B4, 7
RECORD_AT = 0x374            # slot + 4 (identity) + 0x370
USED_AT, USED_MARK = 0x428, 0xA205B064
RATING_AT = 0x420 + 0x1390 + 0x1FCC
TOKEN_AT = FILE_HEADER + 0x118
REGIONS = {"P": "PAL", "E": "USA", "J": "Japan"}
CLASSES = ("HUmar", "HUnewearl", "HUcast", "RAmar", "RAcast", "RAcaseal", "FOmarl", "FOnewm", "FOnewearl", "HUcaseal",
           "FOmar", "RAmarl")     # class enum, name table 0x8046557C
SECTION_IDS = ("Viridia", "Greennill", "Skyly", "Bluefull", "Purplenum", "Pinkal", "Redria", "Oran", "Yellowboze",
               "Whitill")
M32 = 0xFFFFFFFF


class V2:
    """The V2 32-bit generator / stream cipher (PSO3_V2Crypt_Init / _Next / _Crypt, 0x8002A6D4 / 0x8002A73C / 0x8002A794)."""
    def __init__(self, seed):
        w = [0] * 56
        w[55] = seed & M32
        k, j = 1, seed & M32
        for n in range(1, 55):
            i = (21 * n) % 55
            w[i] = k
            k = (j - k) & M32
            j = w[i]
        self.w = w
        for _ in range(4):
            self._mix()
        self.i = 55

    def _mix(self):
        w = self.w
        for i in range(1, 25):
            w[i] = (w[i] - w[i + 31]) & M32
        for i in range(25, 56):
            w[i] = (w[i] - w[i - 24]) & M32

    def next(self):
        self.i += 1
        if self.i > 55:
            self._mix()
            self.i = 1
        return self.w[self.i]


def _words(data):
    return list(struct.unpack(">%dI" % (len(data) // 4), data[:len(data) // 4 * 4]))


def decrypt_block(block, token):
    """PSO3_DecryptBlock with both tokens equal: (plain block, CRC ok)."""
    if len(block) != BLOCK_SIZE:
        raise FormatError("Unexpected character block size")
    v2 = V2(token)                                   # pass 1: PSO3_LFG_Init's shuffle, then the inverse permutation
    s = list(range(256))
    for i in range(0xFF, -1, -1):
        j = (((i + 1) & 0xFFFF) * (v2.next() >> 16) & M32) >> 16
        s[i], s[j] = s[j], s[i]
    inverse = [0] * 256
    for i in range(256):
        inverse[s[i]] = i
    out = bytearray(block)
    for base in range(0, len(block) - len(block) % 256, 256):
        chunk = block[base:base + 256]
        for i in range(256):
            out[base + inverse[i]] = chunk[i]
    v2 = V2(token)                                   # pass 2: word = stream - word
    words = [(v2.next() - w) & M32 for w in _words(out)]
    key = words[-1]                                  # pass 3: V2 keyed by the last word, over the rest
    v2 = V2(key)
    words = [w ^ v2.next() for w in words[:-1]] + [key]
    plain = struct.pack(">%dI" % len(words), *words)
    zeroed = b"\0\0\0\0" + plain[4:]
    return plain, (zlib.crc32(zeroed) & M32) == struct.unpack_from(">I", plain, 0)[0]


def card_file(path):
    """The card file inside a .gci (after its 0x40-byte directory entry)."""
    data = Path(path).read_bytes()
    if len(data) < GCI_HEADER + FILE_HEADER:
        raise FormatError("Not a memory card file: " + Path(path).name)
    return data[GCI_HEADER:]


def find_saves(folder):
    """[(character .gci, system .gci, card label, region code)] below a saves folder (card_a, card_b, ...)."""
    folder = Path(folder)
    found = []
    for character in sorted(folder.rglob("*-PSO3_CHARACTER.gci")):
        prefix = character.name[:-len("PSO3_CHARACTER.gci")]
        system = character.with_name(prefix + "PSO3_SYSTEM.gci")
        if not system.is_file():
            continue
        code = prefix.rstrip("-").split("-")[-1] if "-" in prefix else ""
        label = str(character.parent.relative_to(folder)) if character.parent != folder else folder.name
        found.append((character, system, label.replace("\\", "/"), code))
    return found


def name_of(record, region):
    raw = record[:16].split(b"\0")[0]
    if raw[:1] == b"\t" and len(raw) > 1:      # colour prefix (tab + letter) some names carry
        raw = raw[2:]
    return raw.decode("shift_jis" if region == "J" else "latin-1", "replace")


def read_characters(character, system, label="", code=""):
    """The used slots of one card's PSO3_CHARACTER: [{save, region, slot, name, class, section_id, level, record}]."""
    token = struct.unpack_from(">I", card_file(system), TOKEN_AT)[0]
    raw = card_file(character)
    if len(raw) < FILE_HEADER + BLOCK_SIZE:
        raise FormatError("PSO3_CHARACTER is too short: " + Path(character).name)
    block, crc = decrypt_block(raw[FILE_HEADER:FILE_HEADER + BLOCK_SIZE], token)
    if not crc:
        raise FormatError("PSO3_CHARACTER does not decrypt with its PSO3_SYSTEM token (CRC mismatch): " + Path(character).name)
    region = code[3:4] if len(code) >= 4 else ""
    rows = []
    for slot in range(SLOTS):
        base = slot * SLOT_SIZE
        if struct.unpack_from(">I", block, base + USED_AT)[0] != USED_MARK:
            continue
        record = bytes(block[base + RECORD_AT:base + RECORD_AT + 0x50])
        cls, section = record[0x31], record[0x30]
        name = name_of(record, region)
        if not name.strip() or cls >= len(CLASSES):
            continue
        rating = struct.unpack_from(">i", block, base + RATING_AT)[0]
        rows.append({"save": label, "region": REGIONS.get(region, code or "?"), "game_code": code, "slot": slot,
                     "file": str(character), "name": name, "class_index": cls, "class": CLASSES[cls],
                     "section_index": section % 10, "section_id": SECTION_IDS[section % 10],
                     "level": int(rating / 100), "record": record})
    return rows


def scan(folder):
    """(characters, problems) for every Episode III save below a saves folder."""
    characters, problems = [], []
    for character, system, label, code in find_saves(folder):
        try:
            characters += read_characters(character, system, label, code)
        except (OSError, FormatError, struct.error) as error:
            problems.append(f"{label} {code}: {error}")
    return characters, problems
