// Standalone, bounds-checked GVM/GX codec. RGBA bytes are straight alpha.
// Chunk/header layout follows this project's Ninja texture loader. Pixel
// expansion follows GX bit replication and CMPR's hardware 5:3 interpolation.
#pragma once
#include <cstdint>
#include <cstring>
#include <stdexcept>
#include <string>
#include <vector>

namespace gvm {
using Bytes = std::vector<uint8_t>;
struct Image {
    unsigned w=0,h=0,format=6;
    std::string name;
    Bytes rgba;
};
inline uint16_t be16(const uint8_t* p){return uint16_t((p[0]<<8)|p[1]);}
inline uint32_t le32(const uint8_t* p){return uint32_t(p[0])|(uint32_t(p[1])<<8)|(uint32_t(p[2])<<16)|(uint32_t(p[3])<<24);}
inline void put16(Bytes& b,size_t p,unsigned n){b[p]=uint8_t(n>>8);b[p+1]=uint8_t(n);}
inline void put32le(Bytes& b,size_t p,uint32_t n){for(unsigned i=0;i<4;i++)b[p+i]=uint8_t(n>>(8*i));}
inline void put32be(Bytes& b,size_t p,uint32_t n){for(unsigned i=0;i<4;i++)b[p+i]=uint8_t(n>>(24-8*i));}
inline void require(bool ok,const char* error){if(!ok)throw std::runtime_error(error);}
inline void dimensions(unsigned w,unsigned h){require(w && h && w<=1024 && h<=1024,"Texture dimensions must be between 1 and 1024 pixels per axis.");}
inline unsigned expand(unsigned v,unsigned n){return n==3 ? (v<<5)|(v<<2)|(v>>1) : n==4 ? v*17 : n==5 ? (v<<3)|(v>>2) : (v<<2)|(v>>4);}
struct Color{unsigned r,g,b,a;};
inline Color rgb565(unsigned v){return {expand(v>>11,5),expand((v>>5)&63,6),expand(v&31,5),255};}
inline Color rgb5a3(unsigned v){
    if(v&0x8000)return {expand((v>>10)&31,5),expand((v>>5)&31,5),expand(v&31,5),255};
    return {expand((v>>8)&15,4),expand((v>>4)&15,4),expand(v&15,4),expand((v>>12)&7,3)};
}
inline const char* format_name(unsigned f){
    switch(f){case 0:return "I4";case 1:return "I8";case 2:return "IA4";case 3:return "IA8";
    case 4:return "RGB565";case 5:return "RGB5A3";case 6:return "RGBA8";case 8:return "C4";
    case 9:return "C8";case 10:return "C14X2";case 14:return "CMPR";default:return "Unknown";}
}
inline Image decode(const uint8_t* data,size_t size,unsigned f,unsigned flags,unsigned w,unsigned h){
    dimensions(w,h);
    unsigned bw=4,bh=4,block=32;
    switch(f){
    case 0:case 8:case 14:bw=8;bh=8;break;
    case 1:case 2:case 9:bw=8;break;
    case 3:case 4:case 5:case 10:break;
    case 6:block=64;break;
    default:throw std::runtime_error("Unsupported GX texture format.");
    }
    const bool indexed=f==8 || f==9 || f==10;
    unsigned entries=f==8 ? 16 : f==9 ? 256 : 16384;
    const uint8_t* palette=nullptr;
    if(indexed){
        require((flags&8) && !(flags&2),"This texture needs an external palette; a standalone GVM cannot supply it.");
        require((flags>>4)<=2,"Unknown palette color format.");
        require(size>=size_t(entries)*2,"Truncated texture palette.");
        palette=data;data+=entries*2;size-=entries*2;
    }
    size_t need=size_t((w+bw-1)/bw)*((h+bh-1)/bh)*block;
    require(size>=need,"Truncated GX texture data.");
    Image im{w,h,f,"",Bytes(size_t(w)*h*4)};
    auto pixel=[&](unsigned x,unsigned y,Color c){
        if(x>=w || y>=h)return;
        size_t p=(size_t(y)*w+x)*4;
        im.rgba[p]=uint8_t(c.r);im.rgba[p+1]=uint8_t(c.g);im.rgba[p+2]=uint8_t(c.b);im.rgba[p+3]=uint8_t(c.a);
    };
    size_t base=0;
    for(unsigned by=0;by<h;by+=bh)for(unsigned bx=0;bx<w;bx+=bw,base+=block){
        const uint8_t* p=data+base;
        if(f==14){
            for(unsigned sub=0;sub<4;sub++){
                const uint8_t* d=p+sub*8;
                unsigned a=be16(d),b=be16(d+2);
                Color colors[4]={rgb565(a),rgb565(b),{}, {}};
                if(a>b){
                    colors[2]={(5*colors[0].r+3*colors[1].r)>>3,(5*colors[0].g+3*colors[1].g)>>3,(5*colors[0].b+3*colors[1].b)>>3,255};
                    colors[3]={(3*colors[0].r+5*colors[1].r)>>3,(3*colors[0].g+5*colors[1].g)>>3,(3*colors[0].b+5*colors[1].b)>>3,255};
                }else{
                    colors[2]={(colors[0].r+colors[1].r)/2,(colors[0].g+colors[1].g)/2,(colors[0].b+colors[1].b)/2,255};
                    colors[3]=colors[2];colors[3].a=0;
                }
                for(unsigned y=0;y<4;y++)for(unsigned x=0;x<4;x++)
                    pixel(bx+(sub%2)*4+x,by+(sub/2)*4+y,colors[(d[4+y]>>(6-x*2))&3]);
            }
            continue;
        }
        for(unsigned y=0;y<bh;y++)for(unsigned x=0;x<bw;x++){
            unsigned i=y*bw+x,v=0;Color c{};
            if(f==0 || f==8)v=(p[i/2]>>((i&1) ? 0 : 4))&15;
            else if(f==1 || f==2 || f==9)v=p[i];
            else if(f!=6)v=be16(p+i*2);
            switch(f){
            case 0:v*=17;[[fallthrough]];
            case 1:c={v,v,v,v};break; // GX intensity supplies alpha as well as RGB.
            case 2:c={(v&15)*17,(v&15)*17,(v&15)*17,(v>>4)*17};break;
            case 3:c={v&255,v&255,v&255,v>>8};break;
            case 4:c=rgb565(v);break;
            case 5:c=rgb5a3(v);break;
            case 6:c={p[i*2+1],p[32+i*2],p[33+i*2],p[i*2]};break;
            default:{
                unsigned index=f==10 ? v&0x3fff : v;
                unsigned col=be16(palette+index*2);
                unsigned pf=flags>>4;
                c=pf==1 ? rgb565(col) : pf==2 ? rgb5a3(col) : Color{col&255,col&255,col&255,col>>8};
                break;
            }}
            pixel(bx+x,by+y,c);
        }
    }
    return im;
}

inline std::vector<Image> read_bank(const Bytes& b){
    require(b.size()>=12 && !std::memcmp(b.data(),"GVMH",4),"Not a GVM texture bank (missing GVMH header).");
    size_t header=le32(b.data()+4);
    require(header>=4 && header<=b.size()-8,"Invalid GVM header size.");
    unsigned flags=be16(b.data()+8),count=be16(b.data()+10);
    require(count && count<=4096,"Invalid GVM texture count.");
    size_t record=2+((flags&1)?28:0)+((flags&2)?2:0)+((flags&4)?2:0)+((flags&8)?4:0);
    require(record*count<=header-4,"Truncated GVM texture directory.");
    std::vector<size_t> directory(count,count);
    for(unsigned r=0;r<count;r++){
        unsigned index=be16(b.data()+12+r*record);
        require(index<count && directory[index]==count,"Invalid or duplicate GVM texture index.");
        directory[index]=r;
    }
    size_t pos=header+8,totalPixels=0;
    std::vector<Image> images;
    for(unsigned n=0;n<count;n++){
        while(true){
            require(pos<=b.size() && b.size()-pos>=8,"Missing GVRT texture chunk.");
            size_t len=le32(b.data()+pos+4);
            require(len<=b.size()-pos-8,"Truncated GVM chunk.");
            if(!std::memcmp(b.data()+pos,"GVRT",4))break;
            require(std::memcmp(b.data()+pos,"GVMH",4)!=0,"Texture count exceeds this GVM bank.");
            pos+=8+len;
        }
        size_t size=le32(b.data()+pos+4);
        require(size>=8,"Invalid GVRT header.");
        unsigned w=be16(b.data()+pos+12),h=be16(b.data()+pos+14);
        totalPixels+=size_t(w)*h;
        require(totalPixels<=64u*1024u*1024u,"Texture bank exceeds the 256 MiB decoded image limit.");
        Image im=decode(b.data()+pos+16,size-8,b[pos+11],b[pos+10],w,h);
        if(flags&1){
            const char* name=reinterpret_cast<const char*>(b.data()+12+directory[n]*record+2);
            size_t length=0;while(length<28 && name[length])length++;
            im.name.assign(name,length);
            for(char& c:im.name)if(static_cast<unsigned char>(c)<32 || static_cast<unsigned char>(c)>126)c='?';
        }
        if(im.name.empty())im.name="Texture "+std::to_string(n);
        images.push_back(std::move(im));pos+=8+size;
    }
    return images;
}

inline Bytes rgba_chunk(const Image& im){
    dimensions(im.w,im.h);
    require(im.rgba.size()==size_t(im.w)*im.h*4,"Invalid source RGBA buffer.");
    size_t pixels=size_t((im.w+3)/4)*((im.h+3)/4)*64;
    Bytes b((16+pixels+31)&~size_t(31),0);
    std::memcpy(b.data(),"GVRT",4);put32le(b,4,uint32_t(b.size()-8));
    b[11]=6;put16(b,12,im.w);put16(b,14,im.h);
    size_t base=16;
    for(unsigned by=0;by<im.h;by+=4)for(unsigned bx=0;bx<im.w;bx+=4,base+=64)
        for(unsigned y=0;y<4;y++)for(unsigned x=0;x<4;x++){
            if(bx+x>=im.w || by+y>=im.h)continue;
            size_t src=(size_t(by+y)*im.w+bx+x)*4,t=y*4+x;
            b[base+t*2]=im.rgba[src+3];b[base+t*2+1]=im.rgba[src];
            b[base+32+t*2]=im.rgba[src+1];b[base+33+t*2]=im.rgba[src+2];
        }
    return b;
}

// GX CMPR uses four big-endian BC1-like 4x4 blocks per 8x8 tile.
// This deliberately simple encoder uses farthest RGB565 endpoints and GX's
// 5:3 interpolation. Alpha is one bit, with a threshold of 128.
inline Bytes cmpr_chunk(const Image& im){
    dimensions(im.w,im.h);
    require(im.rgba.size()==size_t(im.w)*im.h*4,"Invalid source RGBA buffer.");
    Bytes out(16+size_t((im.w+7)/8)*((im.h+7)/8)*32,0);
    std::memcpy(out.data(),"GVRT",4);put32le(out,4,uint32_t(out.size()-8));
    out[11]=14;put16(out,12,im.w);put16(out,14,im.h);
    auto error=[](Color a,Color b){int r=int(a.r)-int(b.r),g=int(a.g)-int(b.g),v=int(a.b)-int(b.b);return r*r+g*g+v*v;};
    size_t offset=16;
    for(unsigned by=0;by<im.h;by+=8)for(unsigned bx=0;bx<im.w;bx+=8)
        for(unsigned sub=0;sub<4;sub++,offset+=8){
            Color pixels[16]{};unsigned words[16]{},a=0,b=0;bool transparent=false;
            int farthest=-1;
            for(unsigned y=0;y<4;y++)for(unsigned x=0;x<4;x++){
                unsigned i=y*4+x,px=bx+(sub%2)*4+x,py=by+(sub/2)*4+y;
                // Edge replication keeps partial opaque tiles in four-color mode.
                size_t p=(size_t(py<im.h?py:im.h-1)*im.w+(px<im.w?px:im.w-1))*4;
                pixels[i]={im.rgba[p],im.rgba[p+1],im.rgba[p+2],im.rgba[p+3]};
                transparent|=pixels[i].a<128;
                words[i]=((pixels[i].r*31+127)/255<<11)|((pixels[i].g*63+127)/255<<5)|((pixels[i].b*31+127)/255);
            }
            for(unsigned i=0;i<16;i++)if(pixels[i].a>=128)
                for(unsigned j=i;j<16;j++)if(pixels[j].a>=128){
                    int d=error(rgb565(words[i]),rgb565(words[j]));
                    if(d>farthest){farthest=d;a=words[i];b=words[j];}
                }
            if(transparent){if(a>b){unsigned t=a;a=b;b=t;}}
            else{if(a<b){unsigned t=a;a=b;b=t;}if(a==b){if(a<65535)a++;else b--;}}
            Color colors[4]={rgb565(a),rgb565(b),{}, {}};
            if(a>b){
                colors[2]={(5*colors[0].r+3*colors[1].r)>>3,(5*colors[0].g+3*colors[1].g)>>3,(5*colors[0].b+3*colors[1].b)>>3,255};
                colors[3]={(3*colors[0].r+5*colors[1].r)>>3,(3*colors[0].g+5*colors[1].g)>>3,(3*colors[0].b+5*colors[1].b)>>3,255};
            }else colors[2]={(colors[0].r+colors[1].r)/2,(colors[0].g+colors[1].g)/2,(colors[0].b+colors[1].b)/2,255};
            put16(out,offset,a);put16(out,offset+2,b);
            for(unsigned i=0;i<16;i++){
                unsigned index=3;
                if(pixels[i].a>=128){int best=1000000;for(unsigned k=0;k<(a>b?4u:3u);k++){
                    int d=error(pixels[i],colors[k]);if(d<best){best=d;index=k;}}}
                out[offset+4+i/4]|=uint8_t(index<<(6-(i%4)*2));
            }
        }
    return out;
}

struct Span{size_t offset,length;};
struct Bank {
    Bytes source;
    std::vector<Image> images;
    std::vector<Span> spans;
    std::vector<bool> modified;
    void load(Bytes bytes){
        auto decoded=read_bank(bytes);
        std::vector<Span> chunks;
        size_t pos=le32(bytes.data()+4)+8;
        while(chunks.size()<decoded.size()){
            size_t size=le32(bytes.data()+pos+4)+size_t(8);
            if(!std::memcmp(bytes.data()+pos,"GVRT",4))chunks.push_back({pos,size});
            pos+=size;
        }
        source=std::move(bytes);images=std::move(decoded);spans=std::move(chunks);
        modified.assign(images.size(),false);
    }
    bool dirty()const{for(bool m:modified)if(m)return true;return false;}
    void replace(size_t index,Image replacement,unsigned target_format=6){
        require(index<images.size(),"Load a GVM and select a texture before importing PNG.");
        require(replacement.w==images[index].w && replacement.h==images[index].h,
                "PNG dimensions must match the selected texture. Resize the PNG before importing it.");
        require(replacement.rgba.size()==size_t(replacement.w)*replacement.h*4,"Invalid PNG pixel buffer.");
        require(target_format==6 || (target_format==14 && images[index].format==14
                && source[spans[index].offset+10]==0),
                "Native CMPR replacement requires a stock CMPR texture without mipmaps or palette flags.");
        replacement.name=images[index].name;replacement.format=target_format;
        images[index]=std::move(replacement);modified[index]=true;
    }
    Bytes serialize()const{
        if(!dirty())return source;
        Bytes result;
        size_t cursor=0;
        for(size_t i=0;i<spans.size();i++){
            const auto& span=spans[i];
            result.insert(result.end(),source.begin()+cursor,source.begin()+span.offset);
            if(modified[i]){
                Bytes chunk=images[i].format==14 ? cmpr_chunk(images[i]) : rgba_chunk(images[i]);
                if(images[i].format==14){
                    require(chunk.size()<=span.length,"CMPR replacement exceeds original chunk.");
                    // Preserve padding and unknown suffix bytes; the native bank never grows.
                    chunk.insert(chunk.end(),source.begin()+span.offset+chunk.size(),source.begin()+span.offset+span.length);
                    put32le(chunk,4,uint32_t(chunk.size()-8));
                }
                chunk[8]=source[span.offset+8];chunk[9]=source[span.offset+9];
                result.insert(result.end(),chunk.begin(),chunk.end());
            }else result.insert(result.end(),source.begin()+span.offset,source.begin()+span.offset+span.length);
            cursor=span.offset+span.length;
        }
        result.insert(result.end(),source.begin()+cursor,source.end());
        unsigned flags=be16(source.data()+8);
        size_t record=2+((flags&1)?28:0)+((flags&2)?2:0)+((flags&4)?2:0)+((flags&8)?4:0);
        // Directory type is BE u16 GX format (stock CMPR is 00 0E), not
        // the GVRT byte order. Dimensions, names, indices, global IDs
        // and all unrelated bytes remain unchanged; replacement sizes must match.
        if(flags&2)for(size_t r=0;r<modified.size();r++){
            unsigned index=be16(source.data()+12+r*record);
            if(!modified[index])continue;
            size_t type=12+r*record+2+((flags&1)?28:0);
            result[type]=0;result[type+1]=uint8_t(images[index].format);
        }
        require(result.size()<=256u*1024u*1024u,"Edited GVM exceeds the 256 MiB file limit.");
        return result;
    }
};
} // namespace gvm
