"""Put a picture on the system clipboard (Textures / Cards tab: Export -> Copy to Clipboard).

Windows: two formats in one clipboard change, as Caelum's snapshot copy does (pso_snapshot_feedback.cpp, CF_DIB):
CF_DIB, a 32-bit bottom-up BI_RGB bitmap every program pastes (Windows makes CF_BITMAP from it), and the registered
"PNG" format with the PNG file, which keeps the alpha channel for programs that read it (GIMP, Krita, Paint.NET,
Photoshop, LibreOffice, browsers). Linux: the PNG as image/png through wl-copy (Wayland) or xclip (X11); both keep
serving the clipboard from the background after the call returns.
"""
import io
import os
import shutil
import subprocess
import sys
import time

from .formats import FormatError


def png_bytes(image):
    buffer = io.BytesIO();image.save(buffer, format='PNG');return buffer.getvalue()


def dib_bytes(image):
    """CF_DIB: BITMAPINFOHEADER (40 bytes, 32 bits, BI_RGB, positive height = bottom-up rows) and BGRA rows."""
    import struct
    from PIL import Image
    rgba = image.convert('RGBA')
    rows = rgba.transpose(getattr(Image, 'Transpose', Image).FLIP_TOP_BOTTOM).tobytes('raw', 'BGRA')
    header = struct.pack('<IiiHHIIiiII', 40, rgba.width, rgba.height, 1, 32, 0, len(rows), 2835, 2835, 0, 0)
    return header + rows


def copy(image, owner=0):
    """Put `image` (PIL) on the clipboard; owner: a window handle (Windows) or 0. Raises FormatError on failure."""
    if image is None:
        raise FormatError('There is no picture in the 2D preview to copy')
    image = image.convert('RGBA')
    if sys.platform == 'win32':
        _copy_windows(image, owner)
    else:
        _copy_linux(png_bytes(image))


def _copy_windows(image, owner):
    import ctypes
    from ctypes import wintypes
    user32 = ctypes.WinDLL('user32', use_last_error=True)
    kernel32 = ctypes.WinDLL('kernel32', use_last_error=True)
    user32.OpenClipboard.argtypes = [wintypes.HWND];user32.OpenClipboard.restype = wintypes.BOOL
    user32.EmptyClipboard.restype = wintypes.BOOL
    user32.SetClipboardData.argtypes = [wintypes.UINT, wintypes.HANDLE];user32.SetClipboardData.restype = wintypes.HANDLE
    user32.RegisterClipboardFormatW.argtypes = [wintypes.LPCWSTR];user32.RegisterClipboardFormatW.restype = wintypes.UINT
    user32.CloseClipboard.restype = wintypes.BOOL
    kernel32.GlobalAlloc.argtypes = [wintypes.UINT, ctypes.c_size_t];kernel32.GlobalAlloc.restype = wintypes.HGLOBAL
    kernel32.GlobalLock.argtypes = [wintypes.HGLOBAL];kernel32.GlobalLock.restype = ctypes.c_void_p
    kernel32.GlobalUnlock.argtypes = [wintypes.HGLOBAL]
    kernel32.GlobalFree.argtypes = [wintypes.HGLOBAL]
    GMEM_MOVEABLE, CF_DIB = 0x0002, 8
    png = user32.RegisterClipboardFormatW('PNG')

    def block(data):
        handle = kernel32.GlobalAlloc(GMEM_MOVEABLE, len(data))
        if not handle:raise FormatError('Not enough memory for the clipboard picture')
        pointer = kernel32.GlobalLock(handle)
        if not pointer:
            kernel32.GlobalFree(handle);raise FormatError('Cannot lock clipboard memory')
        ctypes.memmove(pointer, data, len(data));kernel32.GlobalUnlock(handle)
        return handle

    for _ in range(20):   # another program may hold the clipboard for a moment
        if user32.OpenClipboard(owner or None):
            break
        time.sleep(0.05)
    else:
        raise FormatError('The clipboard is in use by another program; try again')
    try:
        if not user32.EmptyClipboard():raise FormatError('Cannot empty the clipboard')
        for kind, data in ((CF_DIB, dib_bytes(image)), (png, png_bytes(image))):
            if not kind:continue
            handle = block(data)
            if not user32.SetClipboardData(kind, handle):   # on success the clipboard owns the memory
                kernel32.GlobalFree(handle);raise FormatError('Cannot put the picture on the clipboard')
    finally:
        user32.CloseClipboard()


def linux_tool():
    """The command that puts image/png on the clipboard here, else None."""
    if os.environ.get('WAYLAND_DISPLAY') and shutil.which('wl-copy'):
        return ['wl-copy', '--type', 'image/png']
    if os.environ.get('DISPLAY') and shutil.which('xclip'):
        return ['xclip', '-selection', 'clipboard', '-t', 'image/png', '-i']
    return None


def _copy_linux(png):
    command = linux_tool()
    if command is None:
        raise FormatError('Copying pictures needs wl-copy (Wayland, package wl-clipboard) or xclip (X11)')
    try:
        # Both tools stay in the background serving the clipboard; their output is not kept, so nothing waits on it.
        done = subprocess.run(command, input=png, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=10,
                              start_new_session=True)
    except (OSError, subprocess.TimeoutExpired) as error:
        raise FormatError(f'{command[0]} failed: {error}') from error
    if done.returncode:
        raise FormatError(f'{command[0]} failed (exit code {done.returncode})')
