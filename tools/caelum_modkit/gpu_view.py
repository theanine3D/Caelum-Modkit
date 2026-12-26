"""Small UI-thread binding to the native embedded GPU surface (Windows/GLX)."""
from array import array
import ctypes as C
import os
from pathlib import Path

_library=None


def library():
    global _library
    if _library is None:
        path=Path(__file__).parent/'bin'/('gpu_view.dll' if os.name=='nt' else 'libgpu_view.so')
        lib=C.CDLL(str(path))
        signatures={
            'create':(C.c_void_p,[C.c_size_t]),'destroy':(None,[C.c_void_p]),
            'error':(C.c_char_p,[]),'renderer':(C.c_char_p,[C.c_void_p]),
            'window':(C.c_size_t,[C.c_void_p]),
            'input':(C.c_int,[C.c_void_p,C.c_void_p,C.c_int]),
            'finish':(None,[C.c_void_p]),
            'allow_input':(None,[C.c_void_p,C.c_int]),
            'show':(None,[C.c_void_p,C.c_int]),
            'begin':(C.c_int,[C.c_void_p,C.c_int]),
            'texture':(C.c_int,[C.c_void_p,C.c_int,C.c_int,C.c_int,C.c_void_p]),
            'mesh':(C.c_int,[C.c_void_p,C.c_void_p,C.c_int,C.c_void_p,C.c_void_p,C.c_void_p,C.c_int]),
            'draw':(C.c_int,[C.c_void_p,C.c_int,C.c_int,C.c_float,C.c_float,C.c_float]),
            'pan':(None,[C.c_void_p,C.c_float,C.c_float]),
            'pixels':(C.c_int,[C.c_void_p,C.c_void_p]),
            'wraps':(C.c_int,[C.c_void_p,C.c_void_p,C.c_int]),
            'camera':(None,[C.c_void_p,C.c_float,C.c_float,C.c_float,C.c_float,C.c_float,C.c_float])}
        for name,(restype,args) in signatures.items():
            fn=getattr(lib,'mk_gpu_'+name);fn.restype=restype;fn.argtypes=args
        if hasattr(lib,'mk_gpu_env'):   # environment-mapped faces (a library built before 0.6.96 lacks it)
            lib.mk_gpu_env.restype=C.c_int;lib.mk_gpu_env.argtypes=[C.c_void_p,C.c_void_p,C.c_void_p,C.c_int]
        if hasattr(lib,'mk_gpu_blends'):   # per-face game blend (a library built before 0.7.7 lacks it)
            lib.mk_gpu_blends.restype=C.c_int;lib.mk_gpu_blends.argtypes=[C.c_void_p,C.c_void_p,C.c_int]
        if hasattr(lib,'mk_gpu_colours'):   # vertex colours (a library built before 1.1.4's rebuild of 2026-12-26 lacks it)
            lib.mk_gpu_colours.restype=C.c_int;lib.mk_gpu_colours.argtypes=[C.c_void_p,C.c_void_p,C.c_int]
        _library=lib
    return _library


def pointer(values):
    return (C.c_char*(len(values)*values.itemsize)).from_buffer(values)


class GpuView:
    def __init__(self,parent):
        self.lib=library();self.handle=self.lib.mk_gpu_create(parent)
        if not self.handle:
            raise RuntimeError(self.lib.mk_gpu_error().decode('utf-8','replace'))
        self.renderer=self.lib.mk_gpu_renderer(self.handle).decode('utf-8','replace')
        self.accelerated=not any(s in self.renderer.lower() for s in ('gdi generic','llvmpipe','softpipe','software','basic render','warp'))
        self.width=self.height=1

    def close(self):
        if self.handle:
            self.lib.mk_gpu_destroy(self.handle);self.handle=None

    def show(self,visible):
        self.lib.mk_gpu_show(self.handle,int(visible))

    def inputs(self):
        data=(C.c_int*(128*4))()
        count=self.lib.mk_gpu_input(self.handle,data,128)
        return [tuple(data[i*4:i*4+4]) for i in range(count)]

    def allow_input(self,enabled):
        self.lib.mk_gpu_allow_input(self.handle,int(enabled))

    def load(self,mesh,vertices):
        faces=mesh.get('faces',[])
        if len(vertices)>250000 or len(faces)>500000 or any(len(v)!=3 for v in vertices) or any(len(f)!=3 for f in faces):
            raise ValueError('Invalid preview geometry dimensions')
        if not self.lib.mk_gpu_begin(self.handle,int(mesh.get('cull',True))):
            raise RuntimeError('Cannot reset GPU preview')
        total=0
        for index,image in mesh.get('textures',{}).items():
            total+=image.width*image.height*4
            if total>256*1024*1024:raise ValueError('Preview textures exceed 256 MiB GPU upload budget')
            image=image.convert('RGBA')
            if not self.lib.mk_gpu_texture(self.handle,index,image.width,image.height,image.tobytes()):
                raise RuntimeError('Cannot upload preview texture')
        uv=mesh.get('uvs') or [None]*len(faces)
        textures=mesh.get('face_textures') or [None]*len(faces)
        positions=array('f',(n for v in vertices for n in v))
        indices=array('i',(i for f in faces for i in f))
        material=array('i',(t if t is not None and u and None not in u else -1 for t,u in zip(textures,uv)))
        coords=array('f',(n for u in uv for pair in (u if u and None not in u else ((0,0),)*3) for n in pair))
        if len(material)!=len(faces) or len(coords)!=len(faces)*6:
            raise ValueError('Invalid preview UV/material counts')
        # Per face how the game wraps its texture (S*3+T; 0 clamp, 1 repeat, 2 mirror), model_export.preview_mesh.
        wraps=mesh.get('face_wraps') or [(1,1)]*len(faces)
        codes=array('i',(w[0]*3+w[1] if w and len(w)==2 and all(c in (0,1,2) for c in w) else 4 for w in wraps))
        if len(codes)!=len(faces) or not self.lib.mk_gpu_wraps(self.handle,pointer(codes),len(codes)):
            raise RuntimeError('Cannot upload preview texture wraps')
        # Environment-mapped faces (model_export.preview_mesh face_env / normals): the GPU makes their UVs from the
        # view-space normal each frame, as the game does (gpu_view.cpp env_begin).
        env=mesh.get('face_env')
        if env and hasattr(self.lib,'mk_gpu_env') and len(env)==len(faces):
            flags=array('i',(1 if e else 0 for e in env))
            normals=array('f',(c for e,n in zip(env,mesh.get('normals') or [None]*len(faces))
                               for corner in (n if e and n else ((0,0,1),)*3) for c in corner))
            if len(normals)==len(faces)*9:
                self.lib.mk_gpu_env(self.handle,pointer(flags),pointer(normals),len(faces))
        # How the game blends each face (model_export.preview_mesh face_blend: GX source and destination factor, or
        # None): additive glow (Kireek's eyes), multiply... drawn with those factors (gpu_view.cpp apply_blend).
        blends=mesh.get('face_blend')
        if blends and hasattr(self.lib,'mk_gpu_blends') and len(blends)==len(faces):
            codes=array('i',(b[0]*8+b[1] if b and len(b)==2 and all(0<=c<=7 for c in b) else -1 for b in blends))
            self.lib.mk_gpu_blends(self.handle,pointer(codes),len(codes))
        # Vertex colours the game multiplies the texture by (model_export.preview_mesh face_colours: RGBA per corner).
        colours=mesh.get('face_colours')
        if colours and hasattr(self.lib,'mk_gpu_colours') and len(colours)==len(faces)*12:
            self.lib.mk_gpu_colours(self.handle,pointer(colours),len(faces))
        if not self.lib.mk_gpu_mesh(self.handle,pointer(positions),len(vertices),pointer(indices),pointer(material),pointer(coords),len(faces)):
            raise RuntimeError('Cannot upload preview mesh')

    def draw(self,width,height,yaw,pitch,zoom,pan_x=0,pan_y=0,target=(0,0,0),clip=0,fov=0,distance=1):
        self.lib.mk_gpu_pan(self.handle,pan_x,pan_y)
        self.lib.mk_gpu_camera(self.handle,*target,clip,fov,distance)
        self.width,self.height=width,height
        if not self.lib.mk_gpu_draw(self.handle,width,height,yaw,pitch,zoom):
            raise RuntimeError('Cannot draw GPU preview')

    def image(self):
        from PIL import Image
        buf=C.create_string_buffer(self.width*self.height*3)
        if not self.lib.mk_gpu_pixels(self.handle,buf):raise RuntimeError('Cannot read GPU preview')
        return Image.frombytes('RGB',(self.width,self.height),buf.raw).transpose(getattr(Image,'Transpose',Image).FLIP_TOP_BOTTOM)
