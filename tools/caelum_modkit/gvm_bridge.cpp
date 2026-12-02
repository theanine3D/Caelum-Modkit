// Uses the same native GVM codec as the existing GVM editor.
#include "../gvm_codec.h"
#include "bridge_main.h"
#include <filesystem>
#include <fstream>
#include <iostream>
#include <sstream>
#include <iomanip>
#define XXH_INLINE_ALL
#include "xxhash.h"
static gvm::Bytes read(const bchar* path) {
    std::ifstream f(std::filesystem::path(path),std::ios::binary|std::ios::ate);
    if(!f)throw std::runtime_error("Cannot open codec input.");
    auto n=f.tellg();
    if(n<0 || n>64*1024*1024)throw std::runtime_error("Codec input exceeds 64 MiB.");
    gvm::Bytes b(static_cast<size_t>(n));f.seekg(0);
    if(!f.read(reinterpret_cast<char*>(b.data()),n))throw std::runtime_error("Truncated input.");
    return b;
}
static void write(const bchar* path,const gvm::Bytes& b) {
    std::ofstream f(std::filesystem::path(path),std::ios::binary);
    if(!f.write(reinterpret_cast<const char*>(b.data()),b.size()))throw std::runtime_error("Cannot write codec output.");
}
static std::string texture_name(const gvm::Bank& bank,size_t i) {
            const auto& im=bank.images[i];const auto& span=bank.spans[i];
            const uint8_t* data=bank.source.data()+span.offset+16;
            size_t available=span.length-16;unsigned fmt=im.format;
            bool indexed=fmt==8 || fmt==9 || fmt==10;
            size_t paletteBytes=indexed ? (fmt==8 ? 32 : fmt==9 ? 512 : 32768) : 0;
            gvm::require(available>=paletteBytes,"Missing palette.");
            const uint8_t* pixels=data+paletteBytes;
            unsigned bw=(fmt==0 || fmt==1 || fmt==2 || fmt==8 || fmt==9 || fmt==14)?8:4;
            unsigned bh=(fmt==0 || fmt==8 || fmt==14)?8:4;
            size_t size=size_t((im.w+bw-1)/bw)*((im.h+bh-1)/bh)*(fmt==6?64:32);
            gvm::require(available-paletteBytes>=size,"Missing source texture bytes.");
            std::ostringstream name;name<<"tex1_"<<im.w<<"x"<<im.h<<"_"<<std::hex<<std::setfill('0')<<std::setw(16)<<XXH64(pixels,size,0);
            if(indexed) {
                unsigned low=65535,high=0;
                auto add=[&](unsigned index){low=std::min(low,index);high=std::max(high,index);};
                for(size_t n=0;n<size;n+=(fmt==10?2:1)) {
                    if(fmt==8){add(pixels[n]&15);add(pixels[n]>>4);}
                    else add(fmt==9?pixels[n]:gvm::be16(pixels+n)&16383);
                }
                gvm::require((high+1)*2<=paletteBytes,"Palette index out of bounds.");
                name<<"_"<<std::setw(16)<<XXH64(data+low*2,(high-low+1)*2,0);
            }
            name<<"_"<<std::dec<<fmt<<".png";return name.str();
}
BRIDGE_MAIN {
    try {
        if(argc<3)throw std::runtime_error("Expected check/read/replace and bank.");
        if(bstring(argv[1])==BARG("names")) {
            if(argc!=4)throw std::runtime_error("Missing names output.");
            auto raw=read(argv[2]);size_t at=0;std::string out;
            while(at<raw.size()) {
                gvm::require(at+4<=raw.size(),"Truncated bank list.");
                const auto size=gvm::le32(raw.data()+at);at+=4;
                gvm::require(size && size<=raw.size()-at,"Truncated bank list entry.");
                gvm::Bank bank;bank.load(gvm::Bytes(raw.begin()+at,raw.begin()+at+size));at+=size;
                out+=texture_name(bank,0)+"\n";
            }
            write(argv[3],gvm::Bytes(out.begin(),out.end()));return 0;
        }
        if(bstring(argv[1])==BARG("dump-many")) {
            // Batch Export > Export All Textures: for each bank of a list (u32le size + bytes, as "names"), every
            // texture's texture-pack name and RGBA pixels. Output per bank: u32le texture count, or 0xFFFFFFFF + u32le
            // message length + message when the bank cannot be read; per texture: u32le name length + name (empty when
            // it has no name, e.g. a missing palette), u32le width, height, byte count, RGBA bytes.
            if(argc!=4)throw std::runtime_error("Missing dump output.");
            auto raw=read(argv[2]);size_t at=0;gvm::Bytes out;
            auto put=[&](uint32_t v){size_t n=out.size();out.resize(n+4);gvm::put32le(out,n,v);};
            while(at<raw.size()) {
                gvm::require(at+4<=raw.size(),"Truncated bank list.");
                const auto size=gvm::le32(raw.data()+at);at+=4;
                gvm::require(size && size<=raw.size()-at,"Truncated bank list entry.");
                gvm::Bank bank;
                try { bank.load(gvm::Bytes(raw.begin()+at,raw.begin()+at+size)); }
                catch(const std::exception& e) {
                    std::string m=e.what();put(0xFFFFFFFFu);put(static_cast<uint32_t>(m.size()));out.insert(out.end(),m.begin(),m.end());
                    at+=size;continue;
                }
                at+=size;
                put(static_cast<uint32_t>(bank.images.size()));
                for(size_t i=0;i<bank.images.size();i++) {
                    std::string name;
                    try { name=texture_name(bank,i); } catch(const std::exception&) { name.clear(); }
                    const auto& im=bank.images[i];
                    if(out.size()+16+name.size()+im.rgba.size()>256*1024*1024)throw std::runtime_error("Decoded batch exceeds 256 MiB.");
                    put(static_cast<uint32_t>(name.size()));out.insert(out.end(),name.begin(),name.end());
                    put(im.w);put(im.h);put(static_cast<uint32_t>(im.rgba.size()));
                    out.insert(out.end(),im.rgba.begin(),im.rgba.end());
                }
            }
            write(argv[3],out);return 0;
        }
        gvm::Bank bank;bank.load(read(argv[2]));
        if(bstring(argv[1])==BARG("check")) { std::cout<<bank.images.size()<<"\n";return 0; }
        if(bstring(argv[1])==BARG("read-all")) {
            if(argc!=4)throw std::runtime_error("Missing bank output.");
            gvm::Bytes raw(4);gvm::put32le(raw,0,static_cast<uint32_t>(bank.images.size()));
            for(const auto& im:bank.images){
                if(raw.size()+12+im.rgba.size()>128*1024*1024)throw std::runtime_error("Decoded bank exceeds 128 MiB.");
                size_t at=raw.size();raw.resize(at+12);
                gvm::put32le(raw,at,im.w);gvm::put32le(raw,at+4,im.h);gvm::put32le(raw,at+8,static_cast<uint32_t>(im.rgba.size()));
                raw.insert(raw.end(),im.rgba.begin(),im.rgba.end());
            }
            write(argv[3],raw);return 0;
        }
        if(argc<5)throw std::runtime_error("Missing texture index or output.");
        size_t i=std::stoul(argv[3]);
        gvm::require(i<bank.images.size(),"Texture index out of range.");
        if(bstring(argv[1])==BARG("name")) {
            auto s=texture_name(bank,i);write(argv[4],gvm::Bytes(s.begin(),s.end()));
        } else if(bstring(argv[1])==BARG("read")) {
            const auto& im=bank.images[i];gvm::Bytes raw(8);
            gvm::put32le(raw,0,im.w);gvm::put32le(raw,4,im.h);
            raw.insert(raw.end(),im.rgba.begin(),im.rgba.end());write(argv[4],raw);
        } else if((bstring(argv[1])==BARG("replace") || bstring(argv[1])==BARG("replace-cmpr")) && argc==6) {
            auto raw=read(argv[4]);gvm::require(raw.size()>=8,"Missing RGBA dimensions.");
            gvm::Image im;im.w=gvm::le32(raw.data());im.h=gvm::le32(raw.data()+4);
            im.rgba.assign(raw.begin()+8,raw.end());bank.replace(i,std::move(im),bstring(argv[1])==BARG("replace-cmpr")?14:6);
            auto result=bank.serialize();gvm::read_bank(result);write(argv[5],result);
        } else throw std::runtime_error("Unknown codec command.");
        return 0;
    } catch(const std::exception& e) {std::cerr<<e.what()<<"\n";return 1;}
}
