"""Story Character weapons (Cards tab, Story Character Weapons…): the weapon a Story Character holds from the start
of a battle, changed per character through the packed list caelum_sc_weapons.txt.

How the game picks it (PAL code, which Caelum runs for every region; pso_ep3_caelum_sc_weapons.md, traced 2026-11-21):
- PSO3_TCFigureHumor_SetEquipVisualForCard 801FFD2C looks the card up (after PSO3_TableC34_LookupPair 801E9A58, which
  also applies caelum_card_alias.txt) in the executable's equip table of {card, item code} pairs, the same table item
  cards use: weapons 0x8041688C (PAL; 217 pairs, found here by its contents: USA 0x80414D9C, Japan 0x80413C2C, the
  same pairs). A Hunters Story Character (card type 0) gets no weapon; the 12 Arkz Story Characters with a pair share
  the code with one item card each (Endu 278 and Flowen's Sword 356: 0x8F). The code is (variant << 16) | weapon
  class and also picks the figure's pose and attack set (TCFigureHumor_SetWeaponAndPose 801FFF10).
- Caelum (runtime sc_weapons.h, 2026-11-21) reads caelum_sc_weapons.txt from the active modpacks and answers
  SetEquipVisualForCard / GetEquipVisualForCard 80200478 for a listed card. Older Caelum builds ignore the file. Only
  the look changes (no battle rule), but like the other Caelum data files it is read only from the active packs (online:
  the packs of the session).

caelum_sc_weapons.txt, one line per Story Character ('#' comments):
    <Story Character card> <weapon item card>   the weapon of that item card (a new item card of the project uses the
                                                weapon of the card it was made from)
    <Story Character card> none                 no weapon
    <Story Character card> code=<hex>           a raw item code (MCP / hand-written files)
    <Story Character card> default              the game's own weapon (a line that only sets "solid")
  each optionally followed by "solid": the character's items are drawn with their own materials, without the
  hologram look Arkz Story Characters' items get in battle (Caelum: CardFigure_BeginOverlayDraw 80211570 projects
  the "fujiyaji" texture onto items of a battle slot of kind 1; pso_ep3_caelum_sc_weapons.md, 2026-11-23). Hunters
  Story Characters never get the hologram, so only Arkz ones take "solid".
A new Story Character made from a stock one holds that one's weapon (and follows its line) unless it has its own line.

Model: {card: value}; value ('item', id) | ('none',) | ('code', n) | ('default',), with "solid" as an extra last
element (('item', 356, 'solid')).
"""
import copy
import re
import struct

from .formats import FormatError

SPEC = "caelum_sc_weapons.txt"
KIND = "Story Character weapons"
HUNTERS, ARKZ, ITEM = 0, 1, 2
MAX_CARD = 999
# The table's first three pairs (cards 9, 44, 41 with weapons 1, 3, 4): the same bytes on all three discs.
ANCHOR = struct.pack(">6I", 9, 1, 44, 3, 41, 4)
HEADER = ("# Caelum Story Character weapons (Caelum Modkit: Cards tab, Story Character Weapons…)\n"
          "# <Story Character card> <weapon item card> | <card> none | <card> code=<hex> | <card> default, then optional 'solid'\n")
SOLID = "solid"


def is_solid(value):
    """Whether a line marks its character's items as drawn with their own materials (no hologram)."""
    return bool(value) and value[-1] == SOLID


def weapon_part(value):
    """The line's weapon without "solid" (None for no line)."""
    if value is None:
        return None
    return tuple(value[:-1]) if is_solid(value) else tuple(value)


def with_solid(weapon, solid):
    """A line from a weapon part and the solid flag; None when it says nothing (the game's weapon, no flag)."""
    weapon = weapon or ("default",)
    if weapon == ("default",) and not solid:
        return None
    return tuple(weapon) + ((SOLID,) if solid else ())


# ---- the executable's weapon table ----
def find_table(dol):
    """(address, [(card, code)]) of the weapon table in a PsoV3.dol (music_catalog.Dol); (None, []) when missing.
    The pairs run until a card outside 1..999 or a zero code (the PAL table is followed by {419, 0})."""
    d = dol.data
    for o, a, s in dol.sections:
        at = d.find(ANCHOR, o, o + s)
        if at >= 0 and at % 4 == 0:
            rows = []
            while at + 8 * (len(rows) + 1) <= o + s:
                card, code = struct.unpack_from(">II", d, at + 8 * len(rows))
                if not 0 < card <= MAX_CARD or not code:
                    break
                rows.append((card, code))
            return a + at - o, rows
    return None, []


def stock_table(report, project=None):
    """[(card, code)] of the weapon table, in the game's search order."""
    from .music_catalog import dol_of
    cache = getattr(project, "_sc_weapon_table", None) if project is not None else None
    if cache is not None:
        return list(cache)
    address, rows = find_table(dol_of(report, project))
    if address is None:
        raise FormatError("This disc's PsoV3.dol has no weapon table (Episode III only)")
    if project is not None:
        project._sc_weapon_table = list(rows)
    return rows


def code_of(table, card):
    """The first pair's code for this card (the game's search), or None."""
    return next((code for c, code in table if c == card), None)


def describe_code(code):
    """'0x8F' or '0x9 variant 6' for a weapon code."""
    return f"0x{code & 0xFFFF:X}" + (f" variant {code >> 16}" if code >> 16 else "")


def _bases(project):
    """{new card id: stock card it was made from} of the project's new cards (the runtime alias)."""
    from . import new_cards
    if project is None:
        return {}
    return {c["id"]: c["base"] for c in new_cards.load(project) if c.get("base")}


def weapons(report, project=None, records=None):
    """[(item card, name, code)] of the item cards that have a weapon (stock ones from the table, the project's new
    item cards through the card they were made from), by card number."""
    from . import com_decks as cd
    records = records if records is not None else cd.card_table(report, project)
    table = stock_table(report, project)
    bases = _bases(project)
    out = []
    for card in sorted(records):
        if records[card][0x44] != ITEM:
            continue
        code = code_of(table, card)
        if code is None and card in bases:
            code = code_of(table, bases[card])
        if code is not None:
            out.append((card, cd.card_name(records[card]), code))
    return out


def stock_weapon(table, records, bases, sc):
    """The code the game gives this Story Character (0 = none): Hunters none, others by the table (a new card by the
    card it was made from)."""
    if sc in records and records[sc][0x44] == HUNTERS:
        return 0
    code = code_of(table, sc)
    if code is None and sc in bases:
        base = bases[sc]
        if base in records and records[base][0x44] == HUNTERS:
            return 0
        code = code_of(table, base)
    return code or 0


# ---- the file ----
def empty():
    return {}


def parse(text):
    """{card: ('item', id) | ('none',) | ('code', n)}; FormatError for a line Caelum would skip."""
    out = {}
    for n, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        m = re.fullmatch(r"(\d+)[ \t]+(none|default|code=([0-9A-Fa-f]{1,6})|(\d+))(?:[ \t]+(solid))?", line)
        if not m or not 0 < int(m.group(1)) <= MAX_CARD:
            raise FormatError(f"{SPEC} line {n}: not \"<card> <item card>\", \"<card> none\", \"<card> code=<hex>\" or "
                              "\"<card> default\" (each optionally followed by \"solid\")")
        card = int(m.group(1))
        if card in out:
            raise FormatError(f"{SPEC} line {n}: card {card} is listed twice")
        if m.group(2) in ("none", "default"):
            out[card] = (m.group(2),)
        elif m.group(3) is not None:
            code = int(m.group(3), 16)
            if not code:
                raise FormatError(f"{SPEC} line {n}: code=0 is written \"none\"")
            out[card] = ("code", code)
        else:
            item = int(m.group(4))
            if not 0 < item <= MAX_CARD:
                raise FormatError(f"{SPEC} line {n}: card {item} is out of range")
            out[card] = ("item", item)
        if m.group(5):
            out[card] += (SOLID,)
    return out


def serialize(model):
    lines = [HEADER]
    for card, value in sorted(model.items()):
        lines.append(f"{card} {line_text(value)}\n")
    return "".join(lines).encode("utf-8")


def line_text(value):
    """What follows the card number on a line: "356", "none", "default", "code=8F", plus " solid"."""
    weapon = weapon_part(value)
    text = weapon[0] if weapon[0] in ("none", "default") else f"code={weapon[1]:X}" if weapon[0] == "code" else str(weapon[1])
    return text + (" solid" if is_solid(value) else "")


def spec_asset(project):
    return next((a for a in project.report["assets"][project.disc_count:] if a["name"] == SPEC), None)


def load(project):
    """The project's list at this point of the history ({} without one)."""
    if project is None:
        return empty()
    asset = spec_asset(project)
    if asset is None or not project.new_file_present(asset["id"]):
        return empty()
    digest = project.edits[str(asset["id"])]
    cache = getattr(project, "_sc_weapons_cache", None)
    if cache is None or cache[0] != digest:
        cache = project._sc_weapons_cache = (digest, parse(project.object(digest).decode("utf-8")))
    return copy.deepcopy(cache[1])


# ---- rows for the window / MCP ----
def characters(report, project=None, records=None, model=None):
    """[{card, name, side, stock (code, 0 none), stock_name, value (None = the game's), code (as the game will have
    it), weapon_name, new}] for every Story Character a battle can show: the 24 normal ones, then the project's new
    Story Characters."""
    from . import com_decks as cd
    records = records if records is not None else cd.card_table(report, project)
    model = model if model is not None else load(project)
    table = stock_table(report, project)
    bases = _bases(project)
    named = {}
    for card, name, code in weapons(report, project, records):
        named.setdefault(code, name)
    out = []
    for sc, name, side in cd.characters(report, project, records):
        stock = stock_weapon(table, records, bases, sc)
        value = model.get(sc)
        if value is None and sc in bases and bases[sc] in model:
            inherited = model[bases[sc]]
        else:
            inherited = None
        weapon = weapon_part(value) if value is not None else weapon_part(inherited)
        code = resolve_value(report, project, weapon, records, table, bases)
        if code is None:
            code = stock
        solid = is_solid(value) if value is not None else is_solid(inherited)
        out.append({"card": sc, "name": name, "side": "Hunters" if side == HUNTERS else "Arkz", "stock": stock,
                    "stock_name": named.get(stock, "") if stock else "", "value": value, "inherited": inherited,
                    "code": code, "weapon_name": named.get(code, "") if code else "", "new": sc in bases,
                    "weapon_changed": value is not None and weapon_part(value) != ("default",), "solid": solid})
    return out


def resolve_value(report, project, value, records=None, table=None, bases=None):
    """The code a line gives (0 for none), None for no line, "default" or an item card without a weapon."""
    value = weapon_part(value)
    if value is None or value[0] == "default":
        return None
    if value[0] == "none":
        return 0
    if value[0] == "code":
        return value[1]
    table = table if table is not None else stock_table(report, project)
    bases = bases if bases is not None else _bases(project)
    code = code_of(table, value[1])
    if code is None and value[1] in bases:
        code = code_of(table, bases[value[1]])
    return code


def validate_model(report, project, model, records=None):
    """Raise FormatError for a line the runtime would skip or that names something this project does not have."""
    from . import com_decks as cd
    records = records if records is not None else cd.card_table(report, project)
    sides = {sc: side for sc, _, side in cd.characters(report, project, records)}
    weapon_cards = {card for card, _, _ in weapons(report, project, records)}
    for sc, value in sorted(model.items()):
        if sc not in sides:
            raise FormatError(f"Card {sc} is not a Story Character a battle can show")
        if is_solid(value) and sides[sc] == HUNTERS:
            raise FormatError(f"Card {sc} is a Hunters Story Character: its items never get the hologram look")
        value = weapon_part(value)
        if value[0] == "item" and value[1] not in weapon_cards:
            raise FormatError(f"Card {value[1]} is not an item card with a weapon")
        if value[0] == "code" and not 0 < value[1] <= 0xFFFFFF:
            raise FormatError(f"Weapon code {value[1]:X} is out of range")


def save(project, model, note="Story Character weapons"):
    """Store the list as one Undo step (no file when every Story Character keeps the game's weapon)."""
    validate_model(project.report, project, model)
    spec = spec_asset(project)
    present = spec is not None and project.new_file_present(spec["id"])
    if not model:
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


def check_value(value):
    """('item', id) / ('none',) / ('code', n) from what a caller passes: an item card number, 'none', 0 or
    'code=<hex>'."""
    if isinstance(value, (list, tuple)):
        value = value[0] if value and value[0] == "none" else f"code={value[1]:X}" if value[0] == "code" else value[1]
    if value is None or value == 0 or str(value).strip().lower() == "none":
        return ("none",)
    text = str(value).strip()
    if text.lower().startswith("code="):
        try:
            code = int(text[5:], 16)
        except ValueError:
            raise FormatError(f"\"{text}\" is not a weapon code (code=<hex>)") from None
        if not 0 < code <= 0xFFFFFF:
            raise FormatError(f"Weapon code {text[5:]} is out of range")
        return ("code", code)
    try:
        item = int(text)
    except ValueError:
        raise FormatError(f"\"{text}\" is not an item card number, none or code=<hex>") from None
    return ("item", item)


def set_weapon(project, sc, value):
    """Give a Story Character another weapon (one Undo step). A value that gives the game's own weapon drops the line."""
    from . import com_decks as cd
    records = cd.card_table(project.report, project)
    model = load(project)
    value = check_value(value)
    table = stock_table(project.report, project)
    bases = _bases(project)
    code = resolve_value(project.report, project, value, records, table, bases)
    inherited = model.get(bases[sc]) if sc in bases and bases[sc] in model else None
    same_as_game = code is not None and code == stock_weapon(table, records, bases, sc) and inherited is None
    solid = is_solid(model.get(sc))   # the look setting stays as it is
    line = with_solid(("default",) if same_as_game else value, solid)
    if line is None:
        model.pop(sc, None)
    else:
        model[sc] = line
    save(project, model, note=f"Story Character {sc} weapon")
    return not same_as_game


def set_solid(project, sc, solid):
    """Draw an Arkz Story Character's items with their own materials (solid=True, no hologram) or with the game's
    hologram look again (one Undo step). Its weapon stays as it is."""
    model = load(project)
    line = with_solid(weapon_part(model.get(sc)), bool(solid))
    if line == model.get(sc):
        return False
    if line is None:
        model.pop(sc, None)
    else:
        model[sc] = line
    save(project, model, note=f"Story Character {sc} item look")
    return True


def restore(project, sc):
    """The game's own weapon again (the line dropped; a "solid" setting stays)."""
    model = load(project)
    line = with_solid(None, is_solid(model.get(sc)))
    if line is None:
        model.pop(sc, None)
    else:
        model[sc] = line
    save(project, model, note=f"Story Character {sc} weapon restored")


def check(project):
    """Build check: every line still names a Story Character and a weapon item card of the project."""
    model = load(project)
    if model:
        try:
            validate_model(project.report, project, model)
        except FormatError as error:
            raise FormatError(f"{SPEC}: fix it in Cards → Story Character Weapons… or Undo.\n\n{error}") from None
