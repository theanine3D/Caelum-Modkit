"""Episode I&II sound bank checks in PsoV3.dol: an edited sound.bin needs a matching executable.

pso-decomp src/pso/audio/SoundControlState.cpp: init_sound_aux_effects allocates each bank's .sdir buffer from
sound_bank_file_sizes, and update_sound_bank_load reads the four files of a bank (SOUND.BIN, AFS partition 0, members
4 * bank + 0..3: .proj, .pool, .sdir, .samp), computes calculate_crc16_ccitt over sound_bank_file_sizes[file] bytes and
pushes the group (sndPushGroup) only when every CRC equals sound_bank_file_crc16[file]. A bank whose bytes differ from
those tables is never loaded, so the game plays none of its sounds. The CRC is CRC-16/XMODEM (polynomial 0x1021,
start 0, no reflection: binascii.crc_hqx with 0).

The tables carry no symbols on the disc, so they are found by content: the stock sizes as big-endian u32[152] and the
stock CRCs as big-endian u16[152], each exactly once in the DOL (USA, Europe, Plus USA and Plus Japan:
file offsets 0x4BC570 / 0x4C14A8 / 0x4C10B8 / 0x4C17E0, the CRCs 0x4C8 bytes later)."""
import binascii
import struct

from .formats import EP12_SOUND_FILES, FormatError, children


def members(sound_bin):
    """The 152 bank files of an Episode I&II sound.bin, in AFS order."""
    files = [raw for _, _, raw in children("sound.bin", sound_bin)]
    if len(files) != len(EP12_SOUND_FILES):
        raise FormatError(f"sound.bin holds {len(files)} files; Episode I&II's holds {len(EP12_SOUND_FILES)}")
    return [bytes(f) for f in files]


def tables(files):
    """(sizes table bytes, CRC table bytes) as the DOL stores them for these bank files."""
    return (b"".join(struct.pack(">I", len(f)) for f in files),
            b"".join(struct.pack(">H", binascii.crc_hqx(f, 0)) for f in files))


def _once(dol, needle, what):
    at = dol.find(needle)
    if at < 0 or dol.find(needle, at + 1) >= 0:
        raise FormatError(f"PsoV3.dol: the sound bank {what} table was not found exactly once, so an edited sound.bin "
                          "cannot be matched to this executable")
    return at


def patch(dol, stock_sound_bin, sound_bin):
    """PsoV3.dol with the size and CRC tables of sound_bin; the tables are found by the stock sound.bin's values."""
    old, new = members(stock_sound_bin), members(sound_bin)
    old_sizes, old_crcs = tables(old)
    new_sizes, new_crcs = tables(new)
    sizes_at, crcs_at = _once(dol, old_sizes, "size"), _once(dol, old_crcs, "CRC")
    out = bytearray(dol)
    out[sizes_at:sizes_at + len(new_sizes)] = new_sizes
    out[crcs_at:crcs_at + len(new_crcs)] = new_crcs
    return bytes(out)


def grown(stock_sound_bin, sound_bin):
    """Names of bank files larger than stock (the game allocates each from the size table at load time)."""
    return [name for name, a, b in zip(EP12_SOUND_FILES, members(stock_sound_bin), members(sound_bin)) if len(b) > len(a)]
