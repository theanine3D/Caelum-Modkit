"""COM decks (Battles tab, Edit COM Decks…): the decks a player picks for a COM seat in Free Battle and at online
battle tables, edited and added through the packed list caelum_com_decks.txt.

How the game uses them (PAL; pso_ep3_caelum_com_decks_plan.md, traced 2026-11-20):
- The table is in PsoV3.dol: 180 records of 0x70 bytes (PAL 0x80425360, USA 0x80423850, Japan 0x804226B0; found
  here by its contents). Record: +0x00 u32 name = text group 0x34 id (PSO3_Text_GetGroup34Safe 802E27E8), +0x04 the
  Story Character card and 30 cards (u16 each), +0x68 AI personality (signed byte = AIPrm.dat record index, always
  one of the character's side: 90 Hunters decks, 90 Arkz decks), +0x6A u16 level (1 in every stock deck), +0x6C u32
  unlock flag (0..179, one per deck).
- PSO3_CardWheel_ResetAndRank 8028C690 sorts the table into 24 folders, one per Story Character (the order of the
  deck editor's character list, PSO3_CardWheel_FindRank 802878C8): a deck is listed when its unlock flag is set
  (PSO3_GlobalFlag_TestBool) and PSO3_Deck_Validate does not report the character as not owned (bit 0x100000). A
  folder holds 12 decks (PSO3_List_AppendTriple 8028FB10 drops more). The deck list (PSO3_TWindow_RuleText_Open
  8028CDA4) greys out a deck that breaks the deck rules. A pick sends the whole deck (name, cards, AI, level) in the
  deck packet (PSO3_TCardEntryMenu_SendDeckSelection 8028BAF8), so other players and the server never look it up;
  Teaserv / newserv check it with verify_deck like any deck.
- Caelum (runtime com_deck_ext.h, 2026-11-20) reads caelum_com_decks.txt from the active modpacks: replaced stock
  decks, new decks after the 180, hidden stock decks, 64 decks per folder and folders for the pack's new Story
  Characters. Older Caelum builds ignore the file. Gameplay data, like caelum_music.txt: online it is read
  only from a pack the server provides for the session.

caelum_com_decks.txt, one entry per line ('#' comments, UTF-8):
    deck <number> sc=<card> ai=<personality> unlock=<always|flag> cards=<30 card ids, comma-separated> [name=<text>]
    hide <number>
number 0..179 replaces that stock deck (every field; without name= it keeps its own, translated name), 180..511 adds
a deck (name= required); within a folder decks follow their numbers. unlock=always lists the deck from the start;
a flag number 0..179 lists it once that flag is set (each stock deck has its own flag; a new deck may share one).

Deck rules checked here follow PSO3_Deck_Validate 8030B420 (pso_ep3_deck_rules.txt) and
PSO3_Card_IsUsableByChar 802788AC -> PSO3_Ability_EvalTargetMode 80278464 (port sys/queue78.c, battle/battle2g.c):
31 cards, the first a Story Character and no other, no creatures in a Hunters deck and no items in an Arkz deck, at
most 3 copies, every card usable by the character (target mode at card +0x92; items never for 0x29B..0x29E), no
assist-class cards (+0x96 0x23..0x24; only the special characters 0x29B..0x29E may use them).
"""
import copy
import re
import struct
from collections import Counter

from .formats import FormatError

SPEC = "caelum_com_decks.txt"
KIND = "COM decks"
RECORD = 0x70
MAX_DECKS = 512                  # runtime cap: numbers 0..511
FOLDER_CAP = 64                  # runtime folder capacity (the game: 12)
GAME_FOLDER_CAP = 12             # PSO3_List_AppendTriple 8028FB10
NAME_BYTES = 24                  # the deck packet copies 0x19 bytes with the terminator
FLAGS = 180                      # stock unlock flags 0..179
NORMAL_SC = tuple(range(1, 9)) + tuple(range(272, 288))
SPECIAL_SC = range(0x29B, 0x29F)  # PSO3_Card_IsIdRange29b 80278CA8
HUNTERS, ARKZ = 0, 1             # card record +0x44 of a Story Character
ITEM, CREATURE = 2, 3
HEADER = ("# Caelum COM decks (Caelum Modkit: Battles tab, Edit COM Decks…)\n"
          "# deck <number> sc=<card> ai=<personality> unlock=<always|flag> cards=<30 ids> [name=<text>] | hide <number>\n")


# ---- the stock table (executable) and names (text group 0x34) ----

def find_table(dol):
    """(address, count) of the COM deck table in a PsoV3.dol (music_catalog.Dol): records whose name ids run 3, 4, 5…
    with a normal Story Character and 30 card ids; (None, 0) when there is none."""
    d = dol.data
    for o, a, s in dol.sections:
        at = d.find(b"\0\0\0\x03", o, o + s)
        while 0 <= at < o + s - RECORD * 3:
            if at % 4 == 0 and all(struct.unpack_from(">I", d, at + i * RECORD)[0] == 3 + i
                                   and struct.unpack_from(">H", d, at + i * RECORD + 4)[0] in NORMAL_SC for i in range(3)):
                n = 0
                while at + (n + 1) * RECORD <= o + s:
                    r = at + n * RECORD
                    text, sc = struct.unpack_from(">IH", d, r)
                    if text != 3 + n or sc not in NORMAL_SC or not all(0 < c < 0x2F0 for c in struct.unpack_from(">30H", d, r + 6)):
                        break
                    n += 1
                return a + at - o, n
            at = d.find(b"\0\0\0\x03", at + 1, o + s)
    return None, 0


def clean_name(raw):
    """A text-archive string as shown in a list: Latin-1, without the leading tab + letter markup."""
    text = raw.decode("latin-1", "replace") if isinstance(raw, bytes) else (raw or "")
    return re.sub(r"^\t.", "", text).strip()


def _names(report, project, language="English"):
    from . import text_archive
    from .music_catalog import current_bytes
    assets = report["assets"]
    try:
        pr2 = next(a for a in assets if a["name"] == f"Text{language}.pr2.decoded")
        pr3 = next(a for a in assets if a["name"] == f"Text{language}.pr3.decoded")
        strings = text_archive.strings(current_bytes(report, project, pr2["id"]), current_bytes(report, project, pr3["id"]))
    except (StopIteration, FormatError, KeyError, ValueError):
        return {}
    encoding = "shift_jis" if language == "Japanese" else "latin-1"
    return {i: re.sub(r"^\t.", "", raw.decode(encoding, "replace")).strip()
            for (group, i), raw in strings.items() if group == 0x34}


def stock_decks(report, project=None, language="English"):
    """[{number, sc, cards (30), ai, level, unlock, text, name}] of the executable's COM decks."""
    from .music_catalog import dol_of
    cache = getattr(project, "_com_stock_cache", None) if project is not None else None
    if cache is not None and cache[0] == language:
        return copy.deepcopy(cache[1])
    dol = dol_of(report, project)
    address, count = find_table(dol)
    if address is None:
        raise FormatError("This disc's PsoV3.dol has no COM deck table (Episode III only)")
    names = _names(report, project, language)
    out = []
    for n in range(count):
        o = dol.offset(address + n * RECORD)
        r = dol.data[o:o + RECORD]
        ids = struct.unpack_from(">31H", r, 4)
        text = struct.unpack_from(">I", r, 0)[0]
        out.append({"number": n, "sc": ids[0], "cards": list(ids[1:]), "ai": struct.unpack_from(">b", r, 0x68)[0],
                    "level": struct.unpack_from(">H", r, 0x6A)[0], "unlock": struct.unpack_from(">I", r, 0x6C)[0],
                    "text": text, "name": names.get(text) or f"Deck {n}"})
    if project is not None:
        project._com_stock_cache = (language, copy.deepcopy(out))
    return out


# ---- cards, characters and personalities ----

def card_table(report, project=None):
    """{card id: 0x128-byte record} of the current card table, with the project's new cards."""
    from . import new_cards
    from .catalog import resolve
    asset = new_cards.table_asset(report)
    if project is None:
        return new_cards.records_by_id(resolve(report, asset["id"]))
    table = new_cards.stock_table(project)
    out = new_cards.records_by_id(table)
    for card in new_cards.load(project):
        try:
            out[card["id"]] = new_cards.make_record(table, card)
        except FormatError:
            pass
    return out


def card_name(record):
    from . import cards
    return cards.name(record)


def characters(report, project=None, records=None):
    """[(card id, name, side)] of the Story Characters a COM deck may lead: the 24 normal ones, then the project's new
    Story Character cards (they get a folder of their own through caelum_story_chars.txt)."""
    from . import new_cards
    records = records if records is not None else card_table(report, project)
    out = [(sc, card_name(records[sc]), records[sc][0x44]) for sc in NORMAL_SC if sc in records]
    if project is not None:
        for card in new_cards.load(project):
            if new_cards.is_story(card) and card["id"] in records and records[card["id"]][0x44] in (HUNTERS, ARKZ):
                out.append((card["id"], card_name(records[card["id"]]), records[card["id"]][0x44]))
    return out


def personalities():
    """[(index, side, name)] of the AIPrm.dat personalities (opponent_profiles.json)."""
    from . import opponents
    return [(p["index"], p["faction"], p["name"]) for p in opponents.catalog()["personalities"]]


def usable(records, card, sc):
    """PSO3_Card_IsUsableByChar(card, sc) as the deck check asks it (target mode at +0x92, modes 4-9 count as 0)."""
    from .cards import CHARACTER_LISTS
    record, character = records[card], records.get(sc)
    if record[0x44] == ITEM and sc in SPECIAL_SC:
        return False
    mode = struct.unpack_from(">b", record, 0x92)[0]
    if 4 <= mode < 10:
        mode = 0
    if mode < 0 or mode > 0x22:
        return False
    if mode == 0 or 29 <= mode <= 34:
        return True
    if character is None:
        return False
    cls = struct.unpack_from(">h", character, 0x96)[0]
    if mode in (1, 2, 3):
        return cls == mode - 1
    if mode in (10, 27, 28):
        return cls in {10: (0, 1), 27: (0, 2), 28: (1, 2)}[mode]
    return sc in CHARACTER_LISTS.get(mode, ())


def card_problem(records, card, sc):
    """Why `card` cannot be in a deck led by `sc` (PSO3_Deck_Validate's per-card bits), or None."""
    record = records.get(card)
    if record is None:
        return f"Card {card} does not exist"
    label = f"{card} {card_name(record)}"
    kind, side = record[0x44], records[sc][0x44] if sc in records else None
    if kind in (HUNTERS, ARKZ):
        return f"{label}: a deck has only one Story Character"
    if kind > 5:
        return f"{label}: not a deck card"
    if kind == ITEM and side == ARKZ:
        return f"{label}: item cards are for Hunters decks"
    if kind == CREATURE and side == HUNTERS:
        return f"{label}: creature cards are for Arkz decks"
    if struct.unpack_from(">h", record, 0x96)[0] in (0x23, 0x24) and sc not in SPECIAL_SC:
        return f"{label}: only the special Story Characters may use this card"
    if not usable(records, card, sc):
        return f"{label}: {card_name(records[sc]) if sc in records else sc} cannot use this card"
    return None


def deck_check(project):
    """False when the project's game rules turn the deck check off (game_rules.py, Episode III Plus): every deck plays."""
    from . import game_rules
    return game_rules.load(project)["deck_check"] if project is not None else True


def problems(deck, records, allowed_sc=None, check=True):
    """[(fatal, text)] of what is wrong with a deck: fatal problems make the game grey it out (or Caelum skip it).
    check=False (game rules 'deck_check off'): the game accepts any cards and any AI personality, so those are
    warnings."""
    out = []
    sc, cards = deck["sc"], deck["cards"]
    if sc not in records or records[sc][0x44] not in (HUNTERS, ARKZ):
        return [(True, f"{sc} is not a Story Character card")]
    if allowed_sc is not None and sc not in allowed_sc:
        out.append((True, "Only the 24 Story Characters and this project's new Story Characters have a COM folder"))
    if len(cards) != 30:
        out.append((True, f"A deck has 30 cards besides its Story Character ({len(cards)} now)"))
    side = records[sc][0x44]
    for card in sorted(set(cards)):
        problem = card_problem(records, card, sc)
        if problem:
            out.append((check, problem))
        elif records[card][0x93] in (0x0C, 0x0D):
            out.append((False, f"{card} {card_name(records[card])}: a banned card (the deck still works; rule sets may remove it)"))
    for card, n in Counter(cards).items():
        if n > 3:
            name = card_name(records[card]) if card in records else "?"
            out.append((check, f"{card} {name}: {n} copies (at most 3)"))
    sides = {i: s for i, s, _ in personalities()}
    if deck["ai"] not in sides or sides[deck["ai"]] != side:
        out.append((check, f"AI personality {deck['ai']} is not one of the {'Hunters' if side == HUNTERS else 'Arkz'}' personalities"))
    return out


def check_name(name):
    name = (name or "").strip()
    if not name:
        raise FormatError("Give the deck a name")
    if any(ord(c) < 32 or ord(c) == 127 for c in name) or "=" in name[:1]:
        raise FormatError("A deck name is one line of text")
    for encoding in ("latin-1", "shift_jis"):
        try:
            if len(name.encode(encoding)) > NAME_BYTES:
                raise FormatError(f"A deck name has at most {NAME_BYTES} bytes ({NAME_BYTES} Latin letters, 12 Japanese)")
            return name
        except UnicodeEncodeError:
            pass
    raise FormatError("The game's font shows Latin letters (with accents) or Japanese; this name has other characters")


def check_unlock(value):
    if value == "always":
        return value
    if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value < FLAGS:
        raise FormatError(f"Unlock is 'always' or a stock unlock flag 0..{FLAGS - 1}")
    return value


# ---- the file ----

def empty():
    return {"decks": {}, "hidden": set()}


def parse(text, stock_count=180):
    """The runtime's reading of caelum_com_decks.txt, strictly: a line the runtime would skip is an error here."""
    out = empty()
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        try:
            key, rest = (line.split(None, 1) + [""])[:2]
            if key == "hide":
                n = int(rest)
                if not 0 <= n < stock_count or n in out["hidden"]:
                    raise FormatError
                out["hidden"].add(n)
                continue
            if key != "deck":
                raise FormatError
            number, rest = rest.split(None, 1)
            n = int(number)
            name = None
            if " name=" in " " + rest:
                head, name = (" " + rest).split(" name=", 1)
                rest, name = head.strip(), check_name(name)
            fields = dict(part.split("=", 1) for part in rest.split())
            if set(fields) != {"sc", "ai", "unlock", "cards"} or not 0 <= n < MAX_DECKS or n in out["decks"]:
                raise FormatError
            if n >= stock_count and name is None:
                raise FormatError
            cards = [int(c) for c in fields["cards"].split(",")]
            if len(cards) != 30 or not all(0 < c < 0x10000 for c in cards):
                raise FormatError
            unlock = fields["unlock"]
            out["decks"][n] = {"sc": int(fields["sc"]), "ai": int(fields["ai"]), "cards": cards, "name": name,
                               "unlock": "always" if unlock == "always" else check_unlock(int(unlock))}
        except (FormatError, ValueError):
            raise FormatError(f"{SPEC}: bad line {line!r}") from None
    return out


def serialize(model):
    lines = [HEADER]
    for n, d in sorted(model["decks"].items()):
        line = (f"deck {n} sc={d['sc']} ai={d['ai']} unlock={d['unlock']} cards={','.join(str(c) for c in d['cards'])}")
        if d.get("name"):
            line += f" name={d['name']}"
        lines.append(line + "\n")
    lines += [f"hide {n}\n" for n in sorted(model["hidden"])]
    return "".join(lines).encode("utf-8")


def is_empty(model):
    return not model["decks"] and not model["hidden"]


def spec_asset(project):
    return next((a for a in project.report["assets"][project.disc_count:] if a["name"] == SPEC), None)


def load(project):
    """The project's COM deck list at this point of the history (empty() without one)."""
    if project is None:
        return empty()
    asset = spec_asset(project)
    if asset is None or not project.new_file_present(asset["id"]):
        return empty()
    digest = project.edits[str(asset["id"])]
    cache = getattr(project, "_com_decks_cache", None)
    if cache is None or cache[0] != digest:
        count = len(stock_decks(project.report, project))
        cache = project._com_decks_cache = (digest, parse(project.object(digest).decode("utf-8"), count))
    return copy.deepcopy(cache[1])


def decks(report, project=None, model=None, language="English"):
    """Every COM deck as the game will have it with this project: [{number, sc, cards, ai, unlock, name, stock (the
    stock record or None), edited, hidden, new}] in number order."""
    stock = stock_decks(report, project, language)
    model = model if model is not None else load(project)
    out = []
    for s in stock:
        row = dict(s, stock=s, edited=False, new=False, hidden=s["number"] in model["hidden"])
        over = model["decks"].get(s["number"])
        if over is not None:
            row.update(sc=over["sc"], ai=over["ai"], cards=list(over["cards"]), unlock=over["unlock"], edited=True)
            if over.get("name"):
                row["name"] = over["name"]
            row["own_name"] = over.get("name")
        out.append(row)
    for n, over in sorted(model["decks"].items()):
        if n >= len(stock):
            out.append({"number": n, "sc": over["sc"], "cards": list(over["cards"]), "ai": over["ai"], "level": 1,
                        "unlock": over["unlock"], "text": None, "name": over["name"], "own_name": over["name"],
                        "stock": None, "edited": True, "new": True, "hidden": False})
    return out


def folders(rows):
    """{Story Character card: [rows]} of the listed (not hidden) decks, in number order."""
    out = {}
    for row in rows:
        if not row["hidden"]:
            out.setdefault(row["sc"], []).append(row)
    return out


def validate_model(report, project, model, records=None):
    """Raise FormatError for anything the runtime would skip or the game would refuse."""
    records = records if records is not None else card_table(report, project)
    allowed = {sc for sc, _, _ in characters(report, project, records)}
    rows = decks(report, project, model)
    stock_count = sum(1 for r in rows if not r["new"])
    numbers = sorted(n for n in model["decks"] if n >= stock_count)
    check = deck_check(project)
    if numbers and numbers[-1] >= MAX_DECKS:
        raise FormatError(f"Deck numbers run up to {MAX_DECKS - 1}")
    for row in rows:
        if row["number"] in model["decks"]:
            fatal = [t for f, t in problems(row, records, allowed, check) if f]
            if fatal:
                raise FormatError(f"Deck {row['number']} ({row['name']}):\n{fatal[0]}")   # two lines: translated one by one
    for sc, listed in folders(rows).items():
        if len(listed) > FOLDER_CAP:
            raise FormatError(f"{card_name(records[sc]) if sc in records else sc} has {len(listed)} COM decks; a folder holds "
                              f"{FOLDER_CAP}")


def save(project, model, note="COM decks"):
    """Store the COM deck list as one Undo step (no file when nothing differs from the game)."""
    validate_model(project.report, project, model)
    spec = spec_asset(project)
    present = spec is not None and project.new_file_present(spec["id"])
    if is_empty(model):
        if present:
            changes = dict(project.edits)
            changes.pop(str(spec["id"]), None)
            project.change(changes, removing={str(spec["id"])})
        return
    data = serialize(model)
    if not present:
        project.add_files([(SPEC, KIND, data)], note=note)
        return
    changes = dict(project.edits)
    changes[str(spec["id"])] = project.store(data)
    project.change(changes)


def _deck_fields(deck):
    return {"sc": int(deck["sc"]), "ai": int(deck["ai"]), "cards": [int(c) for c in deck["cards"]],
            "unlock": check_unlock(deck["unlock"]), "name": check_name(deck["name"]) if deck.get("name") else None}


def set_deck(project, number, deck):
    """Replace stock deck `number` or new deck `number` with `deck` ({sc, ai, cards, unlock, name}), one Undo step.
    A stock deck set back to its stock values drops its line."""
    model = load(project)
    stock = stock_decks(project.report, project)
    fields = _deck_fields(deck)
    if number < len(stock):
        s = stock[number]
        if fields["name"] == s["name"]:
            fields["name"] = None
        if (fields["sc"], fields["ai"], fields["cards"], fields["unlock"], fields["name"]) == (s["sc"], s["ai"], s["cards"], s["unlock"], None):
            model["decks"].pop(number, None)
        else:
            model["decks"][number] = fields
    elif number in model["decks"]:
        if not fields["name"]:
            raise FormatError("A new deck needs a name")
        model["decks"][number] = fields
    else:
        raise FormatError(f"There is no deck {number}")
    save(project, model, note=f"COM deck {number} edited")


def add_deck(project, deck):
    """Add a new deck after the stock ones; returns its number."""
    model = load(project)
    count = len(stock_decks(project.report, project))
    number = next((n for n in range(count, MAX_DECKS) if n not in model["decks"]), None)
    if number is None:
        raise FormatError(f"This project already has every COM deck number up to {MAX_DECKS - 1}")
    fields = _deck_fields(deck)
    if not fields["name"]:
        raise FormatError("A new deck needs a name")
    model["decks"][number] = fields
    save(project, model, note=f"New COM deck {number}: {fields['name']}")
    return number


def remove_deck(project, number):
    """Remove a new deck (stock decks are hidden instead)."""
    model = load(project)
    if number < len(stock_decks(project.report, project)) or number not in model["decks"]:
        raise FormatError("Only decks this project adds can be removed; hide a stock deck instead")
    del model["decks"][number]
    save(project, model, note=f"COM deck {number} removed")


def set_hidden(project, number, hidden):
    model = load(project)
    if not 0 <= number < len(stock_decks(project.report, project)):
        raise FormatError("Only stock decks can be hidden; remove a new deck instead")
    (model["hidden"].add if hidden else model["hidden"].discard)(number)
    save(project, model, note=f"COM deck {number} {'hidden' if hidden else 'shown'}")


def restore(project, number):
    """A stock deck as the game has it again (its line and its hide line dropped)."""
    model = load(project)
    model["decks"].pop(number, None)
    model["hidden"].discard(number)
    save(project, model, note=f"COM deck {number} restored")


def check(project):
    """Build check: every deck line still fits the project's cards and Story Characters."""
    model = load(project)
    if not is_empty(model):
        try:
            validate_model(project.report, project, model)
        except FormatError as error:
            raise FormatError(f"{SPEC}: fix it in Battles → Edit COM Decks… or Undo.\n\n{error}") from None
