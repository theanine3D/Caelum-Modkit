"""Constrained CPU deck names, card lists, Story Character swaps and AI assignments.

Story Character swap: the deck's first card (+0x18) is the CPU's Story Character. The spawner 8028C4EC
(port_cards_8028C4EC) converts it to the setup faction byte through 80306834 and copies the whole deck; the AI's
talk profile follows the same card (AI_InitForPlayer 8025FCB0, port_ai_8025FCB0: card -> table 80422788 index ->
AITalk_SetProfileForSpeaker), and global/embedded AI selection checks the faction (8025FA40). A swap is therefore
limited to the 24 normal Story Characters of the SAME faction, which keeps the player side, the AI selector and the
embedded table valid; the 30 cards must then come from the new character's verified stock pool."""
from collections import Counter
from functools import lru_cache
import json
from pathlib import Path
import struct
from .formats import FormatError

DECK, STRIDE, AI, CUSTOM, CUSTOM_STRIDE = 0x1FE8, 0x58, 0x2434, 0x20F8, 0x114
NAME_SIZE = 16  # Conservative name budget; preserve the following eight header bytes.
RATING = 0x20F0  # Signed halfword per authored deck; protected rating metadata.


def name_language(report,lang):
    # Japan's English map copies also contain the original Japanese deck names.
    return 'j' if report['identity']['region']=='japan' else lang


def name_encoding(lang):
    if lang not in ('e','f','g','j','s'):
        raise FormatError('Unsupported map language')
    return 'shift_jis' if lang == 'j' else 'latin-1'


def name_bytes(text, lang):
    if not isinstance(text,str) or not text.strip() or not all(c.isprintable() for c in text):
        raise FormatError('Use a nonempty name without control characters or line breaks')
    try:
        raw=text.encode(name_encoding(lang),'strict')
        if raw.decode(name_encoding(lang),'strict')!=text:
            raise UnicodeError('Name does not round trip')
    except UnicodeError as error:
        raise FormatError('Name cannot be encoded in this map language') from error
    if len(raw)>=NAME_SIZE:
        raise FormatError('Opponent names allow at most 15 encoded bytes (Japanese characters usually take two)')
    return raw.ljust(NAME_SIZE,b'\0')


def name_text(data,index,lang):
    raw=data[DECK+index*STRIDE:DECK+index*STRIDE+NAME_SIZE]
    try:
        text=raw.split(b'\0',1)[0].decode(name_encoding(lang),'strict')
        if not text or not all(c.isprintable() for c in text):raise UnicodeError('Unsupported stock name')
        return text
    except UnicodeError as error:
        raise FormatError('This opponent name has an unsupported encoding; retain its stock bytes') from error


@lru_cache(maxsize=1)
def catalog():
    return json.loads(Path(__file__).with_name('opponent_profiles.json').read_text(encoding='utf-8'))


def card_label(ident):
    row=catalog()['cards'].get(str(ident))
    return f"{ident} · {row['name']}" if row else str(ident)


def slots(data,lang=None):
    if len(data)!=0x5A18:
        raise FormatError('Invalid opponent map size')
    players=[p for p in range(1,4) if data[0x5A10+p*2]==3]
    result=[]
    for index in range(3):
        at=DECK+index*STRIDE
        ids=struct.unpack_from('>31H',data,at+24)
        if ids[0]==65535:continue
        character=catalog()['characters'].get(str(ids[0]))
        result.append({'index':index, 'player':players[index] if index<len(players) else None,
                       'sc':ids[0], 'cards':ids[1:],
                       'name':data[at:at+16].split(b'\0',1)[0].decode(name_encoding(lang) if lang else 'shift_jis','replace'),
                       'ai':struct.unpack_from('>i',data,AI+index*4)[0],
                       'rating':struct.unpack_from('>h',data,RATING+index*2)[0],
                       'embedded_faction':data[CUSTOM+index*CUSTOM_STRIDE+0x110],
                       'editable':bool(character and index<len(players) and data[at+86:at+88]==b'\xff\xff')})
    return result


def slot(data,index):
    if type(index) is not int or not 0<=index<3:
        raise FormatError('Select an existing opponent deck slot')
    row=next((r for r in slots(data) if r['index']==index),None)
    if row is None or not row['editable']:
        raise FormatError('This opponent is empty, special, or has no supported CPU player slot')
    return row


def sc_choices(stock,index):
    """Normal Story Characters a deck may switch to: the same faction as its stock character."""
    faction=catalog()['characters'][str(slot(stock,index)['sc'])]['faction']
    return [int(k) for k,v in sorted(catalog()['characters'].items(),key=lambda kv:int(kv[0])) if v['faction']==faction]


def ai_choices(stock,index):
    row=slot(stock,index);faction=catalog()['characters'][str(row['sc'])]['faction']
    choices=[(row['ai'],f"Stock ({row['ai']})")]
    if row['embedded_faction']==faction and row['ai']!=-1:
        choices.append((-1,'Embedded map AI'))
    for personality in catalog()['personalities']:
        if personality['faction']==faction and personality['index']!=row['ai']:
            choices.append((personality['index'],f"{personality['index']} · {personality['name']}"))
    return choices


def validate(stock,current,lang=None):
    if len(stock)!=0x5A18 or len(current)!=len(stock):
        raise FormatError('Invalid opponent map size')
    allowed=set()
    for row in slots(stock):
        if not row['editable']:continue
        index=row['index'];at=DECK+index*STRIDE+26;word=AI+index*4;sc_at=at-2
        allowed.update(range(sc_at,at+60));allowed.update(range(word,word+4))
        start=DECK+index*STRIDE
        allowed.update(range(start,start+NAME_SIZE))
        if stock[start:start+NAME_SIZE]!=current[start:start+NAME_SIZE]:
            valid=False
            for language in ((lang,) if lang else ('e','j')):
                try:
                    name_text(stock,index,language)
                    valid=name_bytes(name_text(current,index,language),language)==current[start:start+NAME_SIZE]
                except FormatError:
                    continue
                if valid:break
            if not valid:
                raise FormatError('An edited opponent name must fit its language and 15-byte terminated name field')
        sc=struct.unpack_from('>H',current,sc_at)[0]
        if sc!=row['sc'] and sc not in sc_choices(stock,index):
            raise FormatError('A Story Character can only be swapped for a normal Story Character of the same faction')
        if stock[sc_at:at+60]!=current[sc_at:at+60]:
            ids=struct.unpack_from('>30H',current,at)
            candidates=catalog()['characters'][str(sc)]['cards']
            if any(ident not in candidates for ident in ids):
                raise FormatError('Use cards already used by this Story Character in verified stock decks')
            if max(Counter(ids).values())>3:
                raise FormatError('An edited deck may contain at most three copies of each card')
        if stock[word:word+4]!=current[word:word+4]:
            value=struct.unpack_from('>i',current,word)[0]
            if value not in {ident for ident,_ in ai_choices(stock,index)}:
                raise FormatError('AI selection must match the opponent faction; embedded AI must be available')
    return allowed


def update(stock,current,index,*,cards=None,ai_index=None,sc=None,name=None,lang='e'):
    slot(stock,index)
    changed=bytearray(current)
    if name is not None:
        # An unchanged field never rewrites stock padding or normalizes its bytes.
        if name!=name_text(current,index,lang):
            start=DECK+index*STRIDE
            changed[start:start+NAME_SIZE]=name_bytes(name,lang)
    if sc is not None:
        if type(sc) is not int or sc not in sc_choices(stock,index):
            raise FormatError('Select a normal Story Character of the same faction')
        struct.pack_into('>H',changed,DECK+index*STRIDE+24,sc)
    if cards is not None:
        for position,ident in cards.items():
            if type(position) is not int or not 0<=position<30 or type(ident) is not int or not 0<ident<65535:
                raise FormatError('Select one of 30 deck positions and an existing card ID')
            struct.pack_into('>H',changed,DECK+index*STRIDE+26+position*2,ident)
    if ai_index is not None:
        if type(ai_index) is not int or not -1<=ai_index<30:
            raise FormatError('Select an existing AI personality or embedded map AI')
        struct.pack_into('>i',changed,AI+index*4,ai_index)
    validate(stock,bytes(changed),lang)
    return bytes(changed)
