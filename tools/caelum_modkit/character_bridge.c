/* Offline deformation using the player's actual ports and CPU float helpers.
 * CHARACTER_REFERENCE builds use original PPC C for private validation.
 * No game initialization, input, renderer, file-loader hooks or save access. */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "port.h"
#ifdef _WIN32
#include <wchar.h>
#define ENTRY int wmain(int argc,wchar_t**argv)
#define OPEN(path,mode) _wfopen(path,L##mode)
typedef wchar_t pathchar;
#else
#define ENTRY int main(int argc,char**argv)
#define OPEN(path,mode) fopen(path,mode)
typedef char pathchar;
#endif
int port_wf_depth;
u32 port_wf_caller[32],port_wf_size[32];
unsigned char port_wf_made[32],port_wf_used[32];
void port_Vec2_ClampCheck(CPUState*);
void port_Angle_GetSector8(CPUState*);
void port_Angle_ComputeSectorOffset(CPUState*);
void port_Matrix_MulAccum3(CPUState*);
void port_ChrCreate_BlendProportionMorph(CPUState*);
void port_ChrModel_TransformVertexBuffers(CPUState*);
void port_TChCrLoad_RequestModel(CPUState*);
void port_ChrCreate_GetPartTextureSets(CPUState*);
void port_ChrCreate_BuildPartTextureNames(CPUState*);
void port_Nj_Vec3_Length(CPUState*);
void port_Nj_Vec3_Normalize(CPUState*);
static void die(const char*s){fprintf(stderr,"%s\n",s);exit(2);}
static FILE*recipe_out;static unsigned recipe_index;
void port_branch(const char*s){die(s);}
u32 host_guest_call_original(CPUState*c,u32 a,int n,const u32*v){
    (void)c;(void)a;(void)n;(void)v;die("Unexpected original fallback in offline character helper");return 0;
}
bool pso_port_entry(CPUState*c,u32 a){(void)c;(void)a;return false;}
#ifdef CHARACTER_REFERENCE
void func_80186680(CPUState*);
void func_80386680(CPUState*);
static void original(CPUState*c,u32 address){
    c->pc=address;
    for(unsigned count=0;count<1000000;count++){
        if(c->pc==0x80000004u)return;
        if(c->pc==0x8009F508u||c->pc==0x8009F4F4u){host_guest_call(c,c->pc,0,NULL);c->pc=c->lr;continue;}
        if(c->pc>=0x80186680u&&c->pc<0x8018A680u)func_80186680(c);
        else if(c->pc>=0x80386680u&&c->pc<0x8038A680u)func_80386680(c);
        else die("Unexpected original character dispatch");
    }
    die("Original character dispatch budget exceeded");
}
#endif
u32 host_guest_call(CPUState*c,u32 address,int count,const u32*args){
    for(int i=0;i<count;i++)c->gpr[3+i]=args[i];
    union {f32 f;u32 u;}v;
    if(address==0x8009F508u){v.u=c->gpr[3];c->fpr[1]=c->ps1[1]=v.f;return c->gpr[3];}
    if(address==0x8009F4F4u){v.f=(f32)c->fpr[1];return c->gpr[3]=v.u;}
#ifdef CHARACTER_REFERENCE
    u32 pc=c->pc,lr=c->lr;c->lr=0x80000004u;original(c,address);c->pc=pc;c->lr=lr;
#else
    switch(address){
    /* Character part recipes (CRECIPE1 jobs). */
    case 0x80186B40u:port_ChrCreate_GetPartTextureSets(c);break;
    case 0x80186D74u:port_ChrCreate_BuildPartTextureNames(c);break;
    case 0x80186CDCu:c->gpr[3]=(u32)(s32)g_s8(c,c->gpr[3]+0x31);break;  /* effective class, no alternate scene */
    case 0x802C99D4u:c->gpr[3]=1;break;                                  /* texture loading enabled */
    case 0x80347A18u:c->gpr[3]=(u32)strlen((char*)g_ptr(c,c->gpr[3]));break;
    case 0x8034791Cu:strncpy((char*)g_ptr(c,c->gpr[3]),(char*)g_ptr(c,c->gpr[4]),c->gpr[5]);break;
    case 0x80185F64u:c->gpr[3]=0x81500000u;break;                        /* slot object */
    case 0x80185038u:{                                                    /* model request: {name, target, slot, mask, flags} */
        u32 request=c->gpr[4];
        if(recipe_out)fprintf(recipe_out,"M\t%u\t%u\t%s\n",recipe_index,g_u32(c,request+12),(char*)g_ptr(c,g_u32(c,request)));
        c->gpr[3]=0x81510000u;break;
    }
    case 0x80186C48u:port_Vec2_ClampCheck(c);break;
    case 0x801884B8u:port_Angle_GetSector8(c);break;
    case 0x8018831Cu:port_Angle_ComputeSectorOffset(c);break;
    case 0x801882C8u:port_Matrix_MulAccum3(c);break;
    case 0x80187B8Cu:port_ChrCreate_BlendProportionMorph(c);break;
    case 0x80187F8Cu:port_ChrModel_TransformVertexBuffers(c);break;
    case 0x8038725Cu:port_Nj_Vec3_Length(c);break;
    case 0x80387E3Cu:port_Nj_Vec3_Normalize(c);break;
    case 0x80188284u:{ /* Existing generated leaf's bounded type dispatch. */
        u32 t=c->gpr[3];c->gpr[3]=t==0x29?3:t==0x2C?4:t==0xFF?(u32)-1:(u32)-2;break;
    }
    case 0x80188460u:{ /* Existing battle4a mapped, unsorted sector triple. */
        u32 sector=c->gpr[3],out=c->gpr[4];if(sector>=8)die("Invalid morph sector");
        for(u32 i=0;i<3;i++){u32 id=g_u32(c,0x8045DADCu+(sector*3+i)*4);g_w32(c,out+i*4,id==7?4:id==8?0:id);}
        c->gpr[3]=12;break;
    }
    default:die("Unexpected offline character callee");
    }
#endif
    return c->gpr[3];
}
static u32 read_word(FILE*f){
    u8 b[4];if(fread(b,1,4,f)!=4)die("Truncated character job");
    return ((u32)b[0]<<24)|((u32)b[1]<<16)|((u32)b[2]<<8)|b[3];
}
static void write_word(FILE*f,u32 v){
    u8 b[4]={(u8)(v>>24),(u8)(v>>16),(u8)(v>>8),(u8)v};
    if(fwrite(b,1,4,f)!=4)die("Cannot write character result");
}
/* CRECIPE1: {u32 records, u32 control words, words as {address, value}, records x 80-byte native visuals,
 * the game DOL's memory image}. Per record: the model requests (PSO3_TChCrLoad_RequestModel), the texture names
 * (PSO3_ChrCreate_GetPartTextureSets) and the proportion sector and weights (Vec2_ClampCheck,
 * Angle_ComputeSectorOffset) - the same ported routines the player runs. Output is text: M / T / W lines. */
static void recipe_job(FILE*f,const pathchar*out_path){
    u32 records=read_word(f),words=read_word(f);
    if(!records||records>4096||words>4096)die("Invalid character recipe job");
    u32*control=malloc(words*8u);u8*visuals=malloc(records*80u);if(!control||!visuals)die("Cannot allocate recipe job");
    for(u32 i=0;i<words*2;i++)control[i]=read_word(f);
    if(fread(visuals,1,records*80u,f)!=records*80u)die("Truncated character recipe visuals");
    CPUState cpu,morph;if(!cpu_init(&cpu)||!cpu_init(&morph))die("Cannot allocate character memory");
    if(fread(cpu.ram,1,cpu.ram_size,f)!=cpu.ram_size||fgetc(f)!=EOF)die("Invalid character memory image size");
    fclose(f);
    u8*image=malloc(cpu.ram_size);if(!image)die("Cannot allocate character memory");memcpy(image,cpu.ram,cpu.ram_size);
    memset(morph.ram,0,morph.ram_size);
    for(u32 i=0;i<words;i++)g_w32(&morph,control[i*2],control[i*2+1]);
    recipe_out=OPEN(out_path,"wb");if(!recipe_out)die("Cannot write character recipes");
    enum{VIS=0x81600000u,OUT=0x81601000u,REQ=0x81602000u,POINTERS=0x81603000u,POINT=0x81700000u,STATE=0x804B1508u};
    for(u32 r=0;r<records;r++){
        recipe_index=r;
        const u8*visual=visuals+r*80;
        u32 type=(u32)(s32)(s8)visual[0x31];
        if(type>=19)die("Invalid character class");
        /* Model requests: 80185564 with the request record the loader builds (fixture layout). */
        memcpy(cpu.ram,image,cpu.ram_size);cpu_reset(&cpu);memcpy(cpu.ram,image,cpu.ram_size);
        cpu.hid2=PPC_HID2_PSE|PPC_HID2_LSQE;
        cpu.gpr[1]=0x817FF000u;cpu.gpr[2]=0x80587340u;cpu.gpr[13]=0x80581F20u;cpu.lr=0x80000004u;
        memset(g_ptr(&cpu,VIS),0,0x7000);memcpy(g_ptr(&cpu,VIS),visual,80);
        g_w32(&cpu,REQ+0x38,VIS);g_w32(&cpu,REQ+0x3C,POINTERS);g_w32(&cpu,REQ+0x40,2);
        g_w32(&cpu,REQ+0x44,POINTERS+4);g_w32(&cpu,REQ+0x48,POINTERS+8);
        g_w32(&cpu,REQ+0x5C,0x80462950u+type*0x2Cu);g_w32(&cpu,POINTERS,0xFF);
        cpu.gpr[3]=REQ;port_TChCrLoad_RequestModel(&cpu);
        /* Texture names: 80186B40 into three 0x200-byte output sets. */
        cpu.gpr[3]=OUT;cpu.gpr[4]=OUT+0x200;cpu.gpr[5]=OUT+0x400;cpu.gpr[6]=VIS;
        port_ChrCreate_GetPartTextureSets(&cpu);
        for(u32 role=0;role<3;role++){
            u32 out=OUT+role*0x200;if(!g_u32(&cpu,out))continue;
            u32 n=g_u32(&cpu,out+0x168);if(n>8)die("Invalid character texture count");
            for(u32 j=0;j<n;j++)fprintf(recipe_out,"T\t%u\t%u\t%s\n",r,role,(char*)g_ptr(&cpu,g_u32(&cpu,out+0x104+j*12)));
        }
        /* Proportions: the clamp and sector routines, as the deformation job runs them. */
        for(u32 i=0;i<8;i++)g_w32(&morph,STATE+i*4,0);
        morph.hid2=PPC_HID2_PSE|PPC_HID2_LSQE;
        morph.gpr[1]=0x817FF000u;morph.gpr[2]=0x80587340u;morph.gpr[13]=0x80581F20u;morph.lr=0x80000004u;
        memcpy(g_ptr(&morph,POINT),visual+0x48,8);
        u32 point=POINT;
        host_guest_call(&morph,0x80186C48u,1,&point);
        host_guest_call(&morph,0x8018831Cu,1,&point);
        u32 sector=g_u32(&morph,STATE);if(sector>=8)die("Invalid selected character sector");
        fprintf(recipe_out,"W\t%u\t%u\t%08X\t%08X\t%08X\n",r,sector,g_u32(&morph,STATE+4),g_u32(&morph,STATE+8),g_u32(&morph,STATE+12));
    }
    fclose(recipe_out);recipe_out=NULL;cpu_free(&cpu);cpu_free(&morph);free(image);free(control);free(visuals);
}
ENTRY{
    if(argc!=3)die("Expected character job and output paths");
    FILE*f=OPEN(argv[1],"rb");if(!f)die("Cannot read character job");
    char magic[8];if(fread(magic,1,8,f)!=8)die("Unknown character job");
    if(!memcmp(magic,"CRECIPE1",8)){recipe_job(f,argv[2]);return 0;}
    if(memcmp(magic,"CMORPH01",8))die("Unknown character job");
    u32 count=read_word(f),addr[2],size[2];if(!count||count>2)die("Invalid character output count");
    for(u32 i=0;i<count;i++){
        addr[i]=read_word(f);size[i]=read_word(f);
        if(addr[i]<0x80800000u||addr[i]>=0x81600000u||size[i]>0x100000u||size[i]<0x34u||size[i]>0x81600000u-addr[i])die("Invalid character output region");
    }
    CPUState cpu;if(!cpu_init(&cpu))die("Cannot allocate character memory");
    if(fread(cpu.ram,1,cpu.ram_size,f)!=cpu.ram_size||fgetc(f)!=EOF)die("Invalid character memory image size");
    fclose(f);
    cpu.hid2=PPC_HID2_PSE|PPC_HID2_LSQE;
    cpu.gpr[1]=0x817FF000u;cpu.gpr[2]=0x80587340u;cpu.gpr[13]=0x80581F20u;cpu.lr=0x80000004u;
    u32 point=0x81700000u;
    host_guest_call(&cpu,0x80186C48u,1,&point);
    host_guest_call(&cpu,0x8018831Cu,1,&point);
    u32 sector=g_u32(&cpu,0x804B1508u);
    if(sector>=8)die("Invalid selected character sector");
    for(u32 i=0;i<3;i++){
        u32 id=g_u32(&cpu,0x8045DADCu+sector*12+i*4);id=id==7?4:id==8?0:id;
        if(id>=7||!g_u32(&cpu,0x804B03B0u+id*0x28)||!g_u32(&cpu,0x804B06D0u+id*0x208))die("Missing selected character shape");
    }
    host_guest_call(&cpu,0x80187B8Cu,1,&point);
    f=OPEN(argv[2],"wb");if(!f)die("Cannot write character result");
    if(fwrite("CMRESULT",1,8,f)!=8)die("Cannot write character result");
    write_word(f,count);
    for(u32 i=0;i<count;i++){
        write_word(f,addr[i]);write_word(f,size[i]);
        if(fwrite(g_ptr(&cpu,addr[i]),1,size[i],f)!=size[i])die("Cannot write character payload");
    }
    fclose(f);cpu_free(&cpu);return 0;
}
