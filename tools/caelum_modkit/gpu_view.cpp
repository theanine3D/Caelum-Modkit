// Embedded OpenGL compatibility renderer. Meshes/textures are retained in native
// display lists; the Python/Tk event loop submits camera changes, never triangles
// per frame. Contexts and every API call belong to the creating UI thread.
#include <algorithm>
#include <cmath>
#include <cstdint>
#include <cstring>
#include <cstdio>
#include <map>
#include <string>
#include <vector>
#ifdef _WIN32
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <windowsx.h>
#include <GL/gl.h>
#define API extern "C" __declspec(dllexport)
#else
#include <X11/Xlib.h>
#include <X11/Xutil.h>
#include <GL/gl.h>
#include <GL/glx.h>
#define API extern "C" __attribute__((visibility("default")))
#endif

struct Vertex { float x,y,z,u,v,nx,ny,nz; unsigned char c[4]; };   // c: vertex colour, multiplied with the texture
// wrap = S*3+T, GX codes 0 clamp 1 repeat 2 mirror; env: the game makes the UVs from the view-space normal (Ninja strip
// flag 0x40; GXSetTexCoordGen NRM with translate(0.5,0.5) x scale(-0.5,-0.5) x the normal matrix: u = 0.5 - 0.5 nx,
// v = 0.5 - 0.5 ny). Drawn with GL_NORMAL_MAP texgen (eye-space normal) and that texture matrix (GL 1.3 and up).
// blend: how the game blends the face, GX source factor * 8 + destination factor (ninja_reader.stamped; GX codes 0 zero,
// 1 one, 2 colour, 3 inverse colour, 4 source alpha, 5 inverse source alpha, 6 destination alpha, 7 inverse destination
// alpha; as a source factor "colour" is the destination colour), or -1: blended only where the texture has partial alpha.
struct Triangle { Vertex v[3]; int texture; int wrap; int env; int blend; int faded; };
#ifndef GL_NORMAL_MAP
#define GL_NORMAL_MAP 0x8511
#endif
#ifndef GL_CLAMP_TO_EDGE
#define GL_CLAMP_TO_EDGE 0x812F
#endif
#ifndef GL_MIRRORED_REPEAT
#define GL_MIRRORED_REPEAT 0x8370
#endif
struct Input {int type,x,y,delta;};
struct View {
#ifdef _WIN32
    HWND window=nullptr,parent=nullptr; HDC dc=nullptr; HGLRC context=nullptr;
#else
    Display* display=nullptr; Window window=0; GLXContext context=nullptr; Colormap colormap=0;
#endif
    GLuint opaque=0; std::map<int,GLuint> textures;
    std::vector<Triangle> triangles,transparent;
    std::map<int,bool> alpha;
    bool cull=true; int width=1,height=1;
    std::string renderer;
    std::vector<Input> input;
    float yaw=0,pitch=0,zoom=1;
    float pan_x=0,pan_y=0;
    float target[3]={0,0,0},clip=0;   // camera centre (model space) and near clip in front of it (0 = whole model)
    float fov=0,distance=1;            // fov > 0: perspective (vertical field of view, radians), eye `distance`/zoom from the target
    std::vector<unsigned char> colours;   // RGBA per triangle corner, for the next mk_gpu_mesh (mk_gpu_colours)
    std::vector<int> wraps;            // per triangle, for the next mk_gpu_mesh (mk_gpu_wraps)
    std::vector<int> env;              // per triangle, for the next mk_gpu_mesh (mk_gpu_env)
    std::vector<int> blends;           // per triangle, for the next mk_gpu_mesh (mk_gpu_blends)
    std::vector<float> normals;        // 9 per triangle (mk_gpu_env)
    int gl_version=11;                 // major*10+minor: mirrored repeat needs 1.4, clamp to edge 1.2
    unsigned char* capture=nullptr;
    bool interactive=true,captured=false;
    int drag_button=0;
};
static thread_local std::string error;
#ifdef MK_GPU_TRACE
#define TRACE(s) do {std::fprintf(stderr,"GPU: %s\n",s);std::fflush(stderr);} while(0)
#else
#define TRACE(s) do {} while(0)
#endif

static bool current(View* v) {
#ifdef _WIN32
    return v && wglMakeCurrent(v->dc,v->context);
#else
    return v && glXMakeCurrent(v->display,v->window,v->context);
#endif
}
static void apply_wrap(const View* v,int wrap){
    // How the game wraps this face's texture (ninja_reader.Tex.wrap): per axis clamp, repeat or mirror.
    auto mode=[&](int code){
        if(code==2)return v->gl_version>=14?GL_MIRRORED_REPEAT:GL_REPEAT;
        if(code==0)return v->gl_version>=12?GL_CLAMP_TO_EDGE:GL_CLAMP;
        return GL_REPEAT;
    };
    glTexParameteri(GL_TEXTURE_2D,GL_TEXTURE_WRAP_S,mode(wrap/3));glTexParameteri(GL_TEXTURE_2D,GL_TEXTURE_WRAP_T,mode(wrap%3));
}
static void clear_mesh(View* v) {
    if(v->opaque)glDeleteLists(v->opaque,1);
    v->opaque=0;
    for(auto& t:v->textures)glDeleteTextures(1,&t.second);
    v->textures.clear();v->triangles.clear();v->transparent.clear();v->alpha.clear();
}
API void mk_gpu_destroy(void* handle) {
    auto* v=static_cast<View*>(handle);if(!v)return;
    if(current(v))clear_mesh(v);
#ifdef _WIN32
    wglMakeCurrent(nullptr,nullptr);
    if(v->context)wglDeleteContext(v->context);
    if(v->dc)ReleaseDC(v->window,v->dc);
    if(v->window)DestroyWindow(v->window);
#else
    if(v->display){
        glXMakeCurrent(v->display,None,nullptr);
        if(v->context)glXDestroyContext(v->display,v->context);
        if(v->window)XDestroyWindow(v->display,v->window);
        if(v->colormap)XFreeColormap(v->display,v->colormap);
        XCloseDisplay(v->display);
    }
#endif
    delete v;
}
#ifdef _WIN32
static LRESULT CALLBACK window_proc(HWND window,UINT message,WPARAM wp,LPARAM lp) {
    if(message==WM_NCCREATE){
        auto* create=reinterpret_cast<CREATESTRUCTW*>(lp);
        SetWindowLongPtrW(window,GWLP_USERDATA,reinterpret_cast<LONG_PTR>(create->lpCreateParams));
    }
    auto* v=reinterpret_cast<View*>(GetWindowLongPtrW(window,GWLP_USERDATA));
    int type=message==WM_LBUTTONDOWN?1:message==WM_MBUTTONDOWN?6:
        v && ((message==WM_LBUTTONUP && v->drag_button==1) || (message==WM_MBUTTONUP && v->drag_button==2))?3:
        v && message==WM_MOUSEMOVE && v->captured && (wp&(v->drag_button==2?MK_MBUTTON:MK_LBUTTON))?2:
        message==WM_MOUSEWHEEL?4:0;
    if(v && type && !v->interactive)return 0;
    if(v && type){
        Input e={type,GET_X_LPARAM(lp),GET_Y_LPARAM(lp)+26,type==4?GET_WHEEL_DELTA_WPARAM(wp):0};
        if(type==1 || type==6){v->captured=true;v->drag_button=type==6?2:1;SetCapture(window);}
        if(type==3){v->captured=false;v->drag_button=0;ReleaseCapture();}
        if(type==2 && !v->input.empty() && v->input.back().type==2)v->input.back()=e;
        else if(v->input.size()<4096)v->input.push_back(e);
        return 0;
    }
    if(v && message==WM_CAPTURECHANGED && v->captured){v->captured=false;v->drag_button=0;v->input.push_back({3,0,0,0});}
    if(v && message==WM_PAINT){PAINTSTRUCT p;BeginPaint(window,&p);EndPaint(window,&p);v->input.push_back({5,0,0,0});return 0;}
    if(message==WM_ERASEBKGND)return 1;
    return DefWindowProcW(window,message,wp,lp);
}
#endif
API void* mk_gpu_create(uintptr_t parent) {
    TRACE("create begin");
    error.clear();auto* v=new View;
#ifdef _WIN32
    const wchar_t* name=L"CaelumModkitGpuView";
    WNDCLASSW wc={};wc.style=CS_OWNDC;wc.lpfnWndProc=window_proc;
    wc.hInstance=GetModuleHandleW(nullptr);wc.lpszClassName=name;wc.hCursor=LoadCursor(nullptr,IDC_ARROW);
    RegisterClassW(&wc);v->parent=reinterpret_cast<HWND>(parent);
    SetWindowLongPtrW(v->parent,GWL_STYLE,GetWindowLongPtrW(v->parent,GWL_STYLE)|WS_CLIPCHILDREN);
    v->window=CreateWindowExW(0,name,L"",WS_CHILD|WS_VISIBLE|WS_CLIPSIBLINGS,0,26,1,1,v->parent,nullptr,wc.hInstance,v);
    TRACE("child created");
    if(!v->window){error="Cannot create native preview child";mk_gpu_destroy(v);return nullptr;}
    v->dc=GetDC(v->window);
    PIXELFORMATDESCRIPTOR p={};p.nSize=sizeof p;p.nVersion=1;
    p.dwFlags=PFD_DRAW_TO_WINDOW|PFD_SUPPORT_OPENGL|PFD_DOUBLEBUFFER;
    p.iPixelType=PFD_TYPE_RGBA;p.cColorBits=32;p.cAlphaBits=8;p.cDepthBits=24;
    int format=ChoosePixelFormat(v->dc,&p);
    TRACE("format chosen");
    if(!format || !SetPixelFormat(v->dc,format,&p)){error="No OpenGL pixel format";mk_gpu_destroy(v);return nullptr;}
    TRACE("creating WGL context");v->context=wglCreateContext(v->dc);TRACE("WGL context created");
#else
    v->display=XOpenDisplay(nullptr);
    if(!v->display){error="Cannot open X display";mk_gpu_destroy(v);return nullptr;}
    int attrs[]={GLX_RGBA,GLX_DOUBLEBUFFER,GLX_RED_SIZE,8,GLX_GREEN_SIZE,8,GLX_BLUE_SIZE,8,GLX_DEPTH_SIZE,24,None};
    XVisualInfo* visual=glXChooseVisual(v->display,DefaultScreen(v->display),attrs);
    if(!visual){error="No GLX visual";mk_gpu_destroy(v);return nullptr;}
    v->colormap=XCreateColormap(v->display,RootWindow(v->display,visual->screen),visual->visual,AllocNone);
    XSetWindowAttributes a={};a.colormap=v->colormap;a.border_pixel=0;
    a.event_mask=ExposureMask|ButtonPressMask|ButtonReleaseMask|PointerMotionMask;
    v->window=XCreateWindow(v->display,static_cast<Window>(parent),0,26,1,1,0,visual->depth,InputOutput,
                             visual->visual,CWColormap|CWBorderPixel|CWEventMask,&a);
    v->context=glXCreateContext(v->display,visual,nullptr,True);XFree(visual);
    XMapWindow(v->display,v->window);XSync(v->display,False);
#endif
    TRACE("making context current");
    if(!current(v)){error="Cannot create/make current OpenGL context";mk_gpu_destroy(v);return nullptr;}
    TRACE("current ready");
    const auto* r=glGetString(GL_RENDERER);v->renderer=r?reinterpret_cast<const char*>(r):"Unknown OpenGL renderer";
    glClearColor(21.0f/255,32.0f/255,45.0f/255,1);
    glEnable(GL_DEPTH_TEST);glDepthFunc(GL_LEQUAL);glEnable(GL_ALPHA_TEST);glAlphaFunc(GL_GREATER,0.0f);
    glBlendFunc(GL_SRC_ALPHA,GL_ONE_MINUS_SRC_ALPHA);
    glPixelStorei(GL_UNPACK_ALIGNMENT,1);
    glTexEnvi(GL_TEXTURE_ENV,GL_TEXTURE_ENV_MODE,GL_MODULATE);
#ifdef _WIN32
    using SwapInterval=BOOL(WINAPI*)(int);
    auto proc=wglGetProcAddress("wglSwapIntervalEXT");SwapInterval swap=nullptr;
    static_assert(sizeof proc==sizeof swap);std::memcpy(&swap,&proc,sizeof swap);
    if(swap && reinterpret_cast<uintptr_t>(proc)>3 && reinterpret_cast<uintptr_t>(proc)!=~uintptr_t(0))swap(0);
#else
    using SwapInterval=void(*)(Display*,GLXDrawable,int);
    auto proc=glXGetProcAddress(reinterpret_cast<const GLubyte*>("glXSwapIntervalEXT"));SwapInterval swap=nullptr;
    static_assert(sizeof proc==sizeof swap);std::memcpy(&swap,&proc,sizeof swap);
    const char* extensions=glXQueryExtensionsString(v->display,DefaultScreen(v->display));
    if(swap && extensions && std::strstr(extensions,"GLX_EXT_swap_control"))swap(v->display,v->window,0);
#endif
    TRACE("create complete");return v;
}
API const char* mk_gpu_error(){return error.c_str();}
API void mk_gpu_allow_input(void* h,int enabled){
    auto* v=static_cast<View*>(h);v->interactive=enabled!=0;
    if(!enabled){
        v->input.clear();
        if(v->captured){
            v->captured=false;
            v->drag_button=0;
#ifdef _WIN32
            if(GetCapture()==v->window)ReleaseCapture();
#else
            XUngrabPointer(v->display,CurrentTime);XFlush(v->display);
#endif
        }
    }
}
API void mk_gpu_finish(void* h){if(current(static_cast<View*>(h)))glFinish();}
API int mk_gpu_input(void* h,int* output,int capacity){
    auto* v=static_cast<View*>(h);if(!output || capacity<1)return 0;
#ifndef _WIN32
    while(XPending(v->display)){
        XEvent e;XNextEvent(v->display,&e);Input input={};
        if(e.type==Expose)input={5,0,0,0};
        if(!v->interactive && e.type!=Expose)continue;
        if(e.type==ButtonPress && (e.xbutton.button==Button1 || e.xbutton.button==Button2)){
            input={e.xbutton.button==Button2?6:1,e.xbutton.x,e.xbutton.y+26,0};
            XGrabPointer(v->display,v->window,False,ButtonReleaseMask|PointerMotionMask,GrabModeAsync,GrabModeAsync,None,None,CurrentTime);
            v->captured=true;
            v->drag_button=int(e.xbutton.button);
        }
        if(e.type==ButtonRelease && int(e.xbutton.button)==v->drag_button){input={3,e.xbutton.x,e.xbutton.y+26,0};v->captured=false;v->drag_button=0;XUngrabPointer(v->display,CurrentTime);}
        if(e.type==MotionNotify && v->captured && (e.xmotion.state&(v->drag_button==2?Button2Mask:Button1Mask)))input={2,e.xmotion.x,e.xmotion.y+26,0};
        if(e.type==ButtonPress && (e.xbutton.button==Button4 || e.xbutton.button==Button5))input={4,0,0,e.xbutton.button==Button4?120:-120};
        if(input.type){
            if(input.type==2 && !v->input.empty() && v->input.back().type==2)v->input.back()=input;
            else if(v->input.size()<4096)v->input.push_back(input);
        }
    }
#endif
    int n=std::min(capacity,static_cast<int>(v->input.size()));
    for(int i=0;i<n;i++){const auto& e=v->input[i];output[i*4]=e.type;output[i*4+1]=e.x;output[i*4+2]=e.y;output[i*4+3]=e.delta;}
    v->input.erase(v->input.begin(),v->input.begin()+n);return n;
}
API const char* mk_gpu_renderer(void* h){return static_cast<View*>(h)->renderer.c_str();}
API uintptr_t mk_gpu_window(void* h){
#ifdef _WIN32
    return reinterpret_cast<uintptr_t>(static_cast<View*>(h)->window);
#else
    return static_cast<View*>(h)->window;
#endif
}
API void mk_gpu_show(void* h,int show){
    auto* v=static_cast<View*>(h);
#ifdef _WIN32
    ShowWindow(v->window,show?SW_SHOWNOACTIVATE:SW_HIDE);
#else
    if(show)XMapWindow(v->display,v->window);else XUnmapWindow(v->display,v->window);
    XFlush(v->display);
#endif
}
API int mk_gpu_begin(void* h,int cull){
    auto* v=static_cast<View*>(h);if(!current(v))return 0;
    clear_mesh(v);v->cull=cull!=0;return 1;
}
API int mk_gpu_texture(void* h,int id,int width,int height,const unsigned char* rgba){
    auto* v=static_cast<View*>(h);if(!current(v) || !rgba || width<1 || height<1)return 0;
    GLint max_size=0;glGetIntegerv(GL_MAX_TEXTURE_SIZE,&max_size);
    if(width>max_size || height>max_size || width>4096 || height>4096)return 0;
    GLuint t;glGenTextures(1,&t);glBindTexture(GL_TEXTURE_2D,t);
    glTexParameteri(GL_TEXTURE_2D,GL_TEXTURE_MIN_FILTER,GL_LINEAR);
    glTexParameteri(GL_TEXTURE_2D,GL_TEXTURE_MAG_FILTER,GL_LINEAR);
    glTexParameteri(GL_TEXTURE_2D,GL_TEXTURE_WRAP_S,GL_REPEAT);glTexParameteri(GL_TEXTURE_2D,GL_TEXTURE_WRAP_T,GL_REPEAT);
    glTexImage2D(GL_TEXTURE_2D,0,GL_RGBA,width,height,0,GL_RGBA,GL_UNSIGNED_BYTE,rgba);
    bool transparent=false;
    for(size_t i=3;i<static_cast<size_t>(width)*height*4;i+=4)if(rgba[i]!=0 && rgba[i]!=255){transparent=true;break;}
    v->textures[id]=t;v->alpha[id]=transparent;return glGetError()==GL_NO_ERROR;
}
API int mk_gpu_wraps(void* h,const int* wraps,int triangles){
    auto* v=static_cast<View*>(h);if(!v || triangles<0 || triangles>500000 || (triangles && !wraps))return 0;
    v->wraps.assign(wraps,wraps+triangles);
    for(int& w:v->wraps)if(w<0 || w>8)w=4;
    return 1;
}
API int mk_gpu_env(void* h,const int* env,const float* normals,int triangles){
    auto* v=static_cast<View*>(h);if(!v || triangles<0 || triangles>500000 || (triangles && (!env || !normals)))return 0;
    v->env.assign(env,env+triangles);v->normals.assign(normals,normals+static_cast<size_t>(triangles)*9);
    for(float n:v->normals)if(!std::isfinite(n)){v->env.clear();v->normals.clear();return 0;}
    return 1;
}
API int mk_gpu_blends(void* h,const int* blends,int triangles){
    auto* v=static_cast<View*>(h);if(!v || triangles<0 || triangles>500000 || (triangles && !blends))return 0;
    v->blends.assign(blends,blends+triangles);
    for(int& b:v->blends)if(b<0 || b>63)b=-1;
    return 1;
}
API int mk_gpu_colours(void* h,const unsigned char* colours,int triangles){
    auto* v=static_cast<View*>(h);if(!v || triangles<0 || triangles>500000 || (triangles && !colours))return 0;
    v->colours.assign(colours,colours+static_cast<size_t>(triangles)*12);return 1;
}
static const int kAlphaBlend=4*8+5;   // source alpha, inverse source alpha: the texture's own alpha decides (-1)
static void apply_blend(int blend){
    // GX blend factors (GXSetBlendMode) as GL factors: the source "colour" is the destination colour, the destination
    // "colour" the source colour.
    static const GLenum src[8]={GL_ZERO,GL_ONE,GL_DST_COLOR,GL_ONE_MINUS_DST_COLOR,GL_SRC_ALPHA,GL_ONE_MINUS_SRC_ALPHA,
                                GL_DST_ALPHA,GL_ONE_MINUS_DST_ALPHA};
    static const GLenum dst[8]={GL_ZERO,GL_ONE,GL_SRC_COLOR,GL_ONE_MINUS_SRC_COLOR,GL_SRC_ALPHA,GL_ONE_MINUS_SRC_ALPHA,
                                GL_DST_ALPHA,GL_ONE_MINUS_DST_ALPHA};
    if(blend<0)blend=kAlphaBlend;
    glBlendFunc(src[blend/8],dst[blend%8]);
}
static void env_begin(){
    glEnable(GL_TEXTURE_GEN_S);glEnable(GL_TEXTURE_GEN_T);
    glTexGeni(GL_S,GL_TEXTURE_GEN_MODE,GL_NORMAL_MAP);glTexGeni(GL_T,GL_TEXTURE_GEN_MODE,GL_NORMAL_MAP);
    glMatrixMode(GL_TEXTURE);glLoadIdentity();glTranslatef(0.5f,0.5f,0);glScalef(-0.5f,-0.5f,1);glMatrixMode(GL_MODELVIEW);
}
static void env_end(){
    glDisable(GL_TEXTURE_GEN_S);glDisable(GL_TEXTURE_GEN_T);
    glMatrixMode(GL_TEXTURE);glLoadIdentity();glMatrixMode(GL_MODELVIEW);
}
API void mk_gpu_camera(void* h,float x,float y,float z,float clip,float fov,float distance){
    auto* v=static_cast<View*>(h);v->target[0]=x;v->target[1]=y;v->target[2]=z;v->clip=clip>0?clip:0;
    v->fov=(fov>0 && fov<3.0f)?fov:0;v->distance=(distance>0 && std::isfinite(distance))?distance:1;
}
API int mk_gpu_mesh(void* h,const float* vertices,int count,const int* faces,const int* textures,const float* uv,int triangles){
    auto* v=static_cast<View*>(h);if(!current(v) || count<0 || count>250000 || triangles<0 || triangles>500000)return 0;
    {
        int major=1,minor=1;const char* version=reinterpret_cast<const char*>(glGetString(GL_VERSION));
        if(version && std::sscanf(version,"%d.%d",&major,&minor)==2)v->gl_version=major*10+std::min(minor,9);
    }
    const bool wrapped=static_cast<int>(v->wraps.size())==triangles;
    const bool mapped=v->gl_version>=13 && static_cast<int>(v->env.size())==triangles;
    const bool blended=static_cast<int>(v->blends.size())==triangles;
    const bool coloured=v->colours.size()==static_cast<size_t>(triangles)*12;
    v->triangles.reserve(triangles);
    for(int f=0;f<triangles;f++){
        Triangle t={};t.texture=textures[f];t.wrap=wrapped?v->wraps[f]:4;t.env=mapped && v->env[f];
        t.blend=blended?v->blends[f]:-1;
        const bool grey=!coloured && v->textures.find(t.texture)==v->textures.end();
        if(coloured && t.blend==kAlphaBlend){   // see-through by its vertex colours
            for(int k=0;k<3;k++)if(v->colours[static_cast<size_t>(f)*12+k*4+3]<255)t.faded=1;
        }
        const bool opaque=t.blend<0;   // the game does not blend: the alpha of the colours has no effect
        if(t.blend==kAlphaBlend)t.blend=-1;
        for(int k=0;k<3;k++){
            int i=faces[f*3+k];if(i<0 || i>=count)return 0;
            const float* n=t.env?&v->normals[static_cast<size_t>(f)*9+k*3]:nullptr;
            t.v[k]={vertices[i*3],vertices[i*3+1],vertices[i*3+2],uv[f*6+k*2],uv[f*6+k*2+1],n?n[0]:0,n?n[1]:0,n?n[2]:1,{255,255,255,255}};
            for(int c=0;c<4;c++)t.v[k].c[c]=coloured?v->colours[static_cast<size_t>(f)*12+k*4+c]:(grey && c<3)?148:255;
            if(opaque)t.v[k].c[3]=255;
            const auto& p=t.v[k];
            if(!std::isfinite(p.x)||!std::isfinite(p.y)||!std::isfinite(p.z)||!std::isfinite(p.u)||!std::isfinite(p.v))return 0;
        }
        v->triangles.push_back(t);
    }
    v->wraps.clear();v->env.clear();v->normals.clear();v->blends.clear();v->colours.clear();
    std::map<std::pair<int,int>,std::vector<Triangle>> groups;   // key: texture, wrap + 9 * env
    for(const auto& t:v->triangles){
        // Blended faces: the game's own blend (additive glow, multiply...) or, for the standard alpha blend, a texture
        // with partial alpha; they draw after the opaque ones, back to front, without writing depth.
        if(t.blend>=0 || t.faded || v->alpha[t.texture])v->transparent.push_back(t);else groups[{t.texture,t.wrap+9*t.env}].push_back(t);
    }
    v->opaque=glGenLists(1);if(!v->opaque)return 0;
    glNewList(v->opaque,GL_COMPILE);
    for(const auto& group:groups){
        const auto found=v->textures.find(group.first.first);
        if(found==v->textures.end())glDisable(GL_TEXTURE_2D);
        else{glEnable(GL_TEXTURE_2D);glBindTexture(GL_TEXTURE_2D,found->second);apply_wrap(v,group.first.second%9);}
        const bool env=group.first.second>=9 && found!=v->textures.end();
        if(env)env_begin();
        glBegin(GL_TRIANGLES);
        for(const auto& t:group.second)for(const auto& p:t.v){glColor4ubv(p.c);glTexCoord2f(p.u,p.v);glNormal3f(p.nx,p.ny,p.nz);glVertex3f(p.x,p.y,p.z);}
        glEnd();
        if(env)env_end();
    }
    glEndList();return glGetError()==GL_NO_ERROR;
}
API void mk_gpu_pan(void* h,float x,float y){
    auto* v=static_cast<View*>(h);v->pan_x=x;v->pan_y=y;
}
API int mk_gpu_draw(void* h,int width,int height,float yaw,float pitch,float zoom){
    auto* v=static_cast<View*>(h);if(!current(v) || width<1 || height<1)return 0;
    v->yaw=yaw;v->pitch=pitch;v->zoom=zoom;
    if(v->width!=width || v->height!=height){
#ifdef _WIN32
    SetWindowPos(v->window,nullptr,0,26,width,height,SWP_NOZORDER|SWP_NOACTIVATE);
#else
    XMoveResizeWindow(v->display,v->window,0,26,width,height);
#endif
    v->width=width;v->height=height;
    }
    glViewport(0,0,width,height);glClear(GL_COLOR_BUFFER_BIT|GL_DEPTH_BUFFER_BIT);
    glMatrixMode(GL_PROJECTION);glLoadIdentity();
    const float eye=v->distance/std::max(zoom,1e-4f);
    if(v->fov>0){
        // Perspective (spawn-area view): the eye orbits the target at `eye`; the near plane drops what lies more
        // than `clip` in front of the target (walls behind the players), else a small fraction of the distance.
        const float near_plane=v->clip>0?std::max(eye-v->clip,eye*0.01f):eye*0.01f;
        const float top=near_plane*std::tan(v->fov/2),right=top*width/height;
        glFrustum(-right,right,-top,top,near_plane,eye+40.0f);
    }else{
        float scale=std::min(width,height)*0.8f*zoom;
        // Near plane: the whole model, or only what lies within `clip` in front of the target.
        glOrtho(-width/(2*scale),width/(2*scale),-height/(2*scale),height/(2*scale),v->clip>0?-v->clip:-20,20);
    }
    glMatrixMode(GL_MODELVIEW);glLoadIdentity();
    glTranslatef(v->pan_x,-v->pan_y,v->fov>0?-eye:0);
    glRotatef(pitch*57.2957795f,1,0,0);glRotatef(yaw*57.2957795f,0,1,0);
    glTranslatef(-v->target[0],-v->target[1],-v->target[2]);
    if(v->cull){glEnable(GL_CULL_FACE);glCullFace(GL_BACK);glFrontFace(GL_CCW);}else glDisable(GL_CULL_FACE);
    glEnable(GL_DEPTH_TEST);glDepthMask(GL_TRUE);glDisable(GL_BLEND);
    if(v->opaque)glCallList(v->opaque);
    if(!v->transparent.empty()){
        const float sy=std::sin(yaw),cy=std::cos(yaw),sp=std::sin(pitch),cp=std::cos(pitch);
        auto depth=[&](const Triangle& t){float z=0;for(const auto& p:t.v)z+=p.y*sp+(p.z*cy-p.x*sy)*cp;return z;};
        std::sort(v->transparent.begin(),v->transparent.end(),[&](const Triangle& a,const Triangle& b){return depth(a)<depth(b);});
        glEnable(GL_BLEND);glDepthMask(GL_FALSE);glEnable(GL_TEXTURE_2D);
        for(const auto& t:v->transparent){
            const auto found=v->textures.find(t.texture);
            if(found==v->textures.end())glDisable(GL_TEXTURE_2D);
            else{glEnable(GL_TEXTURE_2D);glBindTexture(GL_TEXTURE_2D,found->second);apply_wrap(v,t.wrap);}
            apply_blend(t.blend);
            if(t.env)env_begin();
            glBegin(GL_TRIANGLES);
            for(const auto& p:t.v){glColor4ubv(p.c);glTexCoord2f(p.u,p.v);glNormal3f(p.nx,p.ny,p.nz);glVertex3f(p.x,p.y,p.z);}glEnd();
            if(t.env)env_end();
        }
        apply_blend(-1);glDepthMask(GL_TRUE);glDisable(GL_BLEND);
    }
    // Orientation gizmo, including stroke labels, entirely on the GPU surface.
    glDisable(GL_TEXTURE_2D);glDisable(GL_DEPTH_TEST);glDisable(GL_CULL_FACE);
    glMatrixMode(GL_PROJECTION);glLoadIdentity();glOrtho(0,width,0,height,-1,1);
    glMatrixMode(GL_MODELVIEW);glLoadIdentity();glLineWidth(2);
    const float sy=std::sin(yaw),cy=std::cos(yaw),sp=std::sin(pitch),cp=std::cos(pitch);
    const float axes[3][3]={{.25f,0,0},{0,.25f,0},{0,0,.25f}};
    const float colors[3][3]={{.94f,.45f,.45f},{.55f,.87f,.53f},{.47f,.65f,1}};
    const float glyphs[3][12]={{0,0,6,8,0,8,6,0,0,0,0,0},{0,8,3,4,6,8,3,4,3,4,3,0},{0,8,6,8,6,8,0,0,0,0,6,0}};
    for(int a=0;a<3;a++){
        float x=axes[a][0]*cy+axes[a][2]*sy,z=axes[a][2]*cy-axes[a][0]*sy;
        float ex=55+x*100,ey=55+(axes[a][1]*cp-z*sp)*100;
        glColor3fv(colors[a]);glBegin(GL_LINES);glVertex2f(55,55);glVertex2f(ex,ey);
        for(int p=0;p<(a==0?8:12);p+=2)glVertex2f(ex+6+glyphs[a][p],ey+glyphs[a][p+1]);
        glEnd();
    }
    if(v->capture){
        glReadBuffer(GL_BACK);glPixelStorei(GL_PACK_ALIGNMENT,1);
        glReadPixels(0,0,width,height,GL_RGB,GL_UNSIGNED_BYTE,v->capture);
    }
#ifdef _WIN32
    SwapBuffers(v->dc);
#else
    glXSwapBuffers(v->display,v->window);
#endif
    return glGetError()==GL_NO_ERROR;
}
// Test-only pre-swap readback: GLX compositors need not retain a readable front
// buffer. Interactive rendering never reads pixels back.
API int mk_gpu_pixels(void* h,unsigned char* rgb){
    auto* v=static_cast<View*>(h);if(!current(v)||!rgb)return 0;
    v->capture=rgb;int result=mk_gpu_draw(h,v->width,v->height,v->yaw,v->pitch,v->zoom);v->capture=nullptr;return result;
}
