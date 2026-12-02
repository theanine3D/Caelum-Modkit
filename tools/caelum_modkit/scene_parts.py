"""Source-owned fmt2 scene sections/instances, from the ported scene drawers.

Layout/filter/indirection: TScene_DrawMapSections 8011DD08 (battle1.c),
DrawStaticModels 8011D980 / DrawAnimatedModels 8011D6BC (fieldobj.c).
Geometry/matrix evaluation remains in the established ninja_reader.
"""
import hashlib
import math
import struct
import os
import tempfile
from collections import Counter,defaultdict

from .formats import FormatError
from . import model_export as models, ninja_reader as ninja


def validate_corners(corners):
    if any(not math.isfinite(v) for corner in corners for attribute in corner if attribute is not None for v in attribute):
        raise FormatError("Nonfinite scene geometry cannot be previewed or exported")


def atomic_bytes(path,data):
    from pathlib import Path
    path=Path(path)
    fd,temporary=tempfile.mkstemp(prefix=path.name+'.',suffix='.tmp',dir=path.parent)
    try:
        with os.fdopen(fd,'wb') as stream:
            stream.write(data);stream.flush();os.fsync(stream.fileno())
        os.replace(temporary,path)
    finally:
        if os.path.exists(temporary):os.unlink(temporary)


def inspect(data, source):
    header = ninja.scene_header(data)
    if header is None:
        raise FormatError("Select a supported fmt1 / fmt2 scene render REL")
    def span(offset, size):
        if offset < 0 or size < 0 or offset+size > len(data)-0x20:
            raise FormatError("Scene record points outside the REL data")
    span(header,0x18)
    count = struct.unpack_from('>h',data,header+8)[0]
    if not 0 <= count <= 4096:
        raise FormatError("Invalid scene section count")
    table = ninja.u32(data,header+0x10);span(table,count*0x34)
    sections, instances = [], []
    for index in range(count):
        offset = table+index*0x34;flags=ninja.u32(data,offset+0x30)
        position=struct.unpack_from('>3f',data,offset+4)
        angles=struct.unpack_from('>3i',data,offset+0x10)
        if not all(math.isfinite(v) for v in position):
            raise FormatError("Nonfinite scene section position")
        matrix=ninja.identity() if flags&0x80000 else ninja.mul(ninja.rotation_xyz(*angles,True),ninja.translation(*position))
        section={'id':f'section_{index:04d}','index':index,'offset':offset,'flags':flags,
                 'position':position,'angles':angles,'matrix':matrix,'parts':[]}
        sections.append(section)
        for kind, pointer_at, count_at, stride, flag_at in (('static',0x20,0x28,0x10,0xc),('animated',0x24,0x2c,0x20,0x1c)):
            pointer=ninja.u32(data,offset+pointer_at)
            n=struct.unpack_from('>i',data,offset+count_at)[0]
            if n<0 or n>65536 or len(instances)+n>100000:
                raise FormatError("Scene instance count exceeds limits")
            span(pointer,n*stride) # Lists at file offset zero are valid.
            for ordinal in range(n):
                entry=pointer+ordinal*stride;ef=ninja.u32(data,entry+flag_at)
                reference=ninja.u32(data,entry);obj=reference
                if reference and ef&0x200:
                    span(reference,4);obj=ninja.u32(data,reference)
                if obj:span(obj,0x34)
                motion=ninja.u32(data,entry+4) if kind=='animated' else None
                reason='No object' if not obj else 'No motion' if kind=='animated' and not motion else ''
                # sub-scene 0: flag 0x80000 selects an untransformed, unfiltered list.
                if not reason and not flags&0x80000 and flags&0x100000 and not ef&0x10000:
                    reason='Section flag filter'
                part={'id':f'{section["id"]}_{kind}_{ordinal:04d}','section':index,'kind':kind,
                      'ordinal':ordinal,'offset':entry,'reference':reference,'object':obj,
                      'motion':motion,'flags':ef,'pass':int(bool(ef&0x100)),'reason':reason}
                section['parts'].append(part);instances.append(part)
    uses=Counter(part['object'] for part in instances if part['object'])
    # Reject cyclic/broken object trees before entering the geometry walker.
    done=set()
    for root in uses:
        active=set();stack=[(root,False,0)]
        while stack:
            node,leaving,depth=stack.pop()
            if leaving:active.remove(node);done.add(node);continue
            if node in active:raise FormatError("Cyclic scene object tree")
            if node in done:continue
            if depth>256 or len(done)+len(active)>100000:
                raise FormatError("Scene object tree exceeds limits")
            span(node,0x34);flags=ninja.u32(data,node)
            if flags&0x400:span(node,0x38)
            active.add(node);stack.append((node,True,depth))
            sibling=ninja.u32(data,node+0x30);child=ninja.u32(data,node+0x2c)
            if sibling:stack.append((sibling,False,depth+1))
            if child and not flags&0x10:stack.append((child,False,depth+1))
    for part in instances:part['shared_users']=uses[part['object']] if part['object'] else 0
    return {'schema':1,'source':source,'sha256':hashlib.sha256(data).hexdigest(),
            'header':header,'sections':sections,'instances':instances,
            'scope':'Base render REL; all sections, sub-scene 0. Animated entries use rest pose. Quest-spawned props, collision and runtime effects are not assembled.'}


TICKS_PER_SECOND=30.0   # the game's simulation rate: scene motions advance once per game tick


def entry_motion(data,part):
    """The native motion of an 'animated' scene entry as glTF-ready samples, or (None, reason).

    The game (PSO3_TScene_AdvanceTextureAnimations 0x8011C550): once per tick each animated entry's frame (+0x0C) grows
    by its speed (+0x10) and restarts at 0 after the motion's last frame; PSO3_TScene_DrawAnimatedModels 0x8011D6BC
    draws the object with Nj_DrawMotion at that frame. Keys (ported Ninja motion, render/ninja.c): one row per animated
    node, positions / scales {u32 frame, f32 x, y, z}, angles {u32 frame, s32 x, y, z} (Nj_InterpAngle3 0x80385440,
    linear the short way round), a track without keys keeps the node's own value. Only single-node objects are
    exported (the export bakes an object's whole tree into one mesh); returns
    ({'rest': local matrix, 'frames', 'speed', 'samples': [(seconds, translation, quaternion xyzw, scale)]}, '')."""
    from . import character_motion as cm
    obj,motion=part.get('object'),part.get('motion')
    if part.get('kind')!='animated' or not obj or not motion or part.get('reason'):return None,'not an animated entry'
    flags=ninja.u32(data,obj);child,sibling=ninja.u32(data,obj+0x2c),ninja.u32(data,obj+0x30)
    if sibling or (child and not flags&0x10):return None,'object with several nodes (not exported yet)'
    if flags&0x440:return None,'node does not take motion values'
    if motion+12>len(data):return None,'motion outside the file'
    mdata,frames,kind,elements=struct.unpack_from('>IIHH',data,motion)
    if kind&~7 or not kind&7:return None,f'motion type 0x{kind:X} not supported'
    count=bin(kind).count('1');mode=(elements&0xC0)>>6
    if (elements&0xFF3F)!=count or not 2<=frames<=100000 or mdata+8*count>len(data):return None,'invalid motion header'
    speed=struct.unpack_from('>f',data,part['offset']+0x10)[0]
    if not math.isfinite(speed) or speed<=0:return None,'entry does not advance'
    pointers=struct.unpack_from(f'>{count}I',data,mdata);counts=struct.unpack_from(f'>{count}I',data,mdata+4*count)
    tracks={};k=0
    for bit,name in ((1,'pos'),(2,'ang'),(4,'scl')):
        if not kind&bit:continue
        at,n=pointers[k],counts[k];k+=1
        if n>65536 or (n and (not at or at+16*n>len(data))):return None,'invalid key list'
        fmt='>I3i' if name=='ang' else '>I3f'
        keys=[struct.unpack_from(fmt,data,at+16*i) for i in range(n)]
        tracks[name]=[(key[0],tuple(key[1:])) for key in keys]
    if not any(tracks.values()):return None,'motion has no keys'
    pos=struct.unpack_from('>3f',data,obj+8);ang=struct.unpack_from('>3i',data,obj+0x14);scl=struct.unpack_from('>3f',data,obj+0x20)
    def local(p,a,s,static=False):
        """scale * rotation * translation. The static draw (walk_object, the baked mesh) skips each by node flag
        1 / 2 / 4; the motion draw (node_apply 0x8038611C) always applies all three."""
        rot=ninja.identity() if static and flags&2 else ninja.rotation_xyz(*a,flags&0x20)
        sc=ninja.identity() if static and flags&4 else [[s[0],0,0,0],[0,s[1],0,0],[0,0,s[2],0],[0,0,0,1]]
        tr=ninja.identity() if static and flags&1 else ninja.translation(*p)
        return ninja.mul(ninja.mul(sc,rot),tr),rot
    samples=[];previous=None
    for frame in range(frames+1):   # frame `frames` = the loop back to 0 (angles continue the short way round)
        p=cm.vector(tracks['pos'],frame,mode) if tracks.get('pos') else pos
        a=cm.angles(tracks['ang'],frame) if tracks.get('ang') else ang
        s=cm.vector(tracks['scl'],frame,mode) if tracks.get('scl') else scl
        _,rot=local(p,a,s);q=cm.quaternion_of(rot)
        if previous is not None and sum(x*y for x,y in zip(q,previous))<0:q=tuple(-x for x in q)
        previous=q
        samples.append((frame/(speed*TICKS_PER_SECOND),tuple(p),q,tuple(s)))
    rest,_=local(pos,ang,scl,static=True)
    return {'rest':rest,'frames':frames,'speed':speed,'samples':samples},''


def _motion_rows(data,motion,rows_needed):
    """(frames, mode, [per animated node {'pos','ang','scl': [(frame, values)]}]) of a scene motion, or (None, reason)."""
    if motion+12>len(data):return None,'motion outside the file'
    mdata,frames,kind,elements=struct.unpack_from('>IIHH',data,motion)
    if kind&~7 or not kind&7:return None,f'motion type 0x{kind:X} not supported'
    count=bin(kind).count('1');mode=(elements&0xC0)>>6
    if (elements&0xFF3F)!=count or not 2<=frames<=100000 or mdata+8*count*rows_needed>len(data):return None,'invalid motion header'
    rows=[]
    for r in range(rows_needed):
        at=mdata+8*count*r
        pointers=struct.unpack_from(f'>{count}I',data,at);counts=struct.unpack_from(f'>{count}I',data,at+4*count)
        tracks={};k=0
        for bit,name in ((1,'pos'),(2,'ang'),(4,'scl')):
            if not kind&bit:continue
            p,n=pointers[k],counts[k];k+=1
            if n>65536 or (n and (not p or p+16*n>len(data))):return None,'invalid key list'
            fmt='>I3i' if name=='ang' else '>I3f'
            tracks[name]=[(key[0],tuple(key[1:])) for key in (struct.unpack_from(fmt,data,p+16*i) for i in range(n))]
        rows.append(tracks)
    return (frames,mode,rows),''


class _Tracker:
    """walk_object's `source` hook, only to learn which node draws each model."""
    node=None
    def protect(self,*a):pass
    def bounds(self,*a):pass
    def fail(self,*a):pass


def entry_rig(data,part):
    """A multi-node animated entry as a glTF skin: (rig, '') or (None, reason).

    The export keeps the object's baked rest mesh (the import compares it unchanged); each vertex is bound to the Ninja
    node that draws it. Joints = the object's nodes in draw-tree order (walk_object): rest = the static draw's local
    matrix (node flags 1/2/4 skip translate/rotate/scale), bind = its static world. Animation: Nj_DrawMotion's
    per-node transform (Nj_Motion_NodeTransform 0x803861A8 + node_apply 0x8038611C): one motion row per node without
    flag 0x40 in tree order; a track without keys keeps the node's own value; translate, rotate, scale always."""
    from . import character_motion as cm
    obj=part.get('object')
    if part.get('kind')!='animated' or not obj or not part.get('motion') or part.get('reason'):return None,'not an animated entry'
    speed=struct.unpack_from('>f',data,part['offset']+0x10)[0]
    if not math.isfinite(speed) or speed<=0:return None,'entry does not advance'
    joints=[]
    def walk(node,parent_index,parent_world,depth=0):
        while node:
            if depth>64 or len(joints)>=256:raise FormatError('Object tree too deep')
            flags=ninja.u32(data,node)
            if flags&0x1C00:raise _Unsupported('node uses a saved or quaternion rotation')
            pos=struct.unpack_from('>3f',data,node+8);ang=struct.unpack_from('>3i',data,node+0x14);scl=struct.unpack_from('>3f',data,node+0x20)
            rest=ninja.identity()
            if flags&7!=7:
                if not flags&4:rest=ninja.mul(rest,[[scl[0],0,0,0],[0,scl[1],0,0],[0,0,scl[2],0],[0,0,0,1]])
                if not flags&2:rest=ninja.mul(rest,ninja.rotation_xyz(*ang,flags&0x20))
                if not flags&1:rest=ninja.mul(rest,ninja.translation(*pos))
            world=ninja.mul(rest,parent_world)
            index=len(joints)
            joints.append({'offset':node,'parent':parent_index,'flags':flags,'rest':rest,'world':world,'own':(pos,ang,scl)})
            child=ninja.u32(data,node+0x2c)
            if child and not flags&0x10:walk(child,index,world,depth+1)
            node=ninja.u32(data,node+0x30);depth+=1
    try:walk(obj,None,ninja.identity())
    except _Unsupported as error:return None,str(error)
    animated=[j for j in joints if not j['flags']&0x40]
    found,why=_motion_rows(data,part['motion'],len(animated))
    if found is None:return None,why
    frames,mode,rows=found
    for j,row in zip(animated,rows):j['row']=row
    # Which node draws each vertex: replay the static draw with a tracker (same order and matrices as the export).
    by_node={j['offset']:i for i,j in enumerate(joints)}
    # A node drawn at (almost) zero size at rest (e.g. map_lobby_NN's growing piece, Y scale 1e-5) cannot be a bind
    # pose: inverting it loses its shape (Blender re-exports it 2.5 units off). Its vertices follow the nearest
    # ancestor of normal size instead; the node keeps its animation in the file.
    def collapsed(i):return min(math.sqrt(sum(v*v for v in joints[i]['world'][r][:3])) for r in range(3))<1e-3
    def holder(i):
        while i is not None and collapsed(i):i=joints[i]['parent']
        return i
    rebound=sorted({i for i in range(len(joints)) if collapsed(i)})
    if any(holder(i) is None for i in rebound):return None,'object rests at zero size'
    owner={};tracker=_Tracker();gx=ninja.GXState(None)
    def draw(model,m):
        index=holder(by_node.get(tracker.node))
        def add(texture,corners):
            for c in corners:
                if c is not None:owner.setdefault(tuple(round(float(v),3) for v in c[0]),index)
        ninja.read_gx_model(data,model,m,gx,add)
    ninja.walk_object(data,obj,ninja.identity(),draw,source=tracker)
    samples=[];previous=[None]*len(joints)
    for frame in range(frames+1):
        pose=[]
        for i,j in enumerate(joints):
            pos,ang,scl=j['own'];row=j.get('row') or {}
            if row.get('pos'):pos=cm.vector(row['pos'],frame,mode)
            if row.get('ang'):ang=cm.angles(row['ang'],frame)
            if row.get('scl'):scl=cm.vector(row['scl'],frame,mode)
            q=cm.quaternion_of(ninja.rotation_xyz(*ang,j['flags']&0x20))
            if previous[i] is not None and sum(x*y for x,y in zip(q,previous[i]))<0:q=tuple(-x for x in q)
            previous[i]=q
            pose.append((tuple(pos),q,tuple(scl)))
        samples.append((frame/(speed*TICKS_PER_SECOND),pose))
    return {'joints':[{k:j[k] for k in ('parent','rest','world')} for j in joints],'owner':owner,'rebound':rebound,
            'frames':frames,'speed':speed,'samples':samples},''


class _Unsupported(Exception):
    pass


class Scene:
    """Immutable source snapshot. Geometry work is called only on a worker."""
    def __init__(self,data,source,banks=(),positional=False,provenance=None,collision=None,tam=None,lighting=None):
        self.data=data;self.catalog=inspect(data,source)
        self.banks=banks;self.positional=positional;self.provenance=provenance or {}
        self.surface_data=None
        self.collision_source=collision;self._collision=None
        self.tam=tam   # <stage>.tam bytes: texture animation shown on export (animations())
        self.lighting=lighting   # (light record, fog record, binding) from scene_lighting, added to exports

    def collision(self):
        if self.collision_source is None:raise FormatError('No native collision companion is available for this scene')
        if self._collision is None:
            from .scene_collision import Collision
            c=self.collision_source;layer=Collision(c['read'](),c['name'])
            if layer.sha256!=c['sha256']:raise FormatError('Collision companion changed since the scene was opened')
            self._collision=layer
        return self._collision

    def selected(self,part_id=None,pass_mode=0):
        if pass_mode not in (0,1):raise FormatError("Invalid scene draw pass")
        if part_id is not None:
            section=next((s for s in self.catalog['sections'] if s['id']==part_id),None)
            if section is not None:
                return [p for p in section['parts'] if not p['reason'] and p['pass']==pass_mode]
            found=[p for p in self.catalog['instances'] if p['id']==part_id]
            if not found:raise FormatError("Unknown scene instance")
            if not found[0]['object']:raise FormatError("This scene entry has no object")
            return found
        return [p for p in self.catalog['instances'] if not p['reason'] and p['pass']==pass_mode]

    def groups(self,part_id=None,pass_mode=0):
        # See 8011DF64/8022940C: scene culling is external draw context, not a
        # uniform winding convention stored in the REL. Mixed-facing lobby
        # NPCs need the same two-sided view as our exported scene materials.
        groups=models.Groups(cull=False)
        faces=0
        def add(texture,corners):
            nonlocal faces
            validate_corners(corners)
            faces+=1
            if faces>500000:raise FormatError("Scene preview exceeds 500,000 triangles")
            groups.add(texture,corners)
        for part in self.selected(part_id,pass_mode):
            section=self.catalog['sections'][part['section']]
            ninja.read_object(self.data,part['object'],section['matrix'],add,'gx')
        return groups

    def preview(self,part_id=None,pass_mode=0,layer='Render'):
        if layer not in ('Render','Collision'):raise FormatError('Unknown scene preview layer')
        if layer=='Collision':return self.collision().preview()
        groups,images,info=models.textured(self.data,self.banks,self.positional,self.groups(part_id,pass_mode))
        mesh=models.preview_mesh(groups,images)
        mesh['_scene_missing']=info['missing']
        return mesh

    def animations(self):
        """{part id: Blender-facing settings} for entries with texture animation (flags 0x20 scroll / 0x40
        flipbook), resolved through the stage TAM exactly as 8011E714 binds them at load (tam.py)."""
        if not self.tam:return {}
        from . import tam as tam_format
        from .scene_replacement import GAME_FPS
        try:
            table=tam_format.parse(self.tam)
        except FormatError:
            # Episode I&II Scene/map_aboss01.tam is little-endian; the game's readers (8011E4A0 / 8011E3E0) read it
            # big-endian, find no section of their type and animate nothing, so neither does the export.
            return {}
        scroll={r[0]:r for r in table.scroll};sequences={q[0]:q for q in table.sequences}
        out={}
        for part in self.catalog['instances']:
            if not part['object'] or not part['flags']&0x60:continue
            info={};record_at=4 if part['kind']=='static' else 0x14
            if part['flags']&0x20:
                record=ninja.u32(self.data,part['offset']+record_at)
                if record+2<=len(self.data) and ninja.u16(self.data,record) in scroll:
                    r=scroll[ninja.u16(self.data,record)]
                    info.update(caelum_uv_scroll=[round(r[4]*GAME_FPS/256,6),round(r[5]*GAME_FPS/256,6)],caelum_uv_scroll_texture=r[1])
            if part['flags']&0x40:
                record=ninja.u32(self.data,part['offset']+(8 if part['kind']=='static' else 0x18))
                if record+2<=len(self.data) and ninja.u16(self.data,record) in sequences:
                    q=sequences[ninja.u16(self.data,record)]
                    info.update(caelum_flipbook_textures=[f[0] for f in q[1]],caelum_flipbook_durations=[f[1] for f in q[1]])
            if info:out[part['id']]=info
        return out

    def export(self,part_id=None,pass_mode=0,surface=False,positions=False,normals=False):
        parts=self.selected(part_id,pass_mode)
        surface=surface or positions or normals
        traced=None
        if surface:
            from .scene_surface import source_vertices
            if self.surface_data is None:self.surface_data=source_vertices(self.data,self.catalog['source'])
            traced,_=self.surface_data
        # Unique object roots become shared glTF meshes; sections retain matrices.
        by_object={};assembly=[];all_groups=models.Groups();triangles=0;animations=self.animations()
        by_section=defaultdict(list)
        for part in parts:by_section[part['section']].append(part)
        for section in self.catalog['sections']:
            included=by_section[section['index']]
            if not included:continue
            item={'id':section['id'],'matrix':section['matrix'],
                  'extras':{k:v for k,v in section.items() if k not in ('matrix','parts')},'parts':[]}
            for part in included:
                obj=part['object']
                if obj not in by_object:
                    groups=models.Groups()
                    def add(texture,corners):
                        nonlocal triangles
                        validate_corners(tuple(c[:4] for c in corners))
                        # Normal-driven native materials can have no UV array.
                        # A zero editor UV layer keeps Blender from exporting
                        # their texture reference with invalid texCoord=-1.
                        # No native UV storage is added by the importer.
                        if normals:corners=tuple((c[0],c[1],c[2] if c[2] is not None else (0.,0.),*c[3:]) for c in corners)
                        triangles+=1
                        if triangles>500000:raise FormatError("Scene export exceeds 500,000 unique triangles")
                        groups.add(texture,corners);all_groups.add(texture,corners)
                    if traced is None:ninja.read_object(self.data,obj,ninja.identity(),add,'gx')
                    else:
                        for texture,corners in traced.get(obj,()):
                            add(texture,corners)
                    by_object[obj]=groups
                entry={'id':part['id'],'key':obj,'groups':by_object[obj],'extras':{**part,**animations.get(part['id'],{})}}
                if part['kind']=='animated' and not part['reason']:
                    motion,why=entry_motion(self.data,part);rig=None
                    if motion is None and why.startswith('object with several nodes'):
                        rig,why=entry_rig(self.data,part)
                    note='The game\'s own motion, shown as an animation. Importing reads the object at its rest pose; animation edits are not imported.'
                    if motion:
                        entry['motion']=motion
                        entry['extras']['caelum_motion']={'frames':motion['frames'],'speed':motion['speed'],'note':note}
                    elif rig:
                        entry['rig']=rig;by_object[obj].joint_owner=rig['owner']
                        entry['extras']['caelum_motion']={'frames':rig['frames'],'speed':rig['speed'],'rig':True,
                                                          'nodes':len(rig['joints']),'note':note}
                        if rig['rebound']:
                            entry['extras']['caelum_motion']['still_nodes']=rig['rebound']
                            entry['extras']['caelum_motion']['still_note']=('These parts start at zero size in the game, so in '
                                'Blender they stay with their parent part instead of growing.')
                    else:entry['extras']['caelum_motion']={'exported':False,'reason':why}
                item['parts'].append(entry)
            assembly.append(item)
        _,images,info=models.textured(self.data,self.banks,self.positional,all_groups)
        provenance={'caelum_scene':{'texture_sources':[{'name':label,'sha256':hashlib.sha256(bank).hexdigest()} for label,bank in self.banks],
                    **self.provenance,'schema':1,'source':self.catalog['source'],'sha256':self.catalog['sha256'],
                    'scope':self.catalog['scope'],'pass':pass_mode,'instances':[p['id'] for p in parts]}}
        if surface:provenance['caelum_scene']['surface_schema']=1
        if positions:provenance['caelum_scene']['position_schema']=1
        if normals:provenance['caelum_scene']['normal_schema']=1
        # Materials (one per texture) carry the animation of the selected parts that use that texture first.
        material_extras={}
        for part in parts:
            anim=animations.get(part['id'])
            if not anim:continue
            if 'caelum_uv_scroll' in anim:
                entry=material_extras.setdefault(anim['caelum_uv_scroll_texture'],{})
                if entry.get('caelum_uv_scroll',anim['caelum_uv_scroll'])!=anim['caelum_uv_scroll']:entry['caelum_uv_scroll_conflict']=True
                entry['caelum_uv_scroll']=anim['caelum_uv_scroll']
            if 'caelum_flipbook_textures' in anim:
                material_extras.setdefault(anim['caelum_flipbook_textures'][0],{}).update(
                    caelum_flipbook_textures=anim['caelum_flipbook_textures'],caelum_flipbook_durations=anim['caelum_flipbook_durations'])
        glb=models.write_glb(all_groups,images,self.catalog['source'],assembly,provenance,material_extras)
        if self.lighting:
            from .scene_lighting import add_to_glb
            glb=add_to_glb(glb,*self.lighting)
        mesh_triangles={obj:sum(len(g['indices'])//3 for g in groups.by_texture.values()) for obj,groups in by_object.items()}
        info.update(instances=len(parts),unique_objects=len(by_object),sections=len(assembly),
                    triangles=sum(mesh_triangles[p['object']] for p in parts))
        return glb,info


def load_scene(report,asset,project=None):
    """The Scene a Scenes-tab export or Scene Parts window works on: the current project version of the
    render REL and its position-bound GVM, provenance for re-import, the collision companion, the stage
    texture animation (.tam) and the scene's light/fog records (scene_lighting)."""
    from .scene_import import Reader
    from .scene_collision import companion
    from .tam import companion as tam_companion
    from . import scene_lighting
    reader=Reader(report,project)
    banks,positional=models.candidate_banks(report['assets'],asset)
    collision=companion(report['assets'],asset)
    collision_source=({'name':collision['name'],'sha256':reader.edits.get(str(collision['id'])) or collision['sha256'],
                       'read':lambda:reader.read(collision['id'])} if collision is not None else None)
    data=reader.read(asset['id'])
    sources=[(b['name'],reader.read(b['id'])) for b in banks]
    provenance={'disc_identity':report['identity'],'locator':asset['locator'],
                'texture_sources':[{'name':b['name'],'sha256':reader.edits.get(str(b['id'])) or b['sha256']} for b in banks]}
    animation=tam_companion(report['assets'],asset);lighting=None;info=scene_lighting.binding_for(report,asset['name'])
    if info:
        files={a['name'].lower():a for a in report['assets'] if a['depth']==0 and a['name'].lower() in scene_lighting.FILES}
        if scene_lighting.LIGHT_FILE in files and info['fog'][0] in files:
            light_bytes,fog_bytes,_,_=scene_lighting.scene_records(report,reader,info)   # a lobby's own records when it has them
            lighting=(scene_lighting.record_light(light_bytes),scene_lighting.record_fog(fog_bytes),info)
    return Scene(data,asset['name'],sources,positional,provenance,collision_source,
                 reader.read(animation['id']) if animation else None,lighting)
