"""Reward cards and unavailable Story Characters of a battle map (download quests: the Rewards and Characters…
window, Project.edit_map_rewards).

* Unavailable Story Characters, map +0x59E0: 24 s16 entries, FFFF unused. PSO3_Deck_ValidateCharacter 0x8030B248
  (port_bat2h_8030B248, caelum/port/battle/battle2h.c) maps each entry through PSO3_Table42_GetShort 0x802D3988
  (the 42-entry index -> card id table at 0x80422788; -1 outside 0-41) and refuses a deck whose leader is that card
  (flag 0x4000). The index space is chapter_descriptor.CHARACTERS (0-23 the playable Story Characters, then HERO /
  DARK / boss / USR entries).
* Reward cards, map +0x59B0: 16 u16 card ids, FFFF unused, given when the player wins on the map; win / loss level
  overrides +0x59D0 / +0x59D4 (s32; negative = the player's CLv) set the level the post-battle drops use. Layout and
  rules from newserv's MapDefinition (src/Episode3/DataIndexes.hh reward_card_ids): the game ignores SC cards, boss
  attack / tech cards, rank D1-D3 cards and cards marked cannot-drop. (The game's own reader of these fields is not
  located in the port yet.)
Gameplay data: a download quest's other language files follow (download_quests.sync).
"""
from . import chapter_descriptor as cd
from .formats import FormatError

REWARDS, REWARD_COUNT = 0x59B0, 16
WIN_LEVEL, LOSS_LEVEL = 0x59D0, 0x59D4
UNAVAILABLE, UNAVAILABLE_COUNT = 0x59E0, 24
UNUSED = 0xFFFF


def _u16(data, at):
    return int.from_bytes(data[at:at + 2], 'big')


def _s32(data, at):
    return int.from_bytes(data[at:at + 4], 'big', signed=True)


def known_cards():
    """{card id: name} of the game's cards (opponent_profiles.json)."""
    from . import opponents
    return {int(k): row.get('name', '') for k, row in opponents.catalog()['cards'].items()}


def parse(data):
    """{'rewards': [card ids], 'win_level', 'loss_level', 'unavailable': [character indices]} (unused entries left out)."""
    return {'rewards': [c for c in (_u16(data, REWARDS + 2 * i) for i in range(REWARD_COUNT)) if c != UNUSED],
            'win_level': _s32(data, WIN_LEVEL), 'loss_level': _s32(data, LOSS_LEVEL),
            'unavailable': [c for c in (_u16(data, UNAVAILABLE + 2 * i) for i in range(UNAVAILABLE_COUNT)) if c != UNUSED]}


def update(data, rewards=None, unavailable=None, win_level=None, loss_level=None):
    """data with new reward cards (<= 16 known card ids), unavailable characters (<= 24 indices 0-41, no repeats) and
    level overrides (-1 = the player's CLv, else 0-99). None keeps a field."""
    out = bytearray(data)
    if rewards is not None:
        if not isinstance(rewards, list) or len(rewards) > REWARD_COUNT:raise FormatError(f'At most {REWARD_COUNT} reward cards')
        cards = known_cards()
        for card in rewards:
            if type(card) is not int or card not in cards:raise FormatError(f'Card {card!r} is not one of the game\'s cards')
        for i in range(REWARD_COUNT):
            out[REWARDS + 2 * i:REWARDS + 2 * i + 2] = (rewards[i] if i < len(rewards) else UNUSED).to_bytes(2, 'big')
    if unavailable is not None:
        if not isinstance(unavailable, list) or len(unavailable) > UNAVAILABLE_COUNT:
            raise FormatError(f'At most {UNAVAILABLE_COUNT} unavailable characters')
        if any(type(c) is not int or not 0 <= c < cd.ALL for c in unavailable) or len(set(unavailable)) != len(unavailable):
            raise FormatError(f'Unavailable characters are distinct indices 0-{cd.ALL - 1}')
        for i in range(UNAVAILABLE_COUNT):
            out[UNAVAILABLE + 2 * i:UNAVAILABLE + 2 * i + 2] = (unavailable[i] if i < len(unavailable) else UNUSED).to_bytes(2, 'big')
    for at, value, label in ((WIN_LEVEL, win_level, 'Win level'), (LOSS_LEVEL, loss_level, 'Loss level')):
        if value is None:continue
        if type(value) is not int or not (value == -1 or 0 <= value <= 99):
            raise FormatError(f'{label} is -1 (the player\'s level) or 0-99')
        if value != _s32(data, at) and not (value == -1 and _s32(data, at) < 0):   # any negative already means "player's CLv"
            out[at:at + 4] = value.to_bytes(4, 'big', signed=True)
    return bytes(out)
