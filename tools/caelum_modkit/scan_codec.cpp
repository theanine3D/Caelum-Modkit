// In-process bounded PRS/V2 acceleration. PRS grammar: port/sys/file.c,
// PSO3_PRS_DecompressCore (0x803167DC). V2: core/pso_v2.h, DOL addresses there.
// The strict measurement pass rejects missing end markers before calling the
// existing core decoder (which alone also accepts an exhausted input).
#include <cstdint>
#include <cstdlib>
#include <cstring>
#include <new>
#include "../../caelum/core/pso_prs.h"
#include "../../caelum/core/pso_v2.h"
#ifdef _WIN32
#define API extern "C" __declspec(dllexport)
#else
#define API extern "C" __attribute__((visibility("default")))
#endif
namespace {
constexpr uint32_t maximum=64u*1024u*1024u;
struct Reader {
    const uint8_t* data; uint32_t size,pos,bits=0,left=0;
    unsigned byte(){if(pos>=size)throw 1;return data[pos++];}
    unsigned bit(){if(!left){bits=byte();left=8;}unsigned b=bits&1;bits>>=1;--left;return b;}
};
}
API unsigned mk_scan_codec_version(){return 2;}  // 2: mk_scan_prs_compress
API void mk_scan_free(void* p){std::free(p);}
// Errors: 1 truncated, 2 bad reference, 3 expansion limit, 4 allocation,
// 5 invalid API arguments. Output belongs to this library until mk_scan_free.
API int mk_scan_prs(const uint8_t* data,uint32_t size,uint32_t start,
                    uint32_t limit,void** output,uint32_t* length,uint32_t* end){
    if(!output || !length || !end)return 5;
    *output=nullptr;*length=0;*end=0;
    if(!data || start>size || limit>maximum)return 5;
    try {
        Reader r{data,size,start};uint32_t count=0;
        for(;;){
            if(r.bit()){if(count>=limit)throw 3;r.byte();++count;continue;}
            uint32_t distance,n;
            if(r.bit()){
                unsigned word=r.byte();word|=r.byte()<<8;
                if(!word)break;
                distance=8192-(word>>3);n=word&7;n=n ? n+2 : r.byte()+1;
            }else{
                unsigned high=r.bit(),low=r.bit();n=(high<<1|low)+2;
                distance=256-r.byte();
            }
            if(distance>count)throw 2;
            if(n>limit-count)throw 3;
            count+=n;
        }
        void* p=std::malloc(count ? count : 1);if(!p)return 4;
        uint32_t used=0;
        int decoded=pso_prs_decompress(data+start,size-start,static_cast<uint8_t*>(p),count,&used);
        if(decoded!=int(count) || used!=r.pos-start){std::free(p);return 5;}
        *output=p;*length=count;*end=r.pos;return 0;
    }catch(int error){return error;}catch(...){return 4;}
}
API int mk_scan_v2(const uint8_t* data,uint32_t size,uint32_t seed,void** output){
    if(!output)return 5;
    *output=nullptr;if(!data || size>maximum)return 5;
    uint32_t padded=(size+3u)&~3u;
    auto* p=static_cast<uint8_t*>(std::calloc(padded ? padded : 1,1));if(!p)return 4;
    std::memcpy(p,data,size);PsoV2 state;pso_v2_init(&state,seed);
    pso_v2_crypt_inplace(&state,p,padded);*output=p;return 0;
}
// PRS encoder, byte for byte tools/prs_encode.py compress (greedy, 8191-byte
// window, 2-byte hash chains of at most 128 candidates): the same output as the
// Python reference, which tools/check_modkit_prs_native.py compares. Grammar as
// mk_scan_prs above. Output belongs to this library until mk_scan_free.
API int mk_scan_prs_compress(const uint8_t* data,uint32_t size,void** output,uint32_t* length){
    if(!output || !length)return 5;
    *output=nullptr;*length=0;
    if((!data && size) || size>maximum)return 5;
    // Worst case: 9 bits per literal plus the end marker and control bytes.
    uint64_t bound=uint64_t(size)+size/8u+8u;
    auto* out=static_cast<uint8_t*>(std::malloc(bound));if(!out)return 4;
    // Chain heads per 2-byte key, then the 8192-entry previous-position ring.
    auto* heads=static_cast<int32_t*>(std::malloc((65536+8192)*sizeof(int32_t)));
    if(!heads){std::free(out);return 4;}
    int32_t* previous=heads+65536;
    for(int i=0;i<65536+8192;++i)heads[i]=-1;
    uint64_t n=0,control=0;unsigned used=0;
    auto bit=[&](unsigned value){
        if(!used){control=n;out[n++]=0;}
        out[control]|=uint8_t(value<<used);used=(used+1)&7;
    };
    auto key=[&](uint32_t i){return unsigned(data[i])<<8|data[i+1];};
    uint32_t pos=0;
    while(pos<size){
        uint32_t best=0,distance=0;
        if(pos+1<size){
            int32_t candidate=heads[key(pos)];
            uint32_t most=size-pos<256u ? size-pos : 256u;
            for(int step=0;step<128;++step){
                if(candidate<0 || pos-uint32_t(candidate)>8191u)break;
                uint32_t count=0;
                while(count<most && data[candidate+count]==data[pos+count])++count;
                uint32_t gap=pos-uint32_t(candidate);
                if(count>best && (count>=3 || (count>=2 && gap<=256))){
                    best=count;distance=gap;
                    if(count==most)break;
                }
                int32_t next=previous[candidate&8191];
                if(next>=candidate)break;
                candidate=next;
            }
        }
        uint32_t count=best>=2 ? best : 1;
        if(best>=2 && distance<=256 && best<=5){
            bit(0);bit(0);bit((best-2)>>1);bit((best-2)&1);
            out[n++]=uint8_t(256-distance);
        }else if(best>=3){
            bit(0);bit(1);
            unsigned word=((8192-distance)<<3)|(best<=9 ? best-2 : 0);
            out[n++]=uint8_t(word);out[n++]=uint8_t(word>>8);
            if(best>9)out[n++]=uint8_t(best-1);
        }else{
            bit(1);out[n++]=data[pos];
        }
        for(uint32_t i=pos;i<pos+count;++i){
            if(i+1<size){unsigned k=key(i);previous[i&8191]=heads[k];heads[k]=int32_t(i);}
        }
        pos+=count;
    }
    bit(0);bit(1);out[n++]=0;out[n++]=0;
    std::free(heads);
    *output=out;*length=uint32_t(n);return 0;
}
