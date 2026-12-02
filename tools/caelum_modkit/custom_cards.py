"""A project's new creature cards in the Creatures and Audio tabs: Custom Creatures and Custom Sounds.

A new card (new_cards, the New Card wizard) keeps everything that is its own inside its record in
caelum_new_cards.json: its own figure model (figure_skins: 'skin', an imported BML + loose GVM, or a disc model with
the same node tree) and its own sounds (card_sounds: 'sounds', another sound id, silence or a WAV). A card without a
skin draws its base card's stock model; a sound without a replacement plays the base creature's sound. The tabs list
these per card so they can be found and edited without touching the stock creature:
- Custom Creatures: export the card's model (its own, else the base's) as the creature GLB; import a GLB rigged to
  that skeleton as the card's own model (figure_skins.import_model: a pack-only BML and GVM, never the stock files);
  restore it to the base card's model.
- Custom Sounds: one row per sound of the base creature's figure: play, export as WAV, import a WAV for it, restore it
  to the base creature's sound.
Every change rewrites the card through new_cards.add, one Undo step.
"""
from .formats import FormatError


def creature_cards(project):
    """The project's new cards whose base is a creature card (Story Characters and item cards are not figures)."""
    from . import card_models, new_cards
    if project is None:return []
    try:
        cards = new_cards.load(project)
    except FormatError:
        return []
    creatures = (card_models.catalog(project.report).get('creatures') or {})
    return [c for c in cards if c.get('base') in creatures and not new_cards.is_story(c)]


def card(project, card_id):
    found = next((c for c in creature_cards(project) if c['id'] == card_id), None)
    if found is None:raise FormatError(f"Card {card_id} is not one of this project's new creature cards")
    return found


def _save(project, record):
    from . import new_cards
    new_cards.add(project, record)


def base_row(report, record):
    from . import card_models
    return card_models.catalog(report)['creatures'][record['base']]


def model_text(record):
    skin = record.get('skin')
    if not skin:return "the base card's model"
    if skin.get('files'):return f"its own model ({skin.get('title') or skin['bml']})"
    return f"{skin['bml']} model {skin.get('model', 0)} (a disc model)"


def model_bytes(project, record):
    """(model member bytes, texture bank bytes) of the card's own imported model, or None when it has none."""
    from . import figure_skins
    skin = record.get('skin') or {}
    if not skin.get('files'):return None
    model = figure_skins.skin_member(project.object(skin['files'][skin['bml']]), skin.get('model', 0))
    gvm = next((project.object(d) for name, d in skin['files'].items() if name.lower().endswith('.gvm')), None)
    return model, gvm


def export_glb(project, card_id, motions=True):
    """(GLB, info) of the card's figure on its skeleton: its own model, else the base card's."""
    from . import card_replacement
    record = card(project, card_id)
    skin = record.get('skin') or {}
    if skin and not skin.get('files'):
        raise FormatError(f"Card {card_id} draws {skin['bml']} model {skin.get('model', 0)} from the disc: export that "
                          'model from its file, or import a model of its own here')
    own = model_bytes(project, record)
    return card_replacement.export_creature(project.report, project, base_row(project.report, record),
                                            record.get('name_en', ''), motions=motions, overrides=own)


def import_glb(project, card_id, glb, title=''):
    """The GLB (rigged to the exported skeleton) becomes the card's own model; returns the new skin."""
    from . import figure_skins
    record = dict(card(project, card_id))
    record['skin'] = figure_skins.import_model(project, record['base'], glb, title or 'imported model')
    _save(project, record)
    return record['skin']


def restore_model(project, card_id):
    record = dict(card(project, card_id))
    if not record.get('skin'):return False
    record.pop('skin', None)
    _save(project, record)
    return True


def sounds(project, record):
    """[{'id', 'function', 'replace' (dict or None)}] for every sound of the base creature's figure."""
    from . import card_sounds
    replaced = {s['id']: s['replace'] for s in record.get('sounds') or ()}
    return [{'id': row['id'], 'function': row['function'], 'replace': replaced.get(row['id'])}
            for row in card_sounds.card_sounds(project.report, record['base'])]


def sound_text(replace):
    if not replace:return "the base creature's sound"
    if 'id' in replace:return f"sound 0x{replace['id']:X}"
    if replace.get('mute'):return 'nothing (silent)'
    return f"{replace.get('title') or replace['file']} (WAV)"


def sound_wav(project, card_id, sound):
    """WAV bytes of what the card plays for one of its sounds (raises FormatError when it plays nothing)."""
    from . import card_sounds
    record = card(project, card_id)
    replace = next((s['replace'] for s in record.get('sounds') or () if s['id'] == sound), None) or {}
    if replace.get('mute'):raise FormatError('This sound is silent on the card')
    if replace.get('object'):return project.object(replace['object'])
    return card_sounds.sound_wav(project.report, project, replace.get('id', sound))


def set_sound(project, card_id, sound, replace):
    """Give one of the card's sounds a replacement ({'id'} / {'mute': True} / {'file', 'object'[, 'title']}), or
    None for the base creature's sound again."""
    record = dict(card(project, card_id))
    if sound not in {row['id'] for row in sounds(project, record)}:
        raise FormatError(f"Sound 0x{sound:X} is not one of card {card_id}'s sounds")
    rows = [s for s in record.get('sounds') or () if s['id'] != sound]
    if replace:rows.append({'id': sound, 'replace': dict(replace)})
    if rows:record['sounds'] = sorted(rows, key=lambda s: s['id'])
    else:record.pop('sounds', None)
    _save(project, record)


def import_sound(project, card_id, sound, data, title=''):
    from . import card_sounds
    name, digest = card_sounds.import_wav(project, data)
    set_sound(project, card_id, sound, {'file': name, 'object': digest, 'title': title or name})
