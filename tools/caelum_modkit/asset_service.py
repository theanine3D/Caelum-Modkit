"""Read-only, thread-owned disc sessions and a byte-bounded shared locator cache.

Only immutable stock bytes are cached. Project object hashes remain authoritative
and edited objects never enter this service. Fresh reads bypass sessions/cache.
"""
from collections import OrderedDict
import hashlib
import os
from pathlib import Path
import threading

from .disc import Disc
from .formats import LIMIT, FormatError, span, prs_decode, bml_decode, pae_payload

IDENTITY = ('disc_id', 'revision', 'fst_sha256', 'header_sha256')


_REAL = {}


def real_path(source):
    """Path(source).resolve(), remembered per source string (the stamp check on every read still sees a changed
    file)."""
    path = _REAL.get(source)
    if path is None:
        path = _REAL[source] = Path(source).resolve()
    return path


def source_stamp(path):
    s=path.stat()
    return (s.st_size,s.st_mtime_ns,s.st_ctime_ns,s.st_dev,s.st_ino)


class _Session:
    def __init__(self,path,stamp):
        self.disc=Disc(path);self.stamp=stamp
        if os.name=='nt' and self.disc.file:
            # Persistent raw handles must not prevent a source from being
            # replaced/deleted. Metadata checks invalidate it on the next read.
            import ctypes as C
            import msvcrt
            kernel=C.WinDLL('kernel32',use_last_error=True)
            kernel.CreateFileW.argtypes=[C.c_wchar_p,C.c_uint32,C.c_uint32,C.c_void_p,C.c_uint32,C.c_uint32,C.c_void_p]
            kernel.CreateFileW.restype=C.c_void_p
            handle=kernel.CreateFileW(str(path),0x80000000,7,None,3,0x80,None)
            if handle==C.c_void_p(-1).value:
                self.disc.close();raise C.WinError(C.get_last_error())
            fd=msvcrt.open_osfhandle(handle,os.O_RDONLY|os.O_BINARY)
            self.disc.file.close();self.disc.file=os.fdopen(fd,'rb')

    def close(self):
        if hasattr(self,'disc'):self.disc.close()

    def __del__(self):
        self.close()


class AssetService:
    def __init__(self,budget=128*1024*1024):
        self.budget=budget;self.bytes=0;self.cache=OrderedDict()
        self.lock=threading.Lock();self.local=threading.local()
        self.hits=self.misses=self.opens=0

    def get(self,key):
        with self.lock:
            value=self.cache.get(key)
            if value is not None:
                self.cache.move_to_end(key);self.hits+=1
            else:self.misses+=1
            return value

    def put(self,key,value):
        if len(value)>self.budget:return
        with self.lock:
            old=self.cache.pop(key,None)
            if old is not None:self.bytes-=len(old)
            self.cache[key]=value;self.bytes+=len(value)
            while self.bytes>self.budget or len(self.cache)>4096:
                _,old=self.cache.popitem(last=False);self.bytes-=len(old)

    def clear(self):
        with self.lock:
            self.cache.clear();self.bytes=0;self.hits=self.misses=0
        self.close_thread()

    def close_thread(self):
        for session in getattr(self.local,'sessions',{}).values():session.close()
        self.local.sessions=OrderedDict()

    def session(self,path,stamp):
        if not hasattr(self.local,'sessions'):self.local.sessions=OrderedDict()
        sessions=self.local.sessions;key=str(path)
        old=sessions.pop(key,None)
        if old and old.stamp!=stamp:
            old.close();old=None
            with self.lock:
                for cached in list(self.cache):
                    if cached[0]==key:self.bytes-=len(self.cache.pop(cached))
        if old is None:
            old=_Session(path,stamp)
            with self.lock:self.opens+=1
        sessions[key]=old
        while len(sessions)>2:sessions.popitem(last=False)[1].close()
        return old.disc

    def resolve(self,report,asset_id,*,limit=LIMIT):
        asset=report['assets'][asset_id];steps=asset['locator']
        path=real_path(report['source']);stamp=source_stamp(path)
        identity=tuple(report['identity'][k] for k in IDENTITY)
        disc=self.session(path,stamp)
        if tuple(disc.identity[k] for k in IDENTITY)!=identity:
            raise FormatError('Source identity changed; rescan before exporting or previewing')
        prefix=(str(path),stamp,identity,limit)
        locator=tuple(tuple(sorted(s.items())) for s in steps)
        final=prefix+('verified',locator,asset['sha256'])
        data=self.get(final)
        if data is None:
            first=steps[0];start=1
            if first['size']>limit:
                if len(steps)<2 or steps[1]['op']!='slice' or steps[1]['size']>limit or steps[1]['offset']+steps[1]['size']>first['size']:
                    raise FormatError("This resource is above the prototype's 64 MiB preview/export limit")
                offset,size=first['offset']+steps[1]['offset'],steps[1]['size'];start=2
            else:offset,size=first['offset'],first['size']
            key=prefix+('prefix',locator[:start])
            data=self.get(key)
            if data is None:
                data=disc.read(offset,size);self.put(key,data)
            for i,step in enumerate(steps[start:],start):
                key=prefix+('prefix',locator[:i+1]);cached=self.get(key)
                if cached is not None:data=cached;continue
                op=step['op']
                if op=='slice':data=span(data,step['offset'],step['size'])
                elif op=='prs':data=prs_decode(data,step['start'])[0]
                elif op=='bml':data=bml_decode(span(data,step['offset'],step['size']),step['expected'])
                elif op=='encrypted_prs':
                    from psocrypt import V2
                    data=prs_decode(V2(int.from_bytes(data[4:8],'big')).crypt(data[8:]))[0]
                elif op=='pae':data=pae_payload(data)
                else:raise FormatError('Unknown locator operation')
                self.put(key,data)
            if hashlib.sha256(data).hexdigest()!=asset['sha256']:
                raise FormatError('Asset bytes changed since inventory; rescan required')
            self.put(final,data)
        if source_stamp(path)!=stamp:
            self.clear()
            raise FormatError('Source image changed during asset read')
        return data


service=AssetService()
