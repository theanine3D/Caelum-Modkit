"""PSO V2 stream cipher as implemented in PsoV3.dol (0x8002a6d4 / 0x8002a7e8 / 0x8002a794),
and the encrypted-PRS file container used by .cpt / .pr2 / .pr3 / ws_data*.bin:
  +0 u32 BE unpacked size, +4 u32 BE seed, +8 data XORed with the stream (BE words), then PRS."""
import struct
M=0xFFFFFFFF
class V2:
    def __init__(s,seed):
        W=[0]*56; W[55]=seed&M; k=1; j=seed&M
        for n in range(1,55):
            i=(21*n)%55; W[i]=k; k=(j-k)&M; j=W[i]
        s.W=W
        for _ in range(4): s.mix()
        s.i=55
    def mix(s):
        W=s.W
        for i in range(1,25): W[i]=(W[i]-W[i+31])&M
        for i in range(25,56): W[i]=(W[i]-W[i-24])&M
    def next(s):
        s.i+=1
        if s.i>55: s.mix(); s.i=1
        return s.W[s.i]
    def crypt(s,data):
        b=bytearray(data)+b'\0'*((-len(data))%4)
        for o in range(0,len(b),4):
            struct.pack_into('>I',b,o,struct.unpack_from('>I',b,o)[0]^s.next())
        return bytes(b[:len(data)])
def unpack(buf):
    import prs
    size,seed=struct.unpack_from('>II',buf)
    dec=V2(seed).crypt(buf[8:])
    out,end=prs.decompress(dec)
    return out,size,end,len(dec)
