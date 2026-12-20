"""Scene lighting and fog: which table records a scene uses, glTF light export/import, record writers.

Native sources (PAL code; one codebase runs every region, and the four data files are identical on
PAL/USA/Japan):
- lightentry.bin: little-endian 0x44-byte records (8 x 96, the last one 3 bytes short), loaded by
  8008EA9C. 8008E984 Light_ApplySceneEntry copies record N into the scene light (0x8049AAC0), applied by
  8008E4C4: +0x00 direction (normalised there), +0x28 colour (Nj light 0, 8008E2B0), +0x38 ambient
  (Nj_SetLightAmbient via 8008E100). +0x0C is recomputed from the direction (8008E344); +0x18 is copied
  but holds uninitialised bytes in most records, so both are preserved byte for byte.
  N = r13-0x539C = word 0 of the stage's entry in 0x804A7D38 (Scene_SetCurrent 8011BA78): the area
  (city 0, lobbies 15); in card battles TCGame (r13-0x4450) +0x174 = the battle stage = the map's
  position in area 1's file list (80229468); +48 under Mode_UseAltAssetSet (801AC748, r2-0x6E90 = 48.0).
- fogentry.dat / fogentry_card.dat / fogentry_a.dat: big-endian 0x40-byte records {type, colour
  00RRGGBB, far, near, density, ...}, 128 each. 8004F668 Fog_InitForScene: battles use
  fogentry_card[battle stage table (r13-0x4458, 32-byte records) +4] (indexed by stage = list position - 1; checked in
  game RAM 2026-11-08: stage 10 -> TFogCtrl entry id 11); field scenes use the area's id
  in 0x8043BC50 (city variants 1/2 add 3/2; card lobbies, list positions >= 15, use 37).
Area file lists (801200E8; 0x804557F0, alternate 0x80455918) name the scene files of each position.

Lobbies of their own (Modkit 0.7.94, with Caelum's lobby_light.h): every lobby uses light record 15 and fog 34 (lobby
list positions 0-14) or 37 (15 and up, new lobbies too), so a lobby's light was every lobby's. A lobby's light and fog
are now its own: caelum_lobby_lights.bin (LOBBY_FILE, an added project file of kind LOBBY_KIND) holds, per lobby list
position (0-19 the stock lobby scenes, 20 and up the new lobbies map_cardlobby<position - 14>), a light record in
lightentry.bin's layout and a fog record in fogentry.dat's. Caelum puts them in place of records 15 / 34 / 37 while
that lobby's scene applies its light and fog; without an entry the shared records apply as before. Only Caelum
players see a lobby's own lighting (stock clients keep the shared records).

Episode I&II (ep12_binding; pso-decomp, USA Plus): the same record layouts, chosen by the area id of the floor
(asset_info.EP12_SCENE_FLOORS). init_area_lights: lightentry.bin[area], + 48 when is_ult_map (Ultimate, Episode I).
create_area_fog_ctrl: fogentry.dat[area_fog_row_table[area]]; fogentry_a.dat, same row, when is_ult_map. The row table
is the same in the USA and USA Plus PsoV3.dol (0x80497BD0 / 0x8049C670). The Dragon and Gal Gryphon arenas pass a
light written in their own code to init_map_lights (init_dragon_area_scene, init_gryphon_area): exported, not editable.
Every layout variant of a map, and every lobby, shares its area's records; there are no lobbies of their own there.
"""
import json,math,re,struct

from .formats import FormatError
from . import units

LIGHT_FILE='lightentry.bin';FOG_FIELD='fogentry.dat';FOG_CARD='fogentry_card.dat';FOG_ALT='fogentry_a.dat'
FILES=(LIGHT_FILE,FOG_FIELD,FOG_CARD,FOG_ALT)
LIGHT_SIZE=0x44;FOG_SIZE=0x40;FOG_RECORDS=128;ALT_LIGHT_OFFSET=48
BLENDER_LUX=683.0        # Blender 5.2 glTF exporter: sun strength 1 W/m2 = 683 lx
UNITS_PER_METRE=20   # the import code's scale (units.INTERNAL_UNITS_PER_METRE); files are normalized to it
# Area file lists (rel base names, list positions) from the PAL DOL, 0x804557F0 / 0x80455918.
CITY=('map_city00_00','map_city01_00','map_city02_00')
BATTLE=('','n_map_01','r_map_01','r_map_02','r_map_03','n_map_02','r_map_05','r_map_04','n_map_04','n_map_05',
        'n_map_03','MapMan','n_map_07','n_map_15','n_map_16','n_map_08','n_map_09','n_map_13','n_map_10','n_map_06')
LOBBY=('map_lobby_01','map_lobby_02','map_lobby_03','map_lobby_04','map_lobby_05','map_lobby_06','map_lobby_07',
       'map_lobby_08','map_lobby_09','map_lobby_10','map_lobby_red_be00','map_lobby_yellow_be00','map_lobby_green_be00',
       'map_soccer11','map_soccer12','map_cardlobby01','map_cardlobby02','map_cardlobby03','map_cardlobby04','map_cardlobby05')
ALT_CITY=('map_acity00_00',)
BATTLE_FOG=(1,2,3,4,5,6,7,12,9,25,11,16,13,18,19,20,21,22,23)   # battle stage table +4, stages 0..18
FIELD_FOG={0:33,15:34}                                             # 0x8043BC50 by area
# Records only the two free battle stages use (stage 10 MapMan, stage 16 n_map_13: light stage + 1, fog stage table +4).
# New Scene (new_scenes.py) replaces them whole: the bytes the light editor keeps do change the look (record 11's
# +0x0C..+0x27 left figures red under a copied light, game snapshots 2026-11-08), so a new stage takes all of them.
SLOT_LIGHT=(11,17);SLOT_FOG_CARD=(11,21)
LOBBY_FILE='caelum_lobby_lights.bin';LOBBY_KIND='Lobby lighting'
LOBBY_MAGIC=b'CLL1'            # then u32 count, then per lobby: u16 position, u8 flags (1 light, 2 fog), u8 0, light, fog
LOBBY_ENTRY=4+LIGHT_SIZE+FOG_SIZE
LOBBY_LIGHT=15                 # the record every lobby's light comes from (area 15)


# Episode I&II: area id -> fog record (area_fog_row_table), and the suns the game code sets itself
# {(area, Ultimate): (direction, colour, ambient colour, +0x18, intensity, ambient)}.
EP12_FOG=(33,1,2,3,4,5,14,15,30,31,32,23,16,34,35,34,19,47,96,97,98,64,65,24,25,26,27,28,40,41,66,99,100,16,73,75)
EP12_LOBBY_AREA=15
CODE_LIGHT_NOTE="The game code sets this arena's light: the changed sun is not imported (the fog is)"
EP12_CODE_LIGHT={(0x0B,False):((-1.45,2.8,-.4),(1.,.51,.4),(.1,.24,.4),1.,.96,.3),
                 (0x0B,True):((-1.45,2.8,-.4),(.85,1.,1.),(.1,.24,.4),1.,.96,.75),
                 (0x1E,False):((-.46,.88,-.13),(.64,.7,.74),(.1,.24,.4),1.,1.,.15)}
EP12_ULTIMATE_SAME_MAP=(0x0E,0x10,0x11)   # Episode I areas whose one map is also the Ultimate one


def _ep12_record(area,ultimate):
    """(light record or None when the game code sets the light, (fog file, record)) of an Episode I&II area."""
    light_index=None if (area,ultimate) in EP12_CODE_LIGHT else area+(ALT_LIGHT_OFFSET if ultimate else 0)
    return light_index,(FOG_ALT if ultimate else FOG_FIELD,EP12_FOG[area])


def ep12_binding(scene_name):
    """binding() for a scene of an Episode I&II disc. 'light' is None where the game code sets the light ('code_light'
    then holds it as a light record)."""
    from .asset_info import EP12_FLOOR_BY_MAP
    base=scene_name.rsplit('/',1)[-1].lower()
    if not base.endswith('n.rel'):return None
    if re.match(r'map_(lobby|soccer)',base):area,ultimate,label=EP12_LOBBY_AREA,False,'lobby'
    else:
        m=re.match(r'(map_[a-z]+\d\d)',base);floor=EP12_FLOOR_BY_MAP.get(m.group(1)) if m else None
        if floor is None:return None
        area,ultimate,label=floor[1],m.group(1)==floor[4],floor[2]
    light_index,fog_record=_ep12_record(area,ultimate)
    info={'light':light_index,'fog':fog_record,'context':'%s%s (area %d)'%(label,', Ultimate' if ultimate else '',area),'ep12':True}
    if light_index is None:
        direction,colour,ambient,pad,intensity,level=EP12_CODE_LIGHT[area,ultimate]
        info['code_light']=struct.pack('<17f',*direction,0,0,0,pad,intensity,level,1,*colour,1,*ambient)
    if area in EP12_ULTIMATE_SAME_MAP:
        info['note']='on Ultimate this map takes light record %d and %s instead'%(area+ALT_LIGHT_OFFSET,FOG_ALT)
    return info


def _ep12_users(light=None,fog=None):
    from .asset_info import EP12_SCENE_FLOORS
    out=[]
    for floor in EP12_SCENE_FLOORS:
        for name,ultimate in ((floor[3],False),(floor[4],True)):
            if name:
                b=_ep12_record(floor[1],ultimate)
                if (light is not None and b[0]==light) or (fog is not None and b[1]==fog):out.append(name)
    b=_ep12_record(EP12_LOBBY_AREA,False)
    if (light is not None and b[0]==light) or (fog is not None and b[1]==fog):out.append('map_lobby / map_soccer')
    return out


def binding(scene_name):
    """{'light': record, 'fog': (file, record), 'context': text} for a scene render REL, or None."""
    base=scene_name.rsplit('/',1)[-1]
    if not base.lower().endswith('n.rel'):return None
    rel=base[:-5]
    if rel in CITY:
        k=CITY.index(rel);return {'light':0,'fog':(FOG_FIELD,33+(3 if k==1 else 2 if k==2 else 0)),'context':'city (area 0, variant %d)'%k}
    if rel in ALT_CITY:
        return {'light':ALT_LIGHT_OFFSET,'fog':(FOG_ALT,33),'context':'city, alternate asset set (area 0 + 48)'}
    if rel in LOBBY:
        k=LOBBY.index(rel);return {'light':15,'fog':(FOG_FIELD,37 if k>=15 else 34),'context':'lobby (area 15, position %d)'%k,'lobby':k}
    m=re.fullmatch(r'map_cardlobby(\d{2})',rel)
    if m and int(m.group(1))>=6:   # a new lobby (new_lobbies.py): map 20.. takes the card lobbies' path (fog 37, light 15)
        k=int(m.group(1))+14
        return {'light':15,'fog':(FOG_FIELD,37),'context':'new card lobby (area 15, position %d)'%k,'lobby':k}
    if rel in BATTLE[1:]:   # list position k = stage + 1: light record k (TCGame +0x174), fog = stage table +4 of stage k - 1
        k=BATTLE.index(rel);return {'light':k,'fog':(FOG_CARD,BATTLE_FOG[k-1]),'context':'card battle stage %d'%(k-1)}
    return None


def binding_for(report,scene_name):
    """The records of a scene of this disc: Episode I&II chooses them by its own areas (ep12_binding)."""
    from . import game_profiles
    return ep12_binding(scene_name) if game_profiles.is_ep12(report) else binding(scene_name)


def users(light=None,fog=None,info=None):
    """Scene RELs that share a light record / fog record (edits apply to all of them). A lobby (info with 'lobby')
    shares nothing: its light and fog are its own (caelum_lobby_lights.bin). Episode I&II (info with 'ep12'): the map
    names, each standing for all its layout variants."""
    if info is not None and info.get('ep12'):return _ep12_users(light,fog)
    if info is not None and info.get('lobby') is not None:
        return []
    out=[]
    for name in CITY+ALT_CITY+LOBBY+BATTLE[1:]:
        b=binding(name+'n.rel')
        if b and ((light is not None and b['light']==light) or (fog is not None and b['fog']==fog)):out.append(name+'n.rel')
    return out


def shared_names(info):
    """Every scene an import into this one's records changes, for the import review."""
    out=users(light=info['light'],info=info)
    if info.get('ep12'):out+=[n for n in users(fog=info['fog'],info=info) if n not in out]
    return out


# ---- records ----

def light(data,index):
    if not 0<=index or (index+1)*LIGHT_SIZE>len(data):raise FormatError('Light record outside lightentry.bin')
    f=struct.unpack_from('<17f',data,index*LIGHT_SIZE)
    return {'direction':list(f[0:3]),'colour':list(f[10:13]),'ambient':list(f[14:17])}


def same(a,b,tolerance=5e-4):return all(abs(x-y)<=tolerance for x,y in zip(a,b))


def same_direction(a,b):
    la,lb=math.hypot(*a),math.hypot(*b)
    return la>0 and lb>0 and sum(x*y for x,y in zip(a,b))/(la*lb)>=math.cos(math.radians(0.05))


def set_light(data,index,direction,colour,ambient):
    """lightentry.bin with record `index` changed; every other byte (+0x0C, +0x18..+0x27, pads) kept.
    Fields equal to the stored ones within export rounding keep their original bytes."""
    if not 0<=index or (index+1)*LIGHT_SIZE>len(data):raise FormatError('Light record outside lightentry.bin')
    for label,v,low,high in (('direction',direction,-1e6,1e6),('colour',colour,0,8),('ambient',ambient,0,8)):
        if len(v)!=3 or any(type(x) not in (int,float) or not math.isfinite(x) or not low<=x<=high for x in v):raise FormatError('Invalid light '+label)
    length=math.hypot(*direction)
    if length<1e-6:raise FormatError('Light direction must not be zero')
    out=bytearray(data);at=index*LIGHT_SIZE;old=light(data,index)
    if not same_direction(direction,old['direction']):struct.pack_into('<3f',out,at,*(x/length for x in direction))
    if not same(colour,old['colour']):struct.pack_into('<3f',out,at+0x28,*colour)
    if not same(ambient,old['ambient']):struct.pack_into('<3f',out,at+0x38,*ambient)
    return bytes(out)


def fog(data,index):
    if not 0<=index<FOG_RECORDS or len(data)<FOG_RECORDS*FOG_SIZE:raise FormatError('Fog record outside the fog table')
    kind,colour,far,near,density=struct.unpack_from('>IIfff',data,index*FOG_SIZE)
    return {'type':kind,'colour':[(colour>>16&255)/255,(colour>>8&255)/255,(colour&255)/255],'near':near,'far':far,'density':density}


def set_fog(data,index,colour,near,far,density=None):
    if not 0<=index<FOG_RECORDS or len(data)<FOG_RECORDS*FOG_SIZE:raise FormatError('Fog record outside the fog table')
    if len(colour)!=3 or any(type(x) not in (int,float) or not 0<=x<=1 for x in colour):raise FormatError('Fog colour must be three values 0..1')
    for v in (near,far)+((density,) if density is not None else ()):
        if type(v) not in (int,float) or not math.isfinite(v) or abs(v)>1e7:raise FormatError('Invalid fog distance/density')
    if far<near:raise FormatError('Fog far distance must not be below near')
    out=bytearray(data);at=index*FOG_SIZE;old=fog(data,index)
    struct.pack_into('>I',out,at+4,(round(colour[0]*255)<<16)|(round(colour[1]*255)<<8)|round(colour[2]*255))
    if not same((far,),(old['far'],),1e-3*max(1,abs(old['far']))):struct.pack_into('>f',out,at+8,far)
    if not same((near,),(old['near'],),1e-3*max(1,abs(old['near']))):struct.pack_into('>f',out,at+0xC,near)
    if density is not None and not same((density,),(old['density'],),1e-7):struct.pack_into('>f',out,at+0x10,density)
    return bytes(out)


# ---- a lobby's own light and fog (caelum_lobby_lights.bin) ----

def parse_lobby(data):
    """{position: {'light': 0x44 bytes or None, 'fog': 0x40 bytes or None}} of caelum_lobby_lights.bin."""
    if not data:return {}
    if len(data)<8 or data[:4]!=LOBBY_MAGIC:raise FormatError(LOBBY_FILE+': not a lobby lighting file')
    count=struct.unpack_from('<I',data,4)[0]
    if count>256 or len(data)!=8+count*LOBBY_ENTRY:raise FormatError(LOBBY_FILE+': wrong size')
    out={}
    for i in range(count):
        at=8+i*LOBBY_ENTRY;position,flags=struct.unpack_from('<HB',data,at)
        if position>63 or flags&~3 or not flags or position in out:raise FormatError(LOBBY_FILE+': invalid entry %d'%i)
        out[position]={'light':bytes(data[at+4:at+4+LIGHT_SIZE]) if flags&1 else None,
                       'fog':bytes(data[at+4+LIGHT_SIZE:at+LOBBY_ENTRY]) if flags&2 else None}
    return out


def pack_lobby(entries):
    """caelum_lobby_lights.bin for {position: {'light', 'fog'}} (entries with neither are left out)."""
    rows=[(p,e) for p,e in sorted(entries.items()) if e.get('light') or e.get('fog')]
    out=bytearray(LOBBY_MAGIC+struct.pack('<I',len(rows)))
    for position,e in rows:
        light_bytes,fog_bytes=e.get('light') or bytes(LIGHT_SIZE),e.get('fog') or bytes(FOG_SIZE)
        if len(light_bytes)!=LIGHT_SIZE or len(fog_bytes)!=FOG_SIZE or not 0<=position<=63:raise FormatError('Invalid lobby lighting entry')
        out+=struct.pack('<HBB',position,(1 if e.get('light') else 0)|(2 if e.get('fog') else 0),0)+light_bytes+fog_bytes
    return bytes(out)


def lobby_asset(report):
    """The project's caelum_lobby_lights.bin (an added file), or None."""
    return next((a for a in report['assets'][report.get('assets_count',0):] if a['depth']==0 and a['name']==LOBBY_FILE),None)


def lobby_entries(report,reader):
    """The lobby entries as the project has them now ({} without the file)."""
    a=lobby_asset(report)
    if a is None or str(a['id']) not in getattr(reader,'edits',{}):return {}
    return parse_lobby(reader.object(reader.edits[str(a['id'])]))


def scene_records(report,reader,info):
    """(light record bytes, fog record bytes, own light, own fog) a scene shows: a lobby's own records when it has
    them, else the shared ones."""
    files={a['name'].lower():a for a in report['assets'] if a['depth']==0 and a['name'].lower() in FILES}
    def current(name):
        a=files[name.lower()]
        return reader.object(reader.edits[str(a['id'])]) if str(a['id']) in getattr(reader,'edits',{}) else reader.read(a['id'],False)
    table=current(LIGHT_FILE);fog_file,fog_index=info['fog'];fog_table=current(fog_file)
    light_bytes=info['code_light'] if info['light'] is None else table[info['light']*LIGHT_SIZE:(info['light']+1)*LIGHT_SIZE]
    fog_bytes=fog_table[fog_index*FOG_SIZE:(fog_index+1)*FOG_SIZE]
    own=lobby_entries(report,reader).get(info['lobby']) if info.get('lobby') is not None else None
    own=own or {}
    return own.get('light') or light_bytes,own.get('fog') or fog_bytes,bool(own.get('light')),bool(own.get('fog'))


def record_light(record):return light(record,0)


def record_fog(record):
    kind,colour,far,near,density=struct.unpack_from('>IIfff',record,0)
    return {'type':kind,'colour':[(colour>>16&255)/255,(colour>>8&255)/255,(colour&255)/255],'near':near,'far':far,'density':density}


def set_record_fog(record,colour,near,far,density=None):
    """One fog record changed as set_fog changes a table's."""
    table=bytearray(FOG_RECORDS*FOG_SIZE);table[:FOG_SIZE]=record
    return set_fog(bytes(table),0,colour,near,far,density)[:FOG_SIZE]


# ---- glTF ----

def quaternion_to(direction):
    """Rotation taking glTF's light axis (0,0,-1) onto `direction` (x, y, z, w)."""
    length=math.hypot(*direction);d=[x/length for x in direction];a=(0.,0.,-1.)
    dot=sum(x*y for x,y in zip(a,d))
    if dot<-0.999999:return [1.,0.,0.,0.]
    axis=(a[1]*d[2]-a[2]*d[1],a[2]*d[0]-a[0]*d[2],a[0]*d[1]-a[1]*d[0]);w=1+dot
    n=math.sqrt(w*w+sum(x*x for x in axis));return [axis[0]/n,axis[1]/n,axis[2]/n,w/n]


def rotate(q,v):
    x,y,z,w=q;vx,vy,vz=v
    tx,ty,tz=2*(y*vz-z*vy),2*(z*vx-x*vz),2*(x*vy-y*vx)
    return [vx+w*tx+(y*tz-z*ty),vy+w*ty+(z*tx-x*tz),vz+w*tz+(x*ty-y*tx)]


def gltf_light(record,fog_record,info):
    """(light definition, light node, fog node) for a scene GLB."""
    c=record['colour'];peak=max(c);extra='; '+info['note'] if info.get('note') else ''
    if info['light'] is None:light_source='set by the game code of this arena: shown for reference, changes are not imported'
    elif info.get('lobby') is not None:light_source="this lobby's own (caelum_lobby_lights.bin, Caelum players)"
    else:light_source='shared by '+', '.join(users(light=info['light'],info=info))+extra
    fog_source="this lobby's own (caelum_lobby_lights.bin, Caelum players)" if info.get('lobby') is not None else 'shared by '+', '.join(users(fog=info['fog'],info=info))+extra
    definition={'type':'directional','name':'Caelum scene light','color':[x/peak for x in c] if peak>0 else [1,1,1],'intensity':peak*BLENDER_LUX}
    node={'name':'Caelum scene light','rotation':quaternion_to(record['direction']),'extensions':{'KHR_lights_punctual':{'light':0}},
          'extras':{'caelum_ambient':[round(x,6) for x in record['ambient']],'caelum_light_record':'game code' if info['light'] is None else info['light'],
                    'caelum_light_note':'Colour = light colour x strength; ambient is a custom property; '+light_source}}
    fog_node={'name':'Caelum fog','translation':[0,0,0],
              'extras':{'caelum_fog_color':[round(x,6) for x in fog_record['colour']],'caelum_fog_near':round(fog_record['near']/units.GAME_UNITS_PER_METRE,6),
                        'caelum_fog_far':round(fog_record['far']/units.GAME_UNITS_PER_METRE,6),'caelum_fog_density':fog_record['density'],units.KEY:units.GAME_UNITS_PER_METRE,
                        'caelum_fog_record':'%s#%d'%info['fog'],'caelum_fog_note':'Distances in metres; '+fog_source}}
    return definition,node,fog_node


def add_to_glb(glb,record,fog_record,info):
    """The GLB with the scene light and a fog empty added as root nodes (binary chunk unchanged)."""
    n=struct.unpack_from('<I',glb,12)[0];doc=json.loads(glb[20:20+n]);rest=glb[20+n:]
    definition,node,fog_node=gltf_light(record,fog_record,info)
    doc.setdefault('extensions',{})['KHR_lights_punctual']={'lights':[definition]}
    used=doc.setdefault('extensionsUsed',[])
    if 'KHR_lights_punctual' not in used:used.append('KHR_lights_punctual')
    scene=doc['scenes'][doc.get('scene',0)]
    for extra in (node,fog_node):doc['nodes'].append(extra);scene['nodes'].append(len(doc['nodes'])-1)
    text=json.dumps(doc,separators=(',',':')).encode('utf-8');text+=b' '*((-len(text))%4)
    out=struct.pack('<4sII',b'glTF',2,0)+struct.pack('<I4s',len(text),b'JSON')+text+rest
    return out[:8]+struct.pack('<I',len(out))+out[12:]


def read_glb(glb):
    """(light dict or None, fog dict or None) authored in a GLB (any exporter; Blender sun + custom properties)."""
    if len(glb)<20 or glb[:4]!=b'glTF':raise FormatError('Not a GLB file')
    try:glb=units.normalize_metres(glb)   # fog distances of any age of file at the 20 per metre used below (units.py)
    except (ValueError,KeyError,TypeError,IndexError,struct.error):pass   # malformed JSON: refused below
    n=struct.unpack_from('<I',glb,12)[0]
    if glb[16:20]!=b'JSON' or 20+n>len(glb) or n>16<<20:raise FormatError('Invalid GLB JSON chunk')
    doc=json.loads(glb[20:20+n]);lights=doc.get('extensions',{}).get('KHR_lights_punctual',{}).get('lights',[])
    nodes=doc.get('nodes',[]);parents={}
    for i,node in enumerate(nodes):
        for c in node.get('children',[]):parents[c]=i
    def world_rotation(i):
        q=[0.,0.,0.,1.]
        while i is not None:
            r=nodes[i].get('rotation',[0,0,0,1])
            if 'matrix' in nodes[i]:raise FormatError('Light nodes with matrices are not supported; apply transforms in Blender')
            x1,y1,z1,w1=r;x2,y2,z2,w2=q
            q=[w1*x2+x1*w2+y1*z2-z1*y2,w1*y2-x1*z2+y1*w2+z1*x2,w1*z2+x1*y2-y1*x2+z1*w2,w1*w2-x1*x2-y1*y2-z1*z2]
            i=parents.get(i)
        return q
    found=None;fog_out=None;notes=[]
    for i,node in enumerate(nodes):
        ext=node.get('extensions',{}).get('KHR_lights_punctual')
        extras=node.get('extras') if isinstance(node.get('extras'),dict) else {}
        if ext is not None:
            index=ext.get('light')
            if type(index) is not int or not 0<=index<len(lights):raise FormatError('Invalid glTF light reference')
            definition=lights[index]
            if definition.get('type')!='directional':notes.append(f'{node.get("name","light")}: {definition.get("type")} lights are not used by scene lighting (only one directional light)');continue
            if found is not None:notes.append(f'{node.get("name","light")}: extra directional light ignored (the game has one scene light)');continue
            colour=[float(x)*float(definition.get('intensity',1))/BLENDER_LUX for x in definition.get('color',[1,1,1])]
            ambient=extras.get('caelum_ambient')
            if ambient is not None and (not isinstance(ambient,list) or len(ambient)!=3):raise FormatError('caelum_ambient must be three numbers')
            found={'direction':rotate(world_rotation(i),(0.,0.,-1.)),'colour':colour,'ambient':ambient,'name':node.get('name','light')}
        if 'caelum_fog_color' in extras or 'caelum_fog_near' in extras or 'caelum_fog_far' in extras:
            fog_out={k[11:]:extras[k] for k in extras if k.startswith('caelum_fog_') and k[11:] in ('color','near','far','density')}
    return found,fog_out,notes


def plan(report,asset_id,glb,reader):
    """Validated lighting/fog change for the scene's records; mutates nothing."""
    asset=report['assets'][asset_id]
    if asset['kind']!='Scene render/set REL':raise FormatError('Select a scene render REL')
    info=binding_for(report,asset['name'])
    if info is None:raise FormatError('No known light/fog records for this scene')
    files={a['name'].lower():a for a in report['assets'] if a['depth']==0 and a['name'].lower() in FILES}
    def current(name):
        a=files[name.lower()]
        return a,(reader.object(reader.edits[str(a['id'])]) if str(a['id']) in reader.edits else reader.read(a['id'],False))
    found,fog_in,notes=read_glb(glb)
    if found is None and fog_in is None:raise FormatError('The GLB has no directional light and no Caelum fog properties')
    if info.get('lobby') is not None:
        return _plan_lobby(report,asset,info,found,fog_in,notes,reader)
    changes={}
    if found is not None and info['light'] is None:
        old=record_light(info['code_light'])
        if not (same_direction(found['direction'],old['direction']) and same(found['colour'],old['colour'])
                and (found['ambient'] is None or same(found['ambient'],old['ambient']))):
            notes.append(CODE_LIGHT_NOTE)
    elif found is not None:
        a,data=current(LIGHT_FILE);old=light(data,info['light'])
        ambient=found['ambient'] if found['ambient'] is not None else old['ambient']
        if found['ambient'] is None:notes.append('No caelum_ambient custom property on the light: ambient kept')
        changes[a['id']]=(LIGHT_FILE,set_light(data,info['light'],found['direction'],found['colour'],ambient),data)
    if fog_in is not None:
        file,index=info['fog'];a,data=current(file);old=fog(data,index)
        colour=fog_in.get('color',old['colour']);near=fog_in.get('near',old['near']/UNITS_PER_METRE);far=fog_in.get('far',old['far']/UNITS_PER_METRE)
        changes[a['id']]=(file,set_fog(data,index,colour,near*UNITS_PER_METRE,far*UNITS_PER_METRE,fog_in.get('density')),data)
    changes={k:v for k,v in changes.items() if v[1]!=v[2]}
    return {'asset':asset_id,'target':asset['name'],'binding':info,'changes':changes,'notes':notes,
            'light_users':users(light=info['light'],info=info),'fog_users':users(fog=info['fog'],info=info),'snapshots':dict(reader.roots)}


def _plan_lobby(report,asset,info,found,fog_in,notes,reader):
    """A lobby's light and fog: its own entry of caelum_lobby_lights.bin (made from the shared records the first time).
    changes {'lobby': (LOBBY_FILE, new file, old file, asset id or None)}."""
    light_bytes,fog_bytes,own_light,own_fog=scene_records(report,reader,info)
    entries=lobby_entries(report,reader);entry=dict(entries.get(info['lobby']) or {})
    if found is not None:
        old=record_light(light_bytes)
        ambient=found['ambient'] if found['ambient'] is not None else old['ambient']
        if found['ambient'] is None:notes.append('No caelum_ambient custom property on the light: ambient kept')
        new=set_light(light_bytes,0,found['direction'],found['colour'],ambient)
        if new!=light_bytes or own_light:entry['light']=new
    if fog_in is not None:
        old=record_fog(fog_bytes)
        colour=fog_in.get('color',old['colour']);near=fog_in.get('near',old['near']/UNITS_PER_METRE);far=fog_in.get('far',old['far']/UNITS_PER_METRE)
        new=set_record_fog(fog_bytes,colour,near*UNITS_PER_METRE,far*UNITS_PER_METRE,fog_in.get('density'))
        if new!=fog_bytes or own_fog:entry['fog']=new
    if entry.get('light') and not entry.get('fog'):entry['fog']=fog_bytes   # an entry always carries both: what it shows now
    if entry.get('fog') and not entry.get('light'):entry['light']=light_bytes
    entries=dict(entries)
    if entry:entries[info['lobby']]=entry
    a=lobby_asset(report)
    before=reader.object(reader.edits[str(a['id'])]) if a is not None and str(a['id']) in getattr(reader,'edits',{}) else b''
    after=pack_lobby(entries) if entries else b''
    changes={'lobby':(LOBBY_FILE,after,before,a['id'] if a is not None else None)} if after!=before else {}
    return {'asset':asset['id'],'target':asset['name'],'binding':info,'changes':changes,'notes':notes,
            'light_users':[],'fog_users':[],'snapshots':dict(reader.roots)}


def apply_lobby_change(project,change,edits=None):
    """Store a lobby lighting change ('lobby' of plan's changes) with other edits {asset id: bytes} as one Undo step."""
    store_lobby_change(project,change,dict(project.edits) if edits is None else edits)


def store_lobby_change(project,change,changes):
    """Publish the edits {asset id: object digest} with a lobby lighting change ('lobby' of plan's changes) as one Undo
    step, adding caelum_lobby_lights.bin the first time."""
    name,data,before,asset_id=change
    a=lobby_asset(project.report)
    current=project.object(project.edits[str(a['id'])]) if a is not None and str(a['id']) in project.edits else b''
    if current!=before:raise FormatError(LOBBY_FILE+' changed while the lighting import was reviewed; import again')
    parse_lobby(data)
    if a is not None and project.new_file_present(a['id']):
        changes=dict(changes);changes[str(a['id'])]=project.store(data)
        project.change(changes)
    else:
        project.add_files([(LOBBY_FILE,LOBBY_KIND,data)],note='Lobby lighting',start=changes)


def validate(name,data,stock):
    """Project-read check: same size as stock, records parse, and only light/fog record fields may differ."""
    if len(data)!=len(stock):raise FormatError(name+': lighting/fog table size changed')
    if name==LIGHT_FILE:
        for i in range(len(data)//LIGHT_SIZE):
            at=i*LIGHT_SIZE
            if i in SLOT_LIGHT:continue
            if data[at+0x0C:at+0x28]!=stock[at+0x0C:at+0x28] or data[at+0x34:at+0x38]!=stock[at+0x34:at+0x38]:raise FormatError(name+': non-light bytes changed')
        if data[len(data)//LIGHT_SIZE*LIGHT_SIZE:]!=stock[len(stock)//LIGHT_SIZE*LIGHT_SIZE:]:raise FormatError(name+': truncated record changed')
    else:
        for i in range(FOG_RECORDS):
            at=i*FOG_SIZE
            if name==FOG_CARD and i in SLOT_FOG_CARD:continue
            if data[at:at+4]!=stock[at:at+4] or data[at+0x14:at+FOG_SIZE]!=stock[at+0x14:at+FOG_SIZE]:raise FormatError(name+': non-fog bytes changed')
    return data


def apply(project,prepared):
    import copy
    if 'lobby' in prepared['changes']:
        apply_lobby_change(project,prepared['changes']['lobby'])
        return 1
    edits=dict(project.edits)
    for asset_id,(name,data,before) in prepared['changes'].items():
        project.baseline(asset_id)
        current=project.object(project.edits[str(asset_id)]) if str(asset_id) in project.edits else project.baseline(asset_id)
        if current!=before:raise FormatError(name+' changed while the lighting import was reviewed; import again')
        stock=project.baseline(asset_id);validate(name,data,stock)
        if data==stock:edits.pop(str(asset_id),None)
        else:edits[str(asset_id)]=project.store(data)
    state=copy.deepcopy(project.state)
    try:project.change(edits)
    except Exception:project.state=state;raise
    return len(prepared['changes'])
