"""Game tables of an Episode I&II build that is not in game_profiles.json (pso_ep3_caelum_modkit_ep12.md phase 8).

Known builds carry their table addresses in game_profiles.json. A build the Modkit does not know yet (the non-Plus
Japan release, another revision) opens as "unverified"; this module then looks for the same tables in its PsoV3.dol
the way they were found on the four known builds, and only accepts a table found exactly once:

- character_tables (character_catalog): the class texture partitions are the 16-byte records {id, count,
  -> "PL?TEX.AFS", -> names} whose first two name PLATEX.AFS and PLBTEX.AFS; the part descriptors are the 0x2C-byte
  records whose +0x1C names "plAbdy00.nj" and the next one "plBbdy00.nj"; the morph stride / start arrays are the
  19-word arrays below (the same words on Episode III PAL / USA / Japan and the four Episode I&II builds). The search
  returns the known addresses on all seven builds (temp/ep12_phase7_1113/find_char_tables.py).
- motion_sets (motion_catalog): the lobby (2 rows) and field (6 rows) motion-set tables {row -> 19 weapon kinds ->
  motion list}; the first list of each is searched byte for byte, then the pointer arrays (every list must hold chunk
  numbers below 600, the library's limit) (temp/ep12_phase7_1113/find_motion_tables.py).

Quest scripts and placement types need no addresses: the quest VM decoders and the object types are the same on every
known build (phase 4), so unverified builds use them as they are.

Results are kept per PsoV3.dol SHA-256 for the session (located)."""
import struct

from .formats import FormatError

MORPH_STRIDE = (2, 2, 6, 2, 6, 6, 2, 2, 2, 6, 2, 2, 2, 2, 2, 2, 2, 2, 2)
MORPH_START = (0, 14, 28, 70, 84, 126, 168, 182, 196, 210, 252, 266, 280, 294, 308, 322, 336, 350, 364)
CLASSES = 19
# The first motion list of each set (row 0, weapon kind 0), Episode III PAL 0x80469630 / 0x80466270.
MOTION_LISTS = {
    "lobby": ((201, 200, 207, 201, 200, 207, 202, 204, 109, 199, 196, 153, 91, 155, 178, 173, 194, 126, 205, 174, 187,
               137, 206, 164, 87) + tuple(range(208, 239)), 2),
    "field": ((193, 194, 195, 196, 197, 198, 199, 200, 201, 202, 203, 204, 205, 109, 206, 207), 6),
}
VARIANTS = 19
MAX_CHUNK = 600

_LOCATED = {}


class _Dol:
    def __init__(self, data):
        if len(data) < 0x100:
            raise FormatError("Not a DOL")
        self.data = data
        self.offsets = struct.unpack_from(">18I", data, 0)
        self.addresses = struct.unpack_from(">18I", data, 0x48)
        self.sizes = struct.unpack_from(">18I", data, 0x90)

    def a2f(self, address):
        for o, a, s in zip(self.offsets, self.addresses, self.sizes):
            if o and a <= address < a + s:
                return o + address - a
        return None

    def u32(self, address):
        at = self.a2f(address)
        if at is None or at + 4 > len(self.data):
            return None
        return struct.unpack_from(">I", self.data, at)[0]

    def cstr(self, address):
        at = self.a2f(address) if address else None
        if at is None:
            return None
        end = self.data.find(b"\0", at, at + 64)
        return self.data[at:end] if end >= 0 else None

    def find(self, needle, aligned=True):
        out = []
        for o, a, s in zip(self.offsets, self.addresses, self.sizes):
            if not (o and s):
                continue
            data = self.data[o:o + s]
            i = data.find(needle)
            while i >= 0:
                if not aligned or i % 4 == 0:
                    out.append(a + i)
                i = data.find(needle, i + 1)
        return out

    def pointing_at(self, address):
        return self.find(struct.pack(">I", address))


def _words(values):
    return b"".join(struct.pack(">I", v) for v in values)


def _string(dol, text):
    return [a for a in dol.find(text.encode("ascii") + b"\0", aligned=False)
            if a % 4 == 0 or dol.data[dol.a2f(a) - 1] == 0]


def _one(candidates):
    found = sorted(set(candidates))
    return found[0] if len(found) == 1 else None


def character_tables(dol):
    def name_at(record, field):
        text = dol.cstr(dol.u32(record + field) or 0)
        return text.decode("ascii", "replace") if text else None
    partitions = []
    for s in _string(dol, "PLATEX.AFS"):
        for w in dol.pointing_at(s):
            if (name_at(w - 8 + 16, 8) or "").upper() == "PLBTEX.AFS":
                partitions.append(w - 8)
    descriptors = []
    for s in _string(dol, "plAbdy00.nj"):
        for w in dol.pointing_at(s):
            if name_at(w - 0x1C + 0x2C, 0x1C) == "plBbdy00.nj":
                descriptors.append(w - 0x1C)
    found = {"texture_partitions": _one(partitions), "descriptors": _one(descriptors),
             "morph_stride": _one(dol.find(_words(MORPH_STRIDE))), "morph_start": _one(dol.find(_words(MORPH_START)))}
    if None in found.values():
        return None
    for i in range(CLASSES):   # every class names its own texture archive
        name = name_at(found["texture_partitions"] + i * 16, 8) or ""
        if not (name.upper().startswith("PL") and name.upper().endswith("TEX.AFS")):
            return None
    return {k: hex(v) for k, v in found.items()}


def motion_sets(dol):
    out = {}
    for name, (first, rows) in MOTION_LISTS.items():
        count = len(first)

        def valid_list(address):
            if address is None:
                return False
            values = [dol.u32(address + 4 * k) for k in range(count)]
            return all(v is not None and v < MAX_CHUNK for v in values)

        def valid_row(address):
            return address is not None and all(valid_list(dol.u32(address + 4 * v)) for v in range(VARIANTS))

        tables = []
        for list_address in dol.find(_words(first)):
            for row_array in dol.pointing_at(list_address):
                if not valid_row(row_array):
                    continue
                for table in dol.pointing_at(row_array):
                    if all(valid_row(dol.u32(table + 4 * r)) for r in range(rows)):
                        tables.append(table)
        table = _one(tables)
        if table is None:
            return None
        out[name] = hex(table)
    return out


def locate(dol_bytes):
    """{"character_tables": {...} or None, "motion_sets": {...} or None} for a PsoV3.dol."""
    dol = _Dol(dol_bytes)
    return {"character_tables": character_tables(dol), "motion_sets": motion_sets(dol)}


def located(dol_sha256):
    """The tables found earlier this session for a DOL (for_report), or None."""
    return _LOCATED.get(dol_sha256)


def for_report(report):
    """The located tables of an open Episode I&II disc whose build is not in game_profiles.json (searched once per
    session per DOL); None when the DOL cannot be read."""
    sha = (report.get("identity") or {}).get("dol_sha256")
    if not sha:
        return None
    if sha not in _LOCATED:
        from .catalog import resolve
        roots = [a for a in report["assets"] if a["depth"] == 0 and a["name"].lower() == "psov3.dol"]
        if len(roots) != 1:
            return None
        try:
            _LOCATED[sha] = locate(resolve(report, roots[0]["id"]))
        except (FormatError, OSError, ValueError):
            _LOCATED[sha] = None
    return _LOCATED[sha]
