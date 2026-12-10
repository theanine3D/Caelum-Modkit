"""Bounded, process-local cache of completed preview meshes owned by the UI.

Consumers must treat meshes as immutable. Edits use content hashes in the key;
source stamps prevent a changed/rebound disc from reusing an old preview.
"""
from collections import OrderedDict
import hashlib
import json
from pathlib import Path
import sys
import threading
from .asset_service import source_stamp, IDENTITY
from .formats import FormatError
from . import native

BUDGET=96*1024*1024
_cache=OrderedDict();_bytes=0;_lock=threading.Lock()
_parsers=hashlib.sha256(b''.join(Path(__file__).with_name(name).read_bytes() for name in
    ('props.py','prop_rig.py','character_motion.py','model_export.py','scene_parts.py','scene_placement.py','scene_collision.py','collision_move.py','preview.py','ninja_reader.py','character_assembly.py','character_catalog.py','formats.py','textures.py'))).digest()


def _plain(value):
    """JSON form of the values an entry can carry besides JSON types: bytes as hex (a quest look's or save file's
    character record, serialized_visual), anything else as its repr."""
    return bytes(value).hex() if isinstance(value,(bytes,bytearray,memoryview)) else repr(value)


def key(report,kind,entry,dependencies=()):
    path=Path(report['source']).resolve()
    helpers=[]
    for name in ('gvm_bridge','character_bridge'):
        helper=native.bridge_path(name)
        helpers.append(source_stamp(helper) if helper.is_file() else None)
    return (str(path),source_stamp(path),tuple(report['identity'][k] for k in IDENTITY),_parsers,tuple(helpers),kind,json.dumps(entry,sort_keys=True,default=_plain),tuple(dependencies))


def size(value,seen=None):
    if seen is None:seen=set()
    if id(value) in seen:return 0
    seen.add(id(value));n=sys.getsizeof(value)
    if isinstance(value,dict):return n+sum(size(k,seen)+size(v,seen) for k,v in value.items())
    if isinstance(value,(list,tuple)):return n+sum(size(v,seen) for v in value)
    if hasattr(value,'tobytes') and hasattr(value,'size') and hasattr(value,'mode'):
        return n+value.width*value.height*len(value.getbands())
    return n


def clear():
    global _bytes
    with _lock:_cache.clear();_bytes=0


def get_or_create(cache_key,build):
    global _bytes
    def unchanged():
        if source_stamp(Path(cache_key[0]))!=cache_key[1]:
            clear();raise FormatError('Source image changed during preview load')
    unchanged()
    with _lock:
        if cache_key in _cache:
            _cache.move_to_end(cache_key);value=_cache[cache_key][0]
        else:value=None
    if value is not None:
        unchanged();return value
    value=build();n=size(value)
    unchanged()
    if isinstance(value,dict):value['_preview_cache_key']=cache_key
    if n<=BUDGET:
        with _lock:
            old=_cache.pop(cache_key,None)
            if old:_bytes-=old[1]
            _cache[cache_key]=(value,n);_bytes+=n
            while _bytes>BUDGET or len(_cache)>32:
                _,old=_cache.popitem(last=False);_bytes-=old[1]
    return value
