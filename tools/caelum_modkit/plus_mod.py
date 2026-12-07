"""Convert the fan mod "Episode III Plus" into the open project (File > Convert Plus Mod…).

Episode III Plus (by Gigobooma, extended by Matt) is made for the NTSC-U (USA) disc: its root folder replaces
PsoV3.dol, PsoCardDataTbl_Base.prs, TextCardE.bin, cardtex_full.afs, TextEnglish.pr2/.pr3 and opening.bnr. Caelum runs
one PAL program for every disc and never runs a disc's PsoV3.dol, so the Plus executable cannot be used as it is
(pso_ep3_plus.md). This converter reads what Plus changes and writes it into the project, as one Undo step:
- the card table and the English card text (as an imported modpack: card rows, through modpack_import._cards);
- the card pictures Plus adds or changes (the members of cardtex_full.afs that differ from the project's disc);
- the COM decks of its PsoV3.dol that differ from the disc's (com_decks.py: caelum_com_decks.txt);
- its executable rules (game_rules.py: caelum_game_rules.txt), read from the Plus PsoV3.dol at the USA addresses:
    pack sizes      u32[10] 0x8041FB98 (PAL 0x804216A8) and the loss count `li r5,N` at 0x802C2110 (PAL 802C2C18)
    new-save cards  s16[128] 0x80423750 (PAL 0x80425260)
    card order      0x80428718 (PAL 0x8042A228), count u32 0x80581CD0 (PAL r2-0x3260); Plus stores it as u16 when the
                    load at 0x8027937C is `lhzx` (stock: `lwzx`, s32)
    deck check      PSO3_Deck_Validate at 0x8030A7E4 (PAL 8030B420) = `li r3,0; blr`
    collection      PSO3_CardCollection_Validate at 0x802A0E34 (PAL 802A182C) = `blr`
    sound chat      ids 0x8042B690 (PAL 0x8042D1A8), count `cmpwi r3,N` at 0x8030B59C, u16 when 0x8030B5B4 is `lhzx`;
                    labels text group 2 0x1AE + i of the Plus TextEnglish
Not converted: the server address (ragol.org; Caelum has its own server settings), the chat word filter and the disc
banner opening.bnr. The rest of the Plus TextEnglish matches the USA text (only the two sound names are new).
"""
import copy
import hashlib
import io
import struct
import zipfile
from pathlib import Path

from .formats import FormatError, children, prs_decode

USA_HEADER_SHA256 = "5cdd55cdc6b9e22383fb1f03f0c7396a4e8b2b26db12b5de691aebecff1dba5c"   # PsoV3.dol 0x000-0x0FF, GPSE8P
USA_DOL_SIZE = 4785536
FILES = ("PsoV3.dol", "PsoCardDataTbl_Base.prs", "TextCardE.bin", "cardtex_full.afs", "TextEnglish.pr2", "TextEnglish.pr3")
PACK_TABLE, PACK_LOSS = 0x8041FB98, 0x802C2110
STARTER = 0x80423750
CATALOG, CATALOG_COUNT, CATALOG_LOAD = 0x80428718, 0x80581CD0, 0x8027937C
DECK_CHECK, COLLECTION_CHECK = 0x8030A7E4, 0x802A0E34
SOUNDS, SOUND_COUNT, SOUND_LOAD = 0x8042B690, 0x8030B59C, 0x8030B5B4
LWZX_CATALOG, LHZX_CATALOG = 0x7C1BE82E, 0x7C1BEA2E
LWZX_SOUND, LHZX_SOUND = 0x7C63002E, 0x7C63022E
LI_R3_0, BLR = 0x38600000, 0x4E800020
SOUND_TEXT_BASE = 0x1AE          # PSO3_Text_GetGroup2ViaThunk 8030C1C4: text group 2, 0x1AE + index


class PlusDol:
    """The Plus PsoV3.dol, read by USA address."""

    def __init__(self, data):
        from .music_catalog import Dol
        if len(data) != USA_DOL_SIZE or hashlib.sha256(data[:0x100]).hexdigest() != USA_HEADER_SHA256:
            raise FormatError("This PsoV3.dol is not from Episode III Plus for the USA (NTSC-U) disc. "
                              "Choose the root folder of an Episode III Plus download.")
        self.dol = Dol(data)

    def bytes(self, address, size):
        at = self.dol.offset(address)
        if at is None or at + size > len(self.dol.data):
            raise FormatError("The Plus PsoV3.dol is damaged.")
        return self.dol.data[at:at + size]

    def u32(self, address):
        return struct.unpack(">I", self.bytes(address, 4))[0]


def find_folder(folder):
    """The folder holding the Plus files: the one chosen, or its 'root' subfolder (the download's layout)."""
    folder = Path(folder)
    for candidate in (folder, folder / "root"):
        if (candidate / "PsoV3.dol").is_file():
            return candidate
    raise FormatError("This folder has no PsoV3.dol. Choose the \"root\" folder of the Episode III Plus download.")


def read_files(folder):
    folder = find_folder(folder)
    found = {}
    for name in FILES:
        path = folder / name
        if path.is_file():
            if path.stat().st_size > 256 << 20:
                raise FormatError(f"{name} is too large to be an Episode III file.")
            found[name] = path.read_bytes()
    for name in ("PsoCardDataTbl_Base.prs", "TextCardE.bin"):
        if name not in found:
            raise FormatError(f"The Plus folder is missing {name}.")
    return found


# ---- the executable's rules ----

def rules_of(plus, project_sounds, labels):
    """game_rules model of the Plus executable. project_sounds: the 39 stock sound ids of the project's disc."""
    from . import game_rules
    model = game_rules.empty()
    pack = list(struct.unpack(">10I", plus.bytes(PACK_TABLE, 40)))
    if not all(1 <= v <= game_rules.PACK_MAX for v in pack):
        raise FormatError("The card pack table of this PsoV3.dol has unexpected values; this Plus version is not supported.")
    if tuple(pack) != game_rules.STOCK_PACK:
        model["pack_cards"] = pack
    word = plus.u32(PACK_LOSS)
    if word >> 16 != 0x38A0 or not 1 <= (word & 0xFFFF) <= game_rules.PACK_MAX:
        raise FormatError("This PsoV3.dol has unexpected code at the card pack roll; this Plus version is not supported.")
    if word & 0xFFFF != game_rules.STOCK_LOSS:
        model["pack_cards_loss"] = word & 0xFFFF
    starter = [v for v in struct.unpack(">128h", plus.bytes(STARTER, 256)) if v > 0]
    if not starter or any(v > game_rules.CARD_MAX for v in starter):
        raise FormatError("The new-save card list of this PsoV3.dol has unexpected values.")
    model["starter_cards"] = starter
    load, count = plus.u32(CATALOG_LOAD), plus.u32(CATALOG_COUNT)
    if load not in (LWZX_CATALOG, LHZX_CATALOG) or not 1 <= count <= game_rules.CATALOG_MAX:
        raise FormatError("This PsoV3.dol has unexpected code at the deck editor's card list; this Plus version is not supported.")
    width = 2 if load == LHZX_CATALOG else 4
    catalog = struct.unpack(">%d%s" % (count, "H" if width == 2 else "i"), plus.bytes(CATALOG, count * width))
    if not all(1 <= v <= game_rules.CARD_MAX for v in catalog):
        raise FormatError("The deck editor's card list of this PsoV3.dol has unexpected values.")
    model["catalog"] = list(dict.fromkeys(catalog))     # Plus 2.6 lists two cards twice: once is enough
    model["deck_check"] = not (plus.u32(DECK_CHECK) == LI_R3_0 and plus.u32(DECK_CHECK + 4) == BLR)
    model["collection_check"] = plus.u32(COLLECTION_CHECK) != BLR
    compare, load = plus.u32(SOUND_COUNT), plus.u32(SOUND_LOAD)
    if compare >> 16 != 0x2C03 or load not in (LWZX_SOUND, LHZX_SOUND):
        raise FormatError("This PsoV3.dol has unexpected code at the sound chat; this Plus version is not supported.")
    n, width = compare & 0xFFFF, 2 if load == LHZX_SOUND else 4
    if not game_rules.STOCK_SOUNDS <= n <= game_rules.STOCK_SOUNDS + game_rules.SOUNDS_MAX:
        raise FormatError("The sound chat list of this PsoV3.dol has an unexpected length.")
    sounds = struct.unpack(">%d%s" % (n, "H" if width == 2 else "I"), plus.bytes(SOUNDS, n * width))
    if project_sounds is not None and list(sounds[:game_rules.STOCK_SOUNDS]) != list(project_sounds):
        raise FormatError("The sound chat list of this PsoV3.dol does not start with the game's own sounds.")
    for i, sound in enumerate(sounds[game_rules.STOCK_SOUNDS:], game_rules.STOCK_SOUNDS):
        label = (labels or {}).get(i) or f"Sound {i + 1}"
        model["chat_sounds"].append((sound, game_rules.check_label(label)))
    return model


def stock_sounds(project):
    """The 39 sound-chat sound ids of the project's PsoV3.dol (PAL 0x8042D1A8), found by the table's first entries."""
    from .music_catalog import dol_of
    dol = dol_of(project.report, project)
    head = struct.pack(">5I", 0x8025, 0x8026, 0x8227, 0x852D, 0x8030)
    for o, a, s in dol.sections:
        at = dol.data.find(head, o, o + s)
        if at >= 0 and at % 4 == 0:
            return list(struct.unpack_from(">39I", dol.data, at))
    return None


def sound_labels(files):
    """{sound index: name} from the Plus TextEnglish (group 2, 0x1AE + index), read leniently: Plus's text tool writes
    its own relocation header, so only the string tables are walked (root = last 8 bytes, as the game's loader)."""
    if "TextEnglish.pr2" not in files:
        return {}
    try:
        pr2 = next(children("TextEnglish.pr2", files["TextEnglish.pr2"]))[2]
        word = lambda o: struct.unpack_from(">I", pr2, o)[0]
        groups = word(len(pr2) - 4)
        start = word(groups + 8)                          # group 2
        out = {}
        for i in range(39, 39 + 16):
            target = word(start + 4 * (SOUND_TEXT_BASE + i))
            if not 0 <= target < len(pr2):
                break
            text = pr2[target:pr2.index(b"\0", target)].decode("latin-1").strip()
            if text:
                out[i] = text
        return out
    except (FormatError, StopIteration, struct.error, ValueError, IndexError):
        return {}


# ---- COM decks ----

def deck_changes(project, plus):
    """{number: deck} of the Plus COM decks that differ from the project's disc."""
    from . import com_decks
    address, count = com_decks.find_table(plus.dol)
    stock = com_decks.stock_decks(project.report, project)
    if address is None or count != len(stock):
        raise FormatError("The COM deck table of this PsoV3.dol was not found; this Plus version is not supported.")
    out = {}
    for row in stock:
        r = plus.bytes(address + row["number"] * com_decks.RECORD, com_decks.RECORD)
        ids = struct.unpack_from(">31H", r, 4)
        deck = {"sc": ids[0], "cards": list(ids[1:]), "ai": struct.unpack_from(">b", r, 0x68)[0],
                "unlock": struct.unpack_from(">I", r, 0x6C)[0]}
        if (deck["sc"], deck["cards"], deck["ai"], deck["unlock"]) != (row["sc"], row["cards"], row["ai"], row["unlock"]):
            out[row["number"]] = deck
    return out


# ---- card text ----

def tidy_card_text(data):
    """(TextCardE bytes, [card numbers fixed]): Plus 2.6 shortened some cards' text in place and left the old bytes'
    page breaks behind (card 44: 16 empty pages and a lone line break after the real three). The game shows nothing for
    them; the Modkit's card text reader refuses more than nine pages, so trailing empty pages are dropped (and the
    stray line break moves back onto the last page)."""
    from .card_text import STRIDE, COUNT
    if len(data) != COUNT * STRIDE + 4:
        return data, []
    out, fixed = bytearray(data), []
    for ordinal in range(COUNT - 1):
        row = bytes(out[ordinal * STRIDE:(ordinal + 1) * STRIDE])
        end = row.find(b"\0")
        used = len(row.rstrip(b"\0"))
        if end < 0 or used <= end:
            continue
        pages = row[end + 1:used].split(b"\0")
        keep = len(pages)
        while keep > 1 and pages[keep - 1] in (b"", b"\n"):
            keep -= 1
        if keep == len(pages) or b"" not in pages[keep:]:
            continue
        kept = pages[:keep]
        if b"\n" in pages[keep:] and not kept[-1].endswith(b"\n"):
            kept[-1] += b"\n"
        body = row[:end + 1] + b"\0".join(kept)
        out[ordinal * STRIDE:(ordinal + 1) * STRIDE] = body.ljust(STRIDE, b"\0")
        fixed.append(ordinal + 1)
    return bytes(out), fixed


# ---- card pictures ----

def changed_members(project, afs, progress=lambda message: None):
    """{member: PRS-compressed GVM} of the Plus cardtex_full.afs members whose picture differs from the project's disc."""
    from . import card_art
    if afs[:4] != b"AFS\0":
        raise FormatError("The Plus cardtex_full.afs is not an AFS archive.")
    count = struct.unpack_from("<I", afs, 4)[0]
    disc, base, table = card_art._table(project.report)
    if count < card_art.MEMBERS or 8 + 8 * count > len(afs):
        raise FormatError("The Plus cardtex_full.afs has too few card pictures.")
    out = {}
    for member in range(card_art.MEMBERS):
        if member % 500 == 0:
            progress(f"Comparing card pictures ({member + 1} of {card_art.MEMBERS})…")
        offset, size = struct.unpack_from("<II", afs, 8 + 8 * member)
        stock_offset, stock_size = struct.unpack_from("<II", table, 8 * member)
        if not size or offset + size > len(afs) or not stock_size:
            continue
        raw = afs[offset:offset + size]
        if size == stock_size and raw == disc.read(base + stock_offset, stock_size):
            continue
        if prs_decode(raw)[0] != prs_decode(disc.read(base + stock_offset, stock_size))[0]:
            out[member] = raw
    return out


# ---- the whole conversion ----

def analyse(project, folder, progress=lambda message: None):
    """Read the Plus folder and work out every change, without touching the project: a plan for apply()."""
    from . import game_profiles, card_art
    if game_profiles.is_ep12(project.report):
        raise FormatError("Episode III Plus needs a project made from an Episode III disc.")
    region = project.report["identity"]["region"]
    if region not in ("pal", "usa"):
        raise FormatError("Episode III Plus is an English mod: open a project made from the European (PAL) or USA disc.")
    progress("Reading the Plus files…")
    files = read_files(folder)
    plus = PlusDol(files["PsoV3.dol"])
    rules = rules_of(plus, stock_sounds(project), sound_labels(files))
    progress("Comparing COM decks…")
    decks = deck_changes(project, plus)
    members = changed_members(project, files["cardtex_full.afs"], progress) if "cardtex_full.afs" in files else {}
    text, tidied = tidy_card_text(files["TextCardE.bin"])
    pack = {"PsoCardDataTbl_Base.prs": files["PsoCardDataTbl_Base.prs"], "TextCardE.bin": text}
    pack.update({card_art.member_name(m): data for m, data in members.items()})
    return {"rules": rules, "decks": decks, "pack": pack, "members": sorted(members), "region": region,
            "tidied_text": tidied}


def _zip(files, region):
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("mod.txt", f"name=Episode III Plus\nauthor=Gigobooma and Matt\nversion=1\nregion={region}\n")
        for name, data in files.items():
            z.writestr(name, data)
    return out.getvalue()


def apply(project, plan, progress=lambda message: None):
    """Write the plan into the project as ONE Undo step (Plus wins over the project's own edits of the same things).
    Returns {'cards', 'art', 'decks', 'skipped_decks', 'rules'} for the report."""
    from . import modpack_import, com_decks, game_rules
    state = copy.deepcopy(project.state)
    start = project.state["cursor"]
    try:
        progress("Importing the card table, card text and pictures…")
        modpack_import.import_pack(project, _zip(plan["pack"], plan["region"]), ["Cards"], overwrite=True,
                                   merge_cards=False, progress=progress)
        progress("Writing the game rules…")
        game_rules.save(project, plan["rules"], note="Episode III Plus rules")
        progress("Writing COM decks…")             # (after the rules: their deck check decides what a deck may hold)
        model = com_decks.load(project)
        records = com_decks.card_table(project.report, project)
        allowed = {sc for sc, _, _ in com_decks.characters(project.report, project, records)}
        check = com_decks.deck_check(project)
        skipped = []
        for number, deck in sorted(plan["decks"].items()):
            row = dict(deck, number=number)
            if any(fatal for fatal, _ in com_decks.problems(row, records, allowed, check)):
                skipped.append(number)
                continue
            model["decks"][number] = {**deck, "name": model["decks"].get(number, {}).get("name")}
        com_decks.save(project, model, note="Episode III Plus COM decks")
        history = project.state["history"]
        if project.state["cursor"] > start + 1:            # one Undo step: keep only the final state
            del history[start + 1:project.state["cursor"]]
            project.state["cursor"] = start + 1
        return {"decks": len(plan["decks"]) - len(skipped), "skipped_decks": skipped, "art": len(plan["members"]),
                "rules": game_rules.summary(plan["rules"])}
    except Exception:
        project.state = state
        project.attach_new_files()
        raise
