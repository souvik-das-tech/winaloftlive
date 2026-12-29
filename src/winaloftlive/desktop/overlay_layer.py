"""Small click-through pictures above every window: the blue pointer and the numbers.

They are layered Win32 windows with per-pixel alpha. They take no clicks and no focus, and
Windows leaves them out of every capture, so Gemini sees the screen as it is.
"""

import ctypes
import logging
import os
from ctypes import wintypes
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageFont

logger = logging.getLogger(__name__)

RIPPLE_SIZE = 96
RIPPLE_FRAMES = 9
_FONT_DIR = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts"
_SW_HIDE = 0
_WDA_EXCLUDEFROMCAPTURE = 0x00000011

_user32 = ctypes.WinDLL("user32", use_last_error=True)
_gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
_kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

_WS_POPUP = 0x80000000
_WS_EX_LAYERED = 0x00080000
_WS_EX_TRANSPARENT = 0x00000020
_WS_EX_TOPMOST = 0x00000008
_WS_EX_TOOLWINDOW = 0x00000080
_WS_EX_NOACTIVATE = 0x08000000
_ULW_ALPHA = 0x00000002
_AC_SRC_OVER = 0x00
_AC_SRC_ALPHA = 0x01
_BI_RGB = 0
_DIB_RGB_COLORS = 0
_SW_SHOWNA = 8
_HWND_TOPMOST = -1
_SWP_NOSIZE = 0x0001
_SWP_NOMOVE = 0x0002
_SWP_NOACTIVATE = 0x0010
_SWP_SHOWWINDOW = 0x0040
_PM_REMOVE = 0x0001
_WM_DESTROY = 0x0002


class _POINT(ctypes.Structure):
    _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]


class _SIZE(ctypes.Structure):
    _fields_ = [("cx", ctypes.c_long), ("cy", ctypes.c_long)]


class _BLENDFUNCTION(ctypes.Structure):
    _fields_ = [
        ("BlendOp", ctypes.c_byte),
        ("BlendFlags", ctypes.c_byte),
        ("SourceConstantAlpha", ctypes.c_byte),
        ("AlphaFormat", ctypes.c_byte),
    ]


class _BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [
        ("biSize", ctypes.c_uint32),
        ("biWidth", ctypes.c_long),
        ("biHeight", ctypes.c_long),
        ("biPlanes", ctypes.c_uint16),
        ("biBitCount", ctypes.c_uint16),
        ("biCompression", ctypes.c_uint32),
        ("biSizeImage", ctypes.c_uint32),
        ("biXPelsPerMeter", ctypes.c_long),
        ("biYPelsPerMeter", ctypes.c_long),
        ("biClrUsed", ctypes.c_uint32),
        ("biClrImportant", ctypes.c_uint32),
    ]


class _BITMAPINFO(ctypes.Structure):
    _fields_ = [
        ("bmiHeader", _BITMAPINFOHEADER),
        ("bmiColors", ctypes.c_uint32 * 3),
    ]


# LRESULT is signed pointer-sized integer on Windows (use c_ssize_t for x64).
_LRESULT = ctypes.c_ssize_t

_WNDPROC = ctypes.WINFUNCTYPE(
    _LRESULT,
    wintypes.HWND,
    ctypes.c_uint,
    wintypes.WPARAM,
    wintypes.LPARAM,
)


class _WNDCLASSEX(ctypes.Structure):
    _fields_ = [
        ("cbSize", ctypes.c_uint),
        ("style", ctypes.c_uint),
        ("lpfnWndProc", _WNDPROC),
        ("cbClsExtra", ctypes.c_int),
        ("cbWndExtra", ctypes.c_int),
        ("hInstance", wintypes.HINSTANCE),
        ("hIcon", wintypes.HICON),
        ("hCursor", wintypes.HANDLE),
        ("hbrBackground", wintypes.HBRUSH),
        ("lpszMenuName", wintypes.LPCWSTR),
        ("lpszClassName", wintypes.LPCWSTR),
        ("hIconSm", wintypes.HICON),
    ]


_user32.CreateWindowExW.restype = wintypes.HWND
_user32.CreateWindowExW.argtypes = [
    wintypes.DWORD,
    wintypes.LPCWSTR,
    wintypes.LPCWSTR,
    wintypes.DWORD,
    ctypes.c_int,
    ctypes.c_int,
    ctypes.c_int,
    ctypes.c_int,
    wintypes.HWND,
    wintypes.HMENU,
    wintypes.HINSTANCE,
    wintypes.LPVOID,
]
_user32.RegisterClassExW.restype = ctypes.c_ushort
_user32.RegisterClassExW.argtypes = [ctypes.POINTER(_WNDCLASSEX)]
_user32.UnregisterClassW.argtypes = [wintypes.LPCWSTR, wintypes.HINSTANCE]
_user32.UnregisterClassW.restype = wintypes.BOOL
_kernel32.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]
_kernel32.GetModuleHandleW.restype = wintypes.HMODULE
_user32.DefWindowProcW.restype = _LRESULT
_user32.DefWindowProcW.argtypes = [
    wintypes.HWND,
    ctypes.c_uint,
    wintypes.WPARAM,
    wintypes.LPARAM,
]
_user32.GetDC.restype = wintypes.HDC
_user32.GetDC.argtypes = [wintypes.HWND]
_user32.ReleaseDC.restype = ctypes.c_int
_user32.ReleaseDC.argtypes = [wintypes.HWND, wintypes.HDC]
_user32.UpdateLayeredWindow.restype = wintypes.BOOL
_user32.UpdateLayeredWindow.argtypes = [
    wintypes.HWND,
    wintypes.HDC,
    ctypes.POINTER(_POINT),
    ctypes.POINTER(_SIZE),
    wintypes.HDC,
    ctypes.POINTER(_POINT),
    wintypes.COLORREF,
    ctypes.POINTER(_BLENDFUNCTION),
    wintypes.DWORD,
]
_user32.DestroyWindow.argtypes = [wintypes.HWND]
_user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
_user32.SetWindowPos.argtypes = [
    wintypes.HWND,
    wintypes.HWND,
    ctypes.c_int,
    ctypes.c_int,
    ctypes.c_int,
    ctypes.c_int,
    ctypes.c_uint,
]
_gdi32.CreateCompatibleDC.restype = wintypes.HDC
_gdi32.CreateCompatibleDC.argtypes = [wintypes.HDC]
_gdi32.CreateDIBSection.restype = wintypes.HBITMAP
_gdi32.CreateDIBSection.argtypes = [
    wintypes.HDC,
    ctypes.POINTER(_BITMAPINFO),
    wintypes.UINT,
    ctypes.POINTER(ctypes.c_void_p),
    wintypes.HANDLE,
    wintypes.DWORD,
]
_gdi32.SelectObject.restype = wintypes.HGDIOBJ
_gdi32.SelectObject.argtypes = [wintypes.HDC, wintypes.HGDIOBJ]
_gdi32.DeleteObject.argtypes = [wintypes.HGDIOBJ]
_gdi32.DeleteDC.argtypes = [wintypes.HDC]
_user32.SetWindowDisplayAffinity.argtypes = [wintypes.HWND, wintypes.DWORD]
_user32.SetWindowDisplayAffinity.restype = wintypes.BOOL
_user32.IsWindowVisible.argtypes = [wintypes.HWND]
_user32.IsWindowVisible.restype = wintypes.BOOL


@_WNDPROC
def _wnd_proc(hwnd: int | None, msg: int, wparam: int, lparam: int) -> int:
    # ctypes hands a NULL HWND (c_void_p) to the callback as None.
    if msg == _WM_DESTROY:
        _user32.PostQuitMessage(0)
        return 0
    return _user32.DefWindowProcW(hwnd, msg, wparam, lparam)


def _create_layered_window(
    class_name: str, x: int, y: int, w: int, h: int
) -> tuple[int, int | None]:
    # HWND/HMODULE restypes are c_void_p, so NULL comes back as None. The HWND
    # is checked below; the module handle is only passed back to Win32.
    h_instance = _kernel32.GetModuleHandleW(None)
    wc = _WNDCLASSEX()
    wc.cbSize = ctypes.sizeof(_WNDCLASSEX)
    wc.style = 0
    wc.lpfnWndProc = _wnd_proc
    wc.cbClsExtra = 0
    wc.cbWndExtra = 0
    wc.hInstance = h_instance
    wc.hIcon = None
    wc.hCursor = None
    wc.hbrBackground = None
    wc.lpszMenuName = None
    wc.lpszClassName = class_name
    wc.hIconSm = None

    atom = _user32.RegisterClassExW(ctypes.byref(wc))
    if not atom:
        raise OSError(f"RegisterClassExW failed: {ctypes.get_last_error()}")

    ex_style = (
        _WS_EX_LAYERED | _WS_EX_TRANSPARENT | _WS_EX_TOPMOST | _WS_EX_TOOLWINDOW | _WS_EX_NOACTIVATE
    )
    hwnd = _user32.CreateWindowExW(
        ex_style,
        class_name,
        "WinAloftLive",
        _WS_POPUP,
        x,
        y,
        w,
        h,
        None,
        None,
        h_instance,
        None,
    )
    if not hwnd:
        _user32.UnregisterClassW(class_name, h_instance)
        raise OSError(f"CreateWindowExW failed: {ctypes.get_last_error()}")
    return hwnd, h_instance


def _push_bitmap(
    hwnd: int, x: int, y: int, w: int, h: int, bgra: bytes, *, opacity: int = 255
) -> None:
    """Upload premultiplied pixels with optional whole-window opacity."""
    screen_dc = _user32.GetDC(None)
    if not screen_dc:
        raise OSError("GetDC failed")
    try:
        mem_dc = _gdi32.CreateCompatibleDC(screen_dc)
        if not mem_dc:
            raise OSError("CreateCompatibleDC failed")
        try:
            bmi = _BITMAPINFO()
            bmi.bmiHeader.biSize = ctypes.sizeof(_BITMAPINFOHEADER)
            bmi.bmiHeader.biWidth = w
            bmi.bmiHeader.biHeight = -h  # top-down DIB
            bmi.bmiHeader.biPlanes = 1
            bmi.bmiHeader.biBitCount = 32
            bmi.bmiHeader.biCompression = _BI_RGB

            bits_ptr = ctypes.c_void_p()
            hbm = _gdi32.CreateDIBSection(
                screen_dc,
                ctypes.byref(bmi),
                _DIB_RGB_COLORS,
                ctypes.byref(bits_ptr),
                None,
                0,
            )
            if not hbm:
                raise OSError("CreateDIBSection failed")
            try:
                ctypes.memmove(bits_ptr, bgra, len(bgra))
                old_bmp = _gdi32.SelectObject(mem_dc, hbm)
                try:
                    pos = _POINT(x, y)
                    size = _SIZE(w, h)
                    src_pos = _POINT(0, 0)
                    blend = _BLENDFUNCTION(_AC_SRC_OVER, 0, opacity, _AC_SRC_ALPHA)
                    ok = _user32.UpdateLayeredWindow(
                        hwnd,
                        screen_dc,
                        ctypes.byref(pos),
                        ctypes.byref(size),
                        mem_dc,
                        ctypes.byref(src_pos),
                        0,
                        ctypes.byref(blend),
                        _ULW_ALPHA,
                    )
                    if not ok:
                        raise OSError(f"UpdateLayeredWindow failed: {ctypes.get_last_error()}")
                finally:
                    _gdi32.SelectObject(mem_dc, old_bmp)
            finally:
                _gdi32.DeleteObject(hbm)
        finally:
            _gdi32.DeleteDC(mem_dc)
    finally:
        _user32.ReleaseDC(None, screen_dc)


def pump_messages(hwnd: int) -> None:
    msg = wintypes.MSG()
    while _user32.PeekMessageW(ctypes.byref(msg), hwnd, 0, 0, _PM_REMOVE):
        _user32.TranslateMessage(ctypes.byref(msg))
        _user32.DispatchMessageW(ctypes.byref(msg))


def premultiplied_bgra(rgba_image: Image.Image, intensity: float) -> bytes:
    """Convert a PIL RGBA image to scaled, premultiplied BGRA bytes.

    The work runs in Pillow's C channel operations rather than a Python loop
    over every pixel. A full-screen halo is over a million pixels; the loop
    took 250-400 ms per frame while holding the GIL, which stalled screenshot
    capture and left the previous flash unable to close in time.

    ``ImageChops.multiply`` computes ``a * b // 255``, and the alpha lookup
    table computes ``a * int(intensity * 255) // 255``, so the bytes are the
    same as the per-pixel arithmetic this replaces. A pixel with alpha 0 gets
    zero RGB, which layered windows require.

    Args:
        rgba_image: Source RGBA bitmap.
        intensity: Opacity multiplier for the layered window.

    Returns:
        Premultiplied BGRA pixels in row-major order.
    """
    red, green, blue, alpha = rgba_image.split()
    if intensity < 1.0:
        scale = max(0, int(intensity * 255))
        alpha = alpha.point([(value * scale) // 255 for value in range(256)])
    red, green, blue = (ImageChops.multiply(channel, alpha) for channel in (red, green, blue))
    return Image.merge("RGBA", (red, green, blue, alpha)).tobytes("raw", "BGRA")


def load_font(name: str, size: int) -> ImageFont.FreeTypeFont:
    """Return a Windows font, or a plain one if it is missing."""
    for candidate in (name, "segoeui.ttf"):
        try:
            return ImageFont.truetype(str(_FONT_DIR / candidate), size)
        except OSError:
            continue
    return ImageFont.load_default()


def ripple_frames(color: tuple[int, int, int]) -> list[bytes]:
    """Render an expanding, fading ring that marks where AI clicked."""
    scale = 4  # Supersample so the thin ring stays smooth after downsizing.
    size = RIPPLE_SIZE * scale
    frames = []
    for index in range(RIPPLE_FRAMES):
        progress = (index + 1) / RIPPLE_FRAMES
        radius = (6 + progress * (RIPPLE_SIZE / 2 - 9)) * scale
        image = Image.new("RGBA", (size, size), (*color, 0))
        ImageDraw.Draw(image).ellipse(
            (size / 2 - radius, size / 2 - radius, size / 2 + radius, size / 2 + radius),
            outline=(*color, round(240 * (1 - progress) ** 0.7)),
            width=3 * scale,
        )
        image = image.resize((RIPPLE_SIZE, RIPPLE_SIZE), Image.Resampling.LANCZOS)
        frames.append(premultiplied_bgra(image, 1.0))
    return frames


class Layer:
    """One small picture above every window. Belongs to the thread that made it."""

    def __init__(
        self,
        x: int,
        y: int,
        width: int,
        height: int,
        bgra: bytes,
        name: str,
    ) -> None:
        self.x, self.y, self.width, self.height = x, y, width, height
        self.class_name = f"WinAloftLive_{name}_{id(self):x}"
        self.hwnd, self.instance = _create_layered_window(
            self.class_name, x, y, width, height
        )
        self.bgra = bgra
        try:
            _push_bitmap(self.hwnd, x, y, width, height, bgra)
            if not _user32.SetWindowDisplayAffinity(self.hwnd, _WDA_EXCLUDEFROMCAPTURE):
                logger.warning("The pointer or the numbers could not be kept out of the picture")
        except BaseException:
            self.close()
            raise

    def show(self) -> None:
        _user32.ShowWindow(self.hwnd, _SW_SHOWNA)
        if not _user32.SetWindowPos(
            self.hwnd,
            _HWND_TOPMOST,
            0,
            0,
            0,
            0,
            _SWP_NOSIZE
            | _SWP_NOMOVE
            | _SWP_NOACTIVATE
            | _SWP_SHOWWINDOW,
        ) or not _user32.IsWindowVisible(self.hwnd):
            raise RuntimeError("The overlay window could not be shown")

    def draw(self, bgra: bytes, x: int, y: int) -> None:
        """Replace the bitmap and position in one update, for animation frames."""
        _push_bitmap(self.hwnd, x, y, self.width, self.height, bgra)
        self.x, self.y, self.bgra = x, y, bgra

    def hide(self) -> None:
        _user32.ShowWindow(self.hwnd, _SW_HIDE)
        if _user32.IsWindowVisible(self.hwnd):
            raise RuntimeError("The overlay window could not be hidden")

    def move(self, x: int, y: int) -> None:
        if (x, y) == (self.x, self.y):
            return
        if not _user32.SetWindowPos(
            self.hwnd,
            _HWND_TOPMOST,
            x,
            y,
            0,
            0,
            _SWP_NOSIZE | _SWP_NOACTIVATE,
        ):
            raise RuntimeError("The overlay window could not move")
        self.x, self.y = x, y

    def close(self) -> None:
        if self.hwnd:
            _user32.DestroyWindow(self.hwnd)
            _user32.UnregisterClassW(self.class_name, self.instance)
            self.hwnd = None
