"""The battle announcer: the voice that calls each battle phase ("Dice", "Set", ...) as its banner comes up.

Traced 2026-11-13 (temp/narrator_1113): PSO3_TCAeFrmPhase_Update (0x80215608, PAL) shows the phase banner and, when the
phase changes, plays SE_Play (0x80130608) with the sound id of a 12-word table indexed by phase: table base
0x80474908 + 0x60 = 0x80474968 on PAL (USA 0x80472598, Japan 0x80471880; the same words on all three). Phases 3-8
have a sound: 0x00051443, 0x00051448, 0x00051445, 0x00051444, 0x00051446, 0x00051447; the low byte is the entry of
the system sound group's FX table, so the six lines are system FX 266-271, samples 435-440 of sound.bin's system
group (system.sdir / system.samp). Replays with PSO_AUDIO_LOG=1 (creature_spawns, item_card_test) play them at the
phase changes the game logs (EndPhaseDice -> the Set line, EndPhaseSet -> Move, EndPhaseMove -> Action).

lines(report) finds the table in the disc's own PsoV3.dol (no table: no announcer group, e.g. Episode I&II) and
resolves each line to its FX number, sample id and the sample's index in system.sdir."""
import struct

from .formats import FormatError

TABLE_WORDS = (0x00051443, 0x00051448, 0x00051445, 0x00051444, 0x00051446, 0x00051447)   # phases 3..8
GROUP = "system"
# Phase index (the TCAeFrmPhase table row) -> what the voice announces.
PHASES = {3: "Dice phase", 4: "Draw phase", 5: "Move phase", 6: "Set phase", 7: "Action phase", 8: "Defense phase"}


def _dol(report):
    from .catalog import resolve
    roots = [a for a in report["assets"] if a["depth"] == 0 and a["name"].lower() == "psov3.dol"]
    return resolve(report, roots[0]["id"]) if len(roots) == 1 else None


def _table_address(dol):
    pattern = b"".join(struct.pack(">I", w) for w in TABLE_WORDS)
    at = dol.find(pattern)
    if at < 0 or dol.find(pattern, at + 1) >= 0:
        return None
    offsets, addresses, sizes = (struct.unpack_from(">18I", dol, k) for k in (0, 0x48, 0x90))
    for o, a, s in zip(offsets, addresses, sizes):
        if o and o <= at < o + s:
            return a + at - o - 12   # the table starts three words before phase 3
    return None


def _bank(report, suffix):
    found = [a for a in report["assets"] if a["name"] == f"{GROUP}.{suffix}" and a["depth"] == 1
             and a["locator"][0].get("path", "").lower() == "sound.bin"]
    return found[0] if len(found) == 1 else None


_CACHE = {}


def lines(report):
    """[{"phase", "label", "sound_id", "fx", "sample_id", "index", "samp", "sdir", "table"}] in phase order, or [] when
    the disc has no announcer table. Worked out once per catalog (the Audio tab asks on every refresh)."""
    key = (id(report), len(report.get("assets", [])), (report.get("identity") or {}).get("fst_sha256"))
    if key not in _CACHE:
        if len(_CACHE) > 4:
            _CACHE.clear()
        _CACHE[key] = _lines(report)
    return [dict(row) for row in _CACHE[key]]


def _lines(report):
    from . import game_profiles, musyx
    from .catalog import resolve
    if game_profiles.is_ep12(report):
        return []
    dol = _dol(report)
    table = _table_address(dol) if dol else None
    samp, sdir, proj = _bank(report, "samp"), _bank(report, "sdir"), _bank(report, "proj")
    if table is None or not (samp and sdir and proj):
        return []
    project_bytes = resolve(report, proj["id"])
    start = struct.unpack_from(">I", project_bytes, 0x1C)[0]
    count = struct.unpack_from(">H", project_bytes, start)[0]
    fx_of = [struct.unpack_from(">H", project_bytes, start + 4 + i * 10)[0] for i in range(count)]
    hints = musyx.names(GROUP)
    rows = musyx.samples(resolve(report, sdir["id"]))
    index_of = {row["id"]: row["index"] for row in rows}
    out = []
    for phase, word in zip(range(3, 9), TABLE_WORDS):
        entry = word & 0xFF
        if entry >= len(fx_of):
            raise FormatError("The announcer's sound is outside the system sound table")
        fx = fx_of[entry]
        samples = [int(sid) for sid, info in hints.items() if fx in info.get("fx", [])]
        if len(samples) != 1 or samples[0] not in index_of:
            raise FormatError(f"Announcer FX {fx} does not lead to one sample of the {GROUP} sound group")
        out.append({"phase": phase, "label": PHASES[phase], "sound_id": word, "fx": fx, "sample_id": samples[0],
                    "index": index_of[samples[0]], "samp": samp["id"], "sdir": sdir["id"], "table": table})
    return out
