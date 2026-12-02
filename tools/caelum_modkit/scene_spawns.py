"""Player spawn points per scene, for the 3D preview's "Preview Spawn Area" camera.

Spawns are the ``TObjPlayerSet`` records (object type 0 in the city and lobby class tables, constructor
0x800BE1D0; quest_types.json) of every object placement set (quest_sets: story chapter ``*_o.dat``, the free-battle
``map_city_off/on_battle_o.dat``, lobby ``SET/map_*o.dat``). Each set is placed in the scene ``quest_sets.scene_for``
gives; its records' POS (+0x10) are world coordinates in that scene's model space (game units, 10 per metre) and
ANG Y (+0x20, 0x10000 = 360 degrees) the facing: forward is (sin Y, 0, cos Y), every set's spawns face the room.

Battle stages (``n_map_*`` / ``r_map_*``) and a few other scenes have no placement set and so no spawn: the camera
then starts on the world origin, where the stages' battle field lies.
"""
import math

from . import quest_sets

PLAYER_CLASS = 'TObjPlayerSet'
CLUSTER = 60.0     # game units: spawns this close to each other form one spawn area (city: 4 per side, ~25 apart)
VIEW_WIDTH = 110.0  # game units filling the view's height at the target (5.5 m): the eye stands about 95 units behind
CLIP = 60.0        # game units kept in front of the target; geometry nearer the eye (railings, door frames) is cut away
EYE_HEIGHT = 15.0  # look at the player's middle rather than their feet
FOV = math.radians(60)  # perspective camera, vertical field of view
PITCH = 0.3        # radians: the eye above the players, looking down past them (OrbitView: positive pitch = eye above)


def spawns(report, reader):
    """{scene asset id: [(x, y, z, set name, facing degrees), ...]} from every object placement set on the disc."""
    out = {}
    for asset_id, asset in enumerate(report['assets']):
        if not quest_sets.is_set(asset) or quest_sets.kind_of(asset['name']) != quest_sets.OBJECT:
            continue
        try:
            records = quest_sets.parse(reader.read(asset_id), quest_sets.OBJECT)
        except Exception:
            continue
        area = quest_sets.area_of(asset['name'], quest_sets.OBJECT, {r['type'] for r in records}, report)
        points = [(r['pos'], (r['angle'][1] & 0xFFFF) * 360.0 / 0x10000) for r in records
                  if quest_sets.class_of(quest_sets.OBJECT, area, r['type']) == PLAYER_CLASS]
        if not points:
            continue
        scene = quest_sets.scene_for(report, asset['name'])
        if scene is None:
            continue
        scene_id = scene.get('id', report['assets'].index(scene))
        out.setdefault(scene_id, []).extend((float(x), float(y), float(z), asset['name'], facing) for (x, y, z), facing in points)
    return out


def area(points):
    """The busiest spawn area: the spawn with most others within CLUSTER, averaged with those neighbours."""
    if not points:
        return None
    near = lambda p, q: math.dist(p[:3], q[:3]) <= CLUSTER
    best = max(points, key=lambda p: (sum(near(p, q) for q in points), -math.dist(p[:3], (0, 0, 0))))
    group = [q for q in points if near(best, q)]
    centre = tuple(sum(q[i] for q in group) / len(group) for i in range(3))
    sets = sorted({q[3] for q in group}) if len(best) > 3 else []
    facing = None
    if len(best) > 4:   # circular mean of the group's facings
        sx = sum(math.sin(math.radians(q[4])) for q in group);sz = sum(math.cos(math.radians(q[4])) for q in group)
        facing = math.degrees(math.atan2(sx, sz)) if abs(sx) + abs(sz) > 1e-6 else None
    return {'centre': centre, 'count': len(group), 'sets': sets, 'facing': facing}


def focus(points):
    """OrbitView.apply_focus settings for a scene's spawn area; points may be empty (world origin)."""
    found = area(points)
    centre = found['centre'] if found else (0.0, 0.0, 0.0)
    out = {'target': (centre[0], centre[1] + EYE_HEIGHT, centre[2]), 'width': VIEW_WIDTH, 'clip': CLIP,
           'pitch': PITCH, 'fov': FOV, 'spawn': found}
    if found and found.get('facing') is not None:
        # OrbitView looks along world (sin yaw, 0, -cos yaw); looking where the players face puts the camera behind them.
        # With the perspective camera the eye stands inside the spawn room, behind and above the players.
        out['yaw'] = math.pi - math.radians(found['facing'])
    return out
