"""Greedy Sega PRS encoder for server-generated map indexes/definitions.

Uses an 8191-byte backreference window; output decodes with tools/prs.py and
the original game PRS decoder. No game assets or external dependencies.

compress() uses Caelum Modkit's native encoder (tools/caelum_modkit/scan_codec.cpp,
mk_scan_prs_compress: the same algorithm, the same output bytes) when its helper
library is built, and this Python encoder (compress_python) otherwise.
CAELUM_MODKIT_PYTHON_CODECS=1 forces the Python encoder.
"""


def compress(data):
    try:
        from caelum_modkit.scan_codec import prs_compress
    except ImportError:
        prs_compress = None
    if prs_compress is not None:
        packed = prs_compress(data)
        if packed is not None:
            return packed
    return compress_python(data)


def compress_python(data):
    out=bytearray()
    used=0
    control=0
    def bit(value):
        nonlocal used,control
        if not used:
            control=len(out);out.append(0)
        out[control] |= value << used
        used=(used+1)%8
    heads={}
    previous=[-1]*8192
    pos=0
    while pos<len(data):
        best=distance=0
        if pos+1<len(data):
            candidate=heads.get(data[pos:pos+2],-1)
            for _ in range(128):
                if candidate<0 or pos-candidate>8191:break
                count=0
                maximum=min(256,len(data)-pos)
                while count<maximum and data[candidate+count]==data[pos+count]:count+=1
                gap=pos-candidate
                if count>best and (count>=3 or (count>=2 and gap<=256)):
                    best,distance=count,gap
                    if count==maximum:break
                next_candidate=previous[candidate&8191]
                if next_candidate>=candidate:break
                candidate=next_candidate
        count=best if best>=2 else 1
        if best>=2 and distance<=256 and best<=5:
            bit(0);bit(0);bit((best-2)>>1);bit((best-2)&1)
            out.append(256-distance)
        elif best>=3:
            bit(0);bit(1)
            word=((8192-distance)<<3)|(best-2 if best<=9 else 0)
            out.extend((word&255,word>>8))
            if best>9:out.append(best-1)
        else:
            bit(1);out.append(data[pos])
        for index in range(pos,pos+count):
            if index+1<len(data):
                key=data[index:index+2]
                previous[index&8191]=heads.get(key,-1)
                heads[key]=index
        pos+=count
    bit(0);bit(1);out.extend(b'\0\0')
    return bytes(out)
