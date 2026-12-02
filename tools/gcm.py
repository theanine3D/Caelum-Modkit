"""Read files straight out of the PSO_EP3.gcm disc image via its file system table."""
import struct
GCM=None   # the disc image: Disc(path)
class Disc:
    def __init__(self,path=GCM):
        self.f=open(path,'rb')
        self.f.seek(0x424); fo,fs=struct.unpack('>II',self.f.read(8))
        self.f.seek(fo); fst=self.f.read(fs)
        n=struct.unpack_from('>I',fst,8)[0]; st=n*12
        def nm(o): return fst[st+o:fst.index(b'\0',st+o)].decode('latin1')
        self.files={}; stack=[(n,'')]
        for i in range(1,n):
            while stack and i>=stack[-1][0]: stack.pop()
            w0,a,b=struct.unpack_from('>III',fst,i*12)
            name=nm(w0&0xFFFFFF); base=stack[-1][1] if stack else ''
            if w0>>24: stack.append((b,base+name+'/'))
            else: self.files[base+name]=(a,b)
    def read(self,path):
        a,b=self.files[path]; self.f.seek(a); return self.f.read(b)
    def glob(self,prefix,suffix=''):
        return sorted(p for p in self.files if p.startswith(prefix) and p.endswith(suffix))
