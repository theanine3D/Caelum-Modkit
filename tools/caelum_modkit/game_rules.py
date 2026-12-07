"""Game rules (caelum_game_rules.txt): card pack sizes, the new-save card collection, the deck and collection checks, the
deck editor's card order and extra lobby sound-chat sounds. File > Convert Plus Mod… writes it (plus_mod.py); Caelum's
readable ports read it (runtime game_rules_ext.h, pso_ep3_plus.md).

How the game does these (PAL):
- Cards per pack: PSO3_TCCGetCardCtrl_State0_RollRewards 802C2B3C rolls four packs; after a win each pack gets the u32 of
  the table 0x804216A8 at the battle's rank tier (PSO3_Rank_ComputeTierFromValue, 0..9: 9 8 8 7 7 6 6 5 5 5), after a
  loss (+0x170 == 0) the number 2 written in the code.
- New-save collection: PSO3_CardCount_AddAndDateTime 802C5BBC adds one copy of each positive s16 of the 128-entry list
  0x80425260 (65 cards on the PAL disc).
- Deck check: PSO3_Deck_Validate 8030B420 returns an error mask (rank, copies, illegal cards, character not owned); 0 =
  the deck may be used. Collection check: PSO3_CardCollection_Validate 802A182C removes cards the game counts as not
  obtainable from a loaded collection.
- Card order: the deck editor lists the s32 card ids of 0x8042A228 (count r2-0x3260, 508) in order (port.h
  card_catalog_ids, which also appends cards the list lacks), and PSO3_CardList_BuildSortKeys 80280E10 sorts by that
  position.
- Sound chat: the lobby chat's sound menu (PSO3_TWindow_BuildScrollMenuWithScrollBottom 8030C36C) lists 39 sounds
  labelled text group 2 0x1AE + i; a pick sends its index in subcommand 6xBE and every client plays the u32 sound id
  0x8042D1A8[i] (PSO3_SE_Play_Thunk8 8030C1E8). A client without the pack ignores an index past 38.

caelum_game_rules.txt, one setting per line ('#' comments, UTF-8):
    pack_cards <10 numbers 1-10, comma-separated>   cards per pack after a win, by rank tier
    pack_cards_loss <1-10>                           cards per pack after a loss
    starter_cards <card numbers, comma-separated>    the new-save collection (1-128 entries; a number twice = 2 copies)
    deck_check off                                   every deck may be used
    collection_check off                             cards the game counts as not obtainable stay in the collection
    catalog <card numbers, comma-separated>          the deck editor's card order (cards it lacks follow, ascending)
    chat_sound <sound id> <label>                    a sound-chat sound after the game's 39 (up to 16)
Gameplay data: online, Caelum reads it only from a pack the server provides for the session.
"""
import copy
import re

from .formats import FormatError

SPEC = "caelum_game_rules.txt"
KIND = "Game rules"
TIERS = 10
STOCK_PACK = (9, 8, 8, 7, 7, 6, 6, 5, 5, 5)
STOCK_LOSS = 2
PACK_MAX = 10                    # the most cards a pack holds in Plus (proven by Episode III Plus)
STARTER_MAX = 128                # the list's length
CARD_MAX = 0x2EF                 # card numbers of the save's collection
CATALOG_MAX = 0x2F0
STOCK_SOUNDS = 39
SOUNDS_MAX = 16                  # runtime GAME_RULES_MAX_SOUNDS
SOUND_LABEL_MAX = 24             # encoded bytes the runtime keeps
HEADER = ("# Caelum game rules (Caelum Modkit)\n"
          "# pack_cards <10 numbers> | pack_cards_loss <n> | starter_cards <ids> | deck_check off | collection_check off | "
          "catalog <ids> | chat_sound <sound id> <label>\n")


def empty():
    return {"pack_cards": None, "pack_cards_loss": None, "starter_cards": None, "deck_check": True,
            "collection_check": True, "catalog": None, "chat_sounds": []}


def is_empty(model):
    return model == empty()


def _ids(text, low, high, limit):
    values = [int(v) for v in text.split(",")]
    if not 1 <= len(values) <= limit or not all(low <= v <= high for v in values):
        raise ValueError
    return values


def check_label(label):
    label = (label or "").strip()
    if not label:
        raise FormatError("Give the sound a name for the sound chat menu")
    try:
        encoded = label.encode("latin-1")
    except UnicodeEncodeError:
        raise FormatError("A sound name can only use Western European letters") from None
    if len(encoded) > SOUND_LABEL_MAX or any(c < 32 for c in encoded):
        raise FormatError(f"A sound name can be at most {SOUND_LABEL_MAX} letters long")
    return label


def parse(text):
    """The runtime's reading of caelum_game_rules.txt, strictly: a line the runtime would skip is an error here."""
    out = empty()
    seen = set()
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        try:
            key, rest = (line.split(None, 1) + [""])[:2]
            rest = rest.strip()
            if key in seen and key != "chat_sound":
                raise ValueError
            seen.add(key)
            if key == "pack_cards":
                values = _ids(rest, 1, PACK_MAX, TIERS)
                if len(values) != TIERS:
                    raise ValueError
                out["pack_cards"] = values
            elif key == "pack_cards_loss":
                value = int(rest)
                if not 1 <= value <= PACK_MAX:
                    raise ValueError
                out["pack_cards_loss"] = value
            elif key == "starter_cards":
                out["starter_cards"] = _ids(rest, 1, CARD_MAX, STARTER_MAX)
            elif key in ("deck_check", "collection_check"):
                if rest != "off":
                    raise ValueError
                out[key] = False
            elif key == "catalog":
                values = _ids(rest, 1, CARD_MAX, CATALOG_MAX)
                if len(set(values)) != len(values):
                    raise ValueError
                out["catalog"] = values
            elif key == "chat_sound":
                sound, label = (rest.split(None, 1) + [""])[:2]
                value = int(sound, 0)
                if not 0 <= value <= 0xFFFF or len(out["chat_sounds"]) >= SOUNDS_MAX:
                    raise ValueError
                out["chat_sounds"].append((value, check_label(label)))
            else:
                raise ValueError
        except (ValueError, FormatError):
            raise FormatError(f"{SPEC}: bad line {line!r}") from None
    return out


def serialize(model):
    lines = [HEADER]
    if model["pack_cards"] is not None:
        lines.append("pack_cards " + ",".join(str(v) for v in model["pack_cards"]) + "\n")
    if model["pack_cards_loss"] is not None:
        lines.append(f"pack_cards_loss {model['pack_cards_loss']}\n")
    if model["starter_cards"] is not None:
        lines.append("starter_cards " + ",".join(str(v) for v in model["starter_cards"]) + "\n")
    if not model["deck_check"]:
        lines.append("deck_check off\n")
    if not model["collection_check"]:
        lines.append("collection_check off\n")
    if model["catalog"] is not None:
        lines.append("catalog " + ",".join(str(v) for v in model["catalog"]) + "\n")
    lines += [f"chat_sound 0x{sound:04X} {label}\n" for sound, label in model["chat_sounds"]]
    data = "".join(lines).encode("utf-8")
    parse(data.decode("utf-8"))   # never write a line the runtime would skip
    return data


def spec_asset(project):
    return next((a for a in project.report["assets"][project.disc_count:] if a["name"] == SPEC), None)


def load(project):
    """The project's game rules at this point of the history (empty() without the file)."""
    if project is None:
        return empty()
    asset = spec_asset(project)
    if asset is None or not project.new_file_present(asset["id"]):
        return empty()
    return copy.deepcopy(parse(project.object(project.edits[str(asset["id"])]).decode("utf-8")))


def validate_model(project, model):
    """Card numbers the project's card table does not have are refused (the runtime would show empty slots)."""
    from . import new_cards
    known = set(new_cards.records_by_id(new_cards.stock_table(project)))
    known |= {c["id"] for c in new_cards.load(project)}
    for field, label in (("starter_cards", "new-save collection"), ("catalog", "card order")):
        missing = sorted(set(model[field] or ()) - known)
        if missing:
            raise FormatError(f"The {label} names card {missing[0]}, which this project does not have")


def save(project, model, note="Game rules"):
    """Store the rules as one Undo step (no file when nothing differs from the game)."""
    validate_model(project, model)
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


def summary(model):
    """Plain-language lines describing the rules (the converter's report)."""
    out = []
    if model["pack_cards"] is not None:
        same = len(set(model["pack_cards"])) == 1
        out.append(f"Each card pack gives {model['pack_cards'][0]} cards after a win." if same else
                   "Cards per pack after a win: " + ", ".join(str(v) for v in model["pack_cards"]) + ".")
    if model["pack_cards_loss"] is not None:
        out.append(f"Each card pack gives {model['pack_cards_loss']} cards after a loss.")
    if model["starter_cards"] is not None:
        out.append(f"A new save starts with {len(model['starter_cards'])} cards.")
    if not model["deck_check"]:
        out.append("Every deck can be used (the deck rules check is off).")
    if not model["collection_check"]:
        out.append("Cards the game normally removes from a collection are kept.")
    if model["catalog"] is not None:
        out.append(f"The deck editor lists {len(model['catalog'])} cards in the mod's order.")
    if model["chat_sounds"]:
        out.append(f"{len(model['chat_sounds'])} extra sound chat sounds: " + ", ".join(l for _, l in model["chat_sounds"]) + ".")
    return out
