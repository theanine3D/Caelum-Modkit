"""Animated 3D previews of the NPCs tab's characters (2026-11-29): a named appearance, a field NPC, a Story Character's
custom model, played with the motions the game gives them, through the same animation picker as the other tabs.

Motions per row (character_motions):
- a named appearance and a Story Character (also a new one): the player motions of its class (motion_catalog:
  PlyMotionData.rlc, its class group's field slots, the lobby and the battle motions), the set its export carries;
- a field NPC: the town NPC motions its class plays (PlyMotionNpcTown.cpt, when it is a town class), then the motions
  model_motions.motions_for finds for its model (its own BML's .njm motions: the walking mekas). The player motions
  (model_motions rule 5) are a fallback: only for a model with the player body's node tree and no motions of its own
  (no town motions either), such as the unused NPC models.

Posing (posed_assembly): the moving part (the body, or a field NPC's one model) gets character_motion.pose, the game's
Nj_Motion_NodeTransform per animated node; attached parts (head, hair, cap) follow their body node as
character_assembly._assembly hangs them at rest. Each sampled frame is drawn with the row's own mesh builder, so the
vertices line up with frame 0's faces (model_motions.animated_mesh does the same for single models).
"""
from array import array

from .formats import FormatError


def posed_assembly(assembly, motion, frame):
    """A copy of an assembly (character_assembly / character_catalog.npc_assembly) with its nodes' world matrices at
    `frame` of `motion` (decoded: character_motion.decode / decode_nmdm)."""
    from . import character_assembly as ca, character_motion as cm
    parts = dict(assembly['parts'])
    moving = 'body' if 'body' in parts else 'model'
    part = parts[moving]
    worlds = cm.pose(part['payload'], part['nodes'], motion, frame)
    nodes = [dict(n, world_matrix=w) for n, w in zip(part['nodes'], worlds)]
    parts[moving] = dict(part, nodes=nodes)
    for role, other in assembly['parts'].items():
        anchor = other.get('attachment_body_node')
        if role == moving or anchor is None:
            continue
        parts[role] = dict(other, nodes=ca.rest_nodes(other['payload'], nodes[anchor]['world_matrix'], motion=False))
    return dict(assembly, parts=parts)


def animate(build, motion, max_samples=60):
    """build(frame, textured) -> preview mesh; returns frame 0's mesh with every sampled frame's vertices in
    mesh['animation'] (OrbitView plays them), as model_motions.animated_mesh."""
    frames = max(1, motion['frames'])
    step = max(1, -(-frames // max_samples))
    mesh = build(0, True)
    samples = []
    for frame in range(0, frames, step):
        posed = mesh if frame == 0 else build(frame, False)
        if len(posed['vertices']) != len(mesh['vertices']):
            raise FormatError("the motion changes the model's geometry")
        samples.append(array('f', (c for v in posed['vertices'] for c in v)))
    mesh['animation'] = {'frames': samples, 'motion_frames': frames, 'step': step}
    return mesh


def character_motions(report, project, kind, entry, library=None, town=None):
    """[{'name', 'source': ('rlc', chunk) | ('town', index) | ('asset', motion entry)}] the preview offers for an NPCs-tab
    row (kind 'npc' / 'scn': a named appearance or a new Story Character; 'fld': a field NPC). library / town: the
    motion_catalog libraries (built once by the caller), or None."""
    from . import motion_catalog as mc, model_motions as mm
    out = []
    if kind in ('npc', 'scn'):
        if library is not None and entry.get('class_index') is not None:
            for chunk in mc.character_motions(library, entry['class_index']):
                m = library['motions'][chunk]
                if not m.get('error'):
                    out.append({'name': 'PlyMotionData ' + mc.action_name(m, entry['class_index']), 'source': ('rlc', chunk)})
        return out
    if town is not None and mc.town_group(entry.get('cls')) is not None:
        out += [{'name': mc.town_title(m), 'source': ('town', m['index'])} for m in town['motions']]
    model = report['assets'][entry['model_asset']] if entry.get('model_asset') is not None else None
    if model is not None and model['kind'] == 'Ninja model':
        found = mm.motions_for(report, model, project=project)
        if out:   # the town motions are listed above (motions_for has them too); no player-motion fallback either
            found = [m for m in found if m.get('chunk') is None and m.get('town') is None]
        out += [{'name': m['name'], 'source': ('asset', m)} for m in found]
    return out


def decode(report, project, choice, town=None):
    """The decoded motion of a character_motions entry, as the project has it."""
    from . import character_assembly as ca, character_motion as cm, motion_catalog as mc, model_motions as mm
    what, value = choice['source']
    if what == 'rlc':
        library = next(a for a in report['assets'] if mc.is_library(a))
        return mm.decoded_motion(report, project, {'id': library['id'], 'chunk': value})
    if what == 'town':
        if town is None:raise FormatError('The town NPC motions are not available on this disc')
        from .prop_rig import _current
        return cm.decode(_current(report, project, town['library']), value)
    return mm.decoded_motion(report, project, value)


def cache_part(choice):
    """A hashable stand-in for a motion entry in preview cache keys."""
    what, value = choice['source']
    return (what, value['id'], value.get('chunk'), value.get('town')) if what == 'asset' else (what, value)
