"""Sega PRS decompression (LZ77 variant used across PSO / Sonic titles).
Control bits are consumed LSB-first from control bytes interleaved with data:
  1          -> literal byte
  0 0 b b    -> short copy: len = bb+2, offset = byte - 0x100
  0 1        -> long copy: 16-bit LE word w; offset = (w >> 3) - 0x2000;
                len = (w & 7) + 2, or if (w & 7) == 0 -> next byte + 1;  w == 0 -> end
"""
def decompress(src, start=0):
    out=bytearray(); i=start; bits=0; nb=0
    def bit():
        nonlocal bits,nb,i
        if nb==0:
            bits=src[i]; i+=1; nb=8
        b=bits&1; bits>>=1; nb-=1
        return b
    while True:
        if bit():
            out.append(src[i]); i+=1; continue
        if bit():
            w=src[i]|(src[i+1]<<8); i+=2
            if w==0: break
            off=(w>>3)-0x2000
            ln=w&7
            if ln==0: ln=src[i]+1; i+=1
            else: ln+=2
        else:
            ln=((bit()<<1)|bit())+2
            off=src[i]-0x100; i+=1
        for _ in range(ln): out.append(out[off])
    return bytes(out), i
