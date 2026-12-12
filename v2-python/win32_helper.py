import ctypes
import ctypes.wintypes as wintypes
import os
import struct
import threading
import time
import zlib

user32 = ctypes.windll.user32
kernel32 = ctypes.windll.kernel32
gdi32 = ctypes.windll.gdi32
shell32 = ctypes.windll.shell32

# --- DPI Awareness (Per-Monitor v2) ---
def enable_dpi_awareness() -> None:
    """Enable Per-Monitor v2 DPI awareness so coordinates & screen capture match 1:1 physical pixels."""
    try:
        user32.SetProcessDpiAwarenessContext.argtypes = [ctypes.c_void_p]
        user32.SetProcessDpiAwarenessContext.restype = wintypes.BOOL
        if user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4)):
            return
    except Exception:
        pass
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
        return
    except Exception:
        pass
    try:
        user32.SetProcessDPIAware()
    except Exception:
        pass


# Virtual-Key Codes
VK_RETURN = 0x0D
VK_RIGHT = 0x27
VK_SHIFT = 0x10
VK_CONTROL = 0x11
VK_MENU = 0x12  # Alt

# Modifier flags for RegisterHotKey
MOD_ALT = 0x0001
MOD_CONTROL = 0x0002
MOD_SHIFT = 0x0004
MOD_NOREPEAT = 0x4000

MODIFIER_VKS = {
    0x10, 0x11, 0x12,  # Shift, Ctrl, Alt
    0xA0, 0xA1,        # LShift, RShift
    0xA2, 0xA3,        # LCtrl, RCtrl
    0xA4, 0xA5,        # LAlt, RAlt
    0x5B, 0x5C,        # LWin, RWin
}

CTRL_VKS = {0x11, 0xA2, 0xA3}

# Predefined hotkey map (label -> (mods, vk))
HOTKEY_MAP: dict[str, tuple[int, int]] = {
    "Ctrl": (0, 0x11),
    "F1": (0, 0x70),
    "F2": (0, 0x71),
    "F3": (0, 0x72),
    "F4": (0, 0x73),
    "F5": (0, 0x74),
    "F6": (0, 0x75),
    "F7": (0, 0x76),
    "F8": (0, 0x77),
    "F9": (0, 0x78),
    "F10": (0, 0x79),
    "F11": (0, 0x7A),
    "F12": (0, 0x7B),
    "Ctrl+Space": (MOD_CONTROL, 0x20),
    "Alt+Space": (MOD_ALT, 0x20),
}


def get_active_modifiers() -> int:
    """Return bitmask of currently held Ctrl/Alt/Shift modifiers using Win32 GetAsyncKeyState."""
    mods = 0
    if user32.GetAsyncKeyState(VK_CONTROL) & 0x8000:
        mods |= MOD_CONTROL
    if user32.GetAsyncKeyState(VK_MENU) & 0x8000:
        mods |= MOD_ALT
    if user32.GetAsyncKeyState(VK_SHIFT) & 0x8000:
        mods |= MOD_SHIFT
    return mods


def format_hotkey(mods: int, key_label: str) -> str:
    parts = []
    if mods & MOD_CONTROL:
        parts.append("Ctrl")
    if mods & MOD_ALT:
        parts.append("Alt")
    if mods & MOD_SHIFT:
        parts.append("Shift")
    parts.append(key_label)
    return "+".join(parts)


# SendInput structures (64-bit & 32-bit safe)
INPUT_MOUSE = 0
INPUT_KEYBOARD = 1
KEYEVENTF_KEYUP = 0x0002
MOUSEEVENTF_LEFTDOWN = 0x0002
MOUSEEVENTF_LEFTUP = 0x0004
WM_HOTKEY = 0x0312
WM_QUIT = 0x0012
PM_REMOVE = 0x0001
GA_ROOT = 2
BM_CLICK = 0x00F5

# System Tray constants
WM_USER = 0x0400
WM_TRAYICON = WM_USER + 20
WM_COMMAND = 0x0111
WM_DESTROY = 0x0002
WM_LBUTTONUP = 0x0202
WM_RBUTTONUP = 0x0205
NIM_ADD = 0x00000000
NIM_MODIFY = 0x00000001
NIM_DELETE = 0x00000002
NIF_MESSAGE = 0x00000001
NIF_ICON = 0x00000002
NIF_TIP = 0x00000004
MF_STRING = 0x00000000
MF_SEPARATOR = 0x00000800
TPM_RIGHTBUTTON = 0x0002
TPM_RETURNCMD = 0x0100
IDI_APPLICATION = 32512
CS_VREDRAW = 0x0001
CS_HREDRAW = 0x0002

# GDI / Screen capture constants
SRCCOPY = 0x00CC0020
BI_RGB = 0
DIB_RGB_COLORS = 0
SM_XVIRTUALSCREEN = 76
SM_YVIRTUALSCREEN = 77
SM_CXVIRTUALSCREEN = 78
SM_CYVIRTUALSCREEN = 79
SM_CXSCREEN = 0
SM_CYSCREEN = 1

ULONG_PTR = ctypes.c_uint64 if ctypes.sizeof(ctypes.c_void_p) == 8 else ctypes.c_uint32

# Proper 64-bit GDI / User32 prototypes
user32.GetDC.argtypes = [wintypes.HWND]
user32.GetDC.restype = wintypes.HDC
user32.ReleaseDC.argtypes = [wintypes.HWND, wintypes.HDC]
user32.ReleaseDC.restype = ctypes.c_int
user32.GetSystemMetrics.argtypes = [ctypes.c_int]
user32.GetSystemMetrics.restype = ctypes.c_int

gdi32.CreateCompatibleDC.argtypes = [wintypes.HDC]
gdi32.CreateCompatibleDC.restype = wintypes.HDC
gdi32.CreateCompatibleBitmap.argtypes = [wintypes.HDC, ctypes.c_int, ctypes.c_int]
gdi32.CreateCompatibleBitmap.restype = wintypes.HBITMAP
gdi32.SelectObject.argtypes = [wintypes.HDC, wintypes.HGDIOBJ]
gdi32.SelectObject.restype = wintypes.HGDIOBJ
gdi32.BitBlt.argtypes = [
    wintypes.HDC, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
    wintypes.HDC, ctypes.c_int, ctypes.c_int, wintypes.DWORD,
]
gdi32.BitBlt.restype = wintypes.BOOL
gdi32.GetDIBits.argtypes = [
    wintypes.HDC, wintypes.HBITMAP, wintypes.UINT, wintypes.UINT,
    ctypes.c_void_p, ctypes.c_void_p, wintypes.UINT,
]
gdi32.GetDIBits.restype = ctypes.c_int
gdi32.DeleteObject.argtypes = [wintypes.HGDIOBJ]
gdi32.DeleteObject.restype = wintypes.BOOL
gdi32.DeleteDC.argtypes = [wintypes.HDC]
gdi32.DeleteDC.restype = wintypes.BOOL


class BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [
        ("biSize", wintypes.DWORD),
        ("biWidth", wintypes.LONG),
        ("biHeight", wintypes.LONG),
        ("biPlanes", wintypes.WORD),
        ("biBitCount", wintypes.WORD),
        ("biCompression", wintypes.DWORD),
        ("biSizeImage", wintypes.DWORD),
        ("biXPelsPerMeter", wintypes.LONG),
        ("biYPelsPerMeter", wintypes.LONG),
        ("biClrUsed", wintypes.DWORD),
        ("biClrImportant", wintypes.DWORD),
    ]


class BITMAPINFO(ctypes.Structure):
    _fields_ = [
        ("bmiHeader", BITMAPINFOHEADER),
        ("bmiColors", wintypes.DWORD * 3),
    ]


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [
        ("dx", wintypes.LONG),
        ("dy", wintypes.LONG),
        ("mouseData", wintypes.DWORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ULONG_PTR),
    ]


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk", wintypes.WORD),
        ("wScan", wintypes.WORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ULONG_PTR),
    ]


class HARDWAREINPUT(ctypes.Structure):
    _fields_ = [
        ("uMsg", wintypes.DWORD),
        ("wParamL", wintypes.WORD),
        ("wParamR", wintypes.WORD),
    ]


class _INPUT_UNION(ctypes.Union):
    _fields_ = [
        ("mi", MOUSEINPUT),
        ("ki", KEYBDINPUT),
        ("hi", HARDWAREINPUT),
    ]


class INPUT(ctypes.Structure):
    _anonymous_ = ("_input",)
    _fields_ = [
        ("type", wintypes.DWORD),
        ("_input", _INPUT_UNION),
    ]


def send_key(vk_code: int, hold_sec: float = 0.03) -> None:
    """Send a single key press and release using Win32 SendInput."""
    scan = user32.MapVirtualKeyW(vk_code, 0)

    inp_down = INPUT(type=INPUT_KEYBOARD)
    inp_down.ki = KEYBDINPUT(wVk=vk_code, wScan=scan, dwFlags=0, time=0, dwExtraInfo=0)

    inp_up = INPUT(type=INPUT_KEYBOARD)
    inp_up.ki = KEYBDINPUT(
        wVk=vk_code, wScan=scan, dwFlags=KEYEVENTF_KEYUP, time=0, dwExtraInfo=0
    )

    user32.SendInput(1, ctypes.byref(inp_down), ctypes.sizeof(INPUT))
    time.sleep(hold_sec)
    user32.SendInput(1, ctypes.byref(inp_up), ctypes.sizeof(INPUT))


def get_cursor_pos() -> tuple[int, int]:
    """Return current (x, y) mouse cursor position in screen pixels."""
    pt = wintypes.POINT()
    user32.GetCursorPos(ctypes.byref(pt))
    return pt.x, pt.y


def click_at(x: int, y: int, restore_cursor: bool = True) -> None:
    """Move mouse to (x, y), left-click, and optionally restore cursor position."""
    old_x, old_y = get_cursor_pos()
    user32.SetCursorPos(int(x), int(y))
    time.sleep(0.03)

    inp_down = INPUT(type=INPUT_MOUSE)
    inp_down.mi = MOUSEINPUT(
        dx=0, dy=0, mouseData=0, dwFlags=MOUSEEVENTF_LEFTDOWN, time=0, dwExtraInfo=0
    )
    inp_up = INPUT(type=INPUT_MOUSE)
    inp_up.mi = MOUSEINPUT(
        dx=0, dy=0, mouseData=0, dwFlags=MOUSEEVENTF_LEFTUP, time=0, dwExtraInfo=0
    )

    user32.SendInput(1, ctypes.byref(inp_down), ctypes.sizeof(INPUT))
    time.sleep(0.03)
    user32.SendInput(1, ctypes.byref(inp_up), ctypes.sizeof(INPUT))

    if restore_cursor:
        time.sleep(0.03)
        user32.SetCursorPos(old_x, old_y)


# --- GDI Screen Capture (32-bit BGRA, 0 external libs) ---
def capture_screen_region(x: int, y: int, w: int, h: int) -> tuple[int, int, bytes]:
    """Capture screen rectangle (x, y, w, h) as top-down 32-bit BGRA bytes."""
    w = max(1, int(w))
    h = max(1, int(h))
    x = int(x)
    y = int(y)

    hdc_screen = user32.GetDC(None)
    if not hdc_screen:
        return 0, 0, b""

    hdc_mem = None
    hbmp = None
    old_obj = None
    try:
        hdc_mem = gdi32.CreateCompatibleDC(hdc_screen)
        if not hdc_mem:
            return 0, 0, b""
        hbmp = gdi32.CreateCompatibleBitmap(hdc_screen, w, h)
        if not hbmp:
            return 0, 0, b""
        old_obj = gdi32.SelectObject(hdc_mem, hbmp)
        if not gdi32.BitBlt(hdc_mem, 0, 0, w, h, hdc_screen, x, y, SRCCOPY):
            return 0, 0, b""

        bmi = BITMAPINFO()
        bmi.bmiHeader.biSize = ctypes.sizeof(BITMAPINFOHEADER)
        bmi.bmiHeader.biWidth = w
        bmi.bmiHeader.biHeight = -h  # top-down
        bmi.bmiHeader.biPlanes = 1
        bmi.bmiHeader.biBitCount = 32
        bmi.bmiHeader.biCompression = BI_RGB

        buf_size = w * h * 4
        buf = (ctypes.c_ubyte * buf_size)()
        lines = gdi32.GetDIBits(hdc_mem, hbmp, 0, h, buf, ctypes.byref(bmi), DIB_RGB_COLORS)
        if lines == 0:
            return 0, 0, b""
        return w, h, bytes(buf)
    finally:
        if hdc_mem and old_obj:
            gdi32.SelectObject(hdc_mem, old_obj)
        if hbmp:
            gdi32.DeleteObject(hbmp)
        if hdc_mem:
            gdi32.DeleteDC(hdc_mem)
        user32.ReleaseDC(None, hdc_screen)


# --- Pure-Python PNG Writer (zlib + struct) ---
def _png_chunk(chunk_type: bytes, data: bytes) -> bytes:
    crc = zlib.crc32(chunk_type + data) & 0xFFFFFFFF
    return struct.pack(">I", len(data)) + chunk_type + data + struct.pack(">I", crc)


def save_bgra_as_png(path: str, w: int, h: int, bgra: bytes) -> bool:
    """Save top-down 32-bit BGRA buffer to a PNG file using pure Python (zlib + struct)."""
    if w <= 0 or h <= 0 or len(bgra) < w * h * 4:
        return False
    rows = bytearray()
    row_bytes = w * 4
    for row_idx in range(h):
        rows.append(0)  # filter type 0 (None)
        offset = row_idx * row_bytes
        for col in range(w):
            p = offset + col * 4
            b = bgra[p]
            g = bgra[p + 1]
            r = bgra[p + 2]
            rows.append(r)
            rows.append(g)
            rows.append(b)
    ihdr = struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)  # 8-bit RGB
    idat = zlib.compress(bytes(rows), level=6)
    png_data = (
        b"\x89PNG\r\n\x1a\n"
        + _png_chunk(b"IHDR", ihdr)
        + _png_chunk(b"IDAT", idat)
        + _png_chunk(b"IEND", b"")
    )
    try:
        with open(path, "wb") as f:
            f.write(png_data)
        return True
    except OSError:
        return False


# --- GDI+ Image Loader (PNG/JPG/BMP -> 32-bit BGRA, 0 external libs) ---
class _GdiplusStartupInput(ctypes.Structure):
    _fields_ = [
        ("GdiplusVersion", wintypes.UINT),
        ("DebugEventCallback", ctypes.c_void_p),
        ("SuppressBackgroundThread", wintypes.BOOL),
        ("SuppressExternalCodecs", wintypes.BOOL),
    ]


class _GpRect(ctypes.Structure):
    _fields_ = [
        ("X", ctypes.c_int),
        ("Y", ctypes.c_int),
        ("Width", ctypes.c_int),
        ("Height", ctypes.c_int),
    ]


class _BitmapData(ctypes.Structure):
    _fields_ = [
        ("Width", wintypes.UINT),
        ("Height", wintypes.UINT),
        ("Stride", ctypes.c_int),
        ("PixelFormat", ctypes.c_int),
        ("Scan0", ctypes.c_void_p),
        ("Reserved", ULONG_PTR),
    ]


_ImageLockModeRead = 1
_PixelFormat32bppARGB = 0x26200A
_gdiplus = None
_gdiplus_token = ULONG_PTR(0)
_gdiplus_lock = threading.Lock()


def _ensure_gdiplus():
    global _gdiplus, _gdiplus_token
    with _gdiplus_lock:
        if _gdiplus is not None:
            return _gdiplus
        gdip = ctypes.windll.gdiplus
        gdip.GdiplusStartup.argtypes = [
            ctypes.POINTER(ULONG_PTR),
            ctypes.POINTER(_GdiplusStartupInput),
            ctypes.c_void_p,
        ]
        gdip.GdiplusStartup.restype = ctypes.c_int
        gdip.GdipCreateBitmapFromFile.argtypes = [wintypes.LPCWSTR, ctypes.POINTER(ctypes.c_void_p)]
        gdip.GdipCreateBitmapFromFile.restype = ctypes.c_int
        gdip.GdipGetImageWidth.argtypes = [ctypes.c_void_p, ctypes.POINTER(wintypes.UINT)]
        gdip.GdipGetImageWidth.restype = ctypes.c_int
        gdip.GdipGetImageHeight.argtypes = [ctypes.c_void_p, ctypes.POINTER(wintypes.UINT)]
        gdip.GdipGetImageHeight.restype = ctypes.c_int
        gdip.GdipBitmapLockBits.argtypes = [
            ctypes.c_void_p,
            ctypes.POINTER(_GpRect),
            wintypes.UINT,
            ctypes.c_int,
            ctypes.POINTER(_BitmapData),
        ]
        gdip.GdipBitmapLockBits.restype = ctypes.c_int
        gdip.GdipBitmapUnlockBits.argtypes = [ctypes.c_void_p, ctypes.POINTER(_BitmapData)]
        gdip.GdipBitmapUnlockBits.restype = ctypes.c_int
        gdip.GdipDisposeImage.argtypes = [ctypes.c_void_p]
        gdip.GdipDisposeImage.restype = ctypes.c_int

        startup_input = _GdiplusStartupInput(1, None, False, False)
        status = gdip.GdiplusStartup(ctypes.byref(_gdiplus_token), ctypes.byref(startup_input), None)
        if status != 0:
            return None
        _gdiplus = gdip
        return _gdiplus


def load_image_bgra(path: str) -> tuple[int, int, bytes] | None:
    """Load PNG/JPG/BMP file via gdiplus.dll into top-down 32-bit BGRA bytes."""
    if not path or not os.path.isfile(path):
        return None
    gdip = _ensure_gdiplus()
    if gdip is None:
        return None

    bmp = ctypes.c_void_p(0)
    if gdip.GdipCreateBitmapFromFile(os.path.abspath(path), ctypes.byref(bmp)) != 0 or not bmp.value:
        return None

    try:
        w = wintypes.UINT(0)
        h = wintypes.UINT(0)
        gdip.GdipGetImageWidth(bmp, ctypes.byref(w))
        gdip.GdipGetImageHeight(bmp, ctypes.byref(h))
        width, height = int(w.value), int(h.value)
        if width <= 0 or height <= 0:
            return None

        rect = _GpRect(0, 0, width, height)
        bdata = _BitmapData()
        if gdip.GdipBitmapLockBits(
            bmp, ctypes.byref(rect), _ImageLockModeRead, _PixelFormat32bppARGB, ctypes.byref(bdata)
        ) != 0:
            return None

        try:
            stride = abs(int(bdata.Stride))
            row_bytes = width * 4
            if stride == row_bytes and bdata.Stride > 0:
                raw = ctypes.string_at(bdata.Scan0, height * row_bytes)
                return width, height, raw
            out = bytearray(height * row_bytes)
            for row in range(height):
                src_addr = bdata.Scan0 + row * bdata.Stride
                out[row * row_bytes : (row + 1) * row_bytes] = ctypes.string_at(src_addr, row_bytes)
            return width, height, bytes(out)
        finally:
            gdip.GdipBitmapUnlockBits(bmp, ctypes.byref(bdata))
    finally:
        gdip.GdipDisposeImage(bmp)


# --- 2-Step Template Matching (0 external libs) ---
def _compute_mad_at(
    hay: bytes,
    hay_stride: int,
    cand_x: int,
    cand_y: int,
    tpl: bytes,
    tpl_w: int,
    tpl_h: int,
    sample_points: list[tuple[int, int]],
    max_mad: float,
) -> float:
    """Compute Mean Absolute Difference (BGR channels) over sample_points with early exit."""
    n = len(sample_points)
    if n == 0:
        return 255.0
    max_total = max_mad * n * 3
    total = 0
    tpl_stride = tpl_w * 4
    for sy, sx in sample_points:
        hp = (cand_y + sy) * hay_stride + (cand_x + sx) * 4
        tp = sy * tpl_stride + sx * 4
        diff = (
            abs(hay[hp] - tpl[tp])
            + abs(hay[hp + 1] - tpl[tp + 1])
            + abs(hay[hp + 2] - tpl[tp + 2])
        )
        total += diff
        if total > max_total:
            return 255.0
    return total / (n * 3)


def find_template_in_region(
    rx: int,
    ry: int,
    rw: int,
    rh: int,
    tpl_w: int,
    tpl_h: int,
    tpl_bgra: bytes,
    max_mad: int = 18,
    allow_mad_scan: bool = True,
) -> tuple[int, int] | None:
    """
    2-step template search in screen region (rx, ry, rw, rh):
      Step 1: Fast exact 2-pixel anchor search using bytes.find() (~2ms).
      Step 2: MAD scan (max_mad=18) with step=1 inside the region.
    Returns screen center (cx, cy) if found, else None.
    """
    if rw < tpl_w or rh < tpl_h or tpl_w < 2 or tpl_h < 2:
        return None

    cw, ch, hay = capture_screen_region(rx, ry, rw, rh)
    if cw < tpl_w or ch < tpl_h or not hay:
        return None

    hay_stride = cw * 4
    tpl_stride = tpl_w * 4

    # Build sparse + dense sample points for verification
    step_y = max(1, tpl_h // 6)
    step_x = max(1, tpl_w // 8)
    samples = [
        (sy, sx)
        for sy in range(1, tpl_h - 1, step_y)
        for sx in range(1, tpl_w - 1, step_x)
    ]
    if not samples:
        samples = [(tpl_h // 2, tpl_w // 2)]

    # Step 1: Fast 2-pixel anchor search via bytes.find()
    anchor_y = tpl_h // 2
    anchor_x = max(0, tpl_w // 2 - 1)
    anchor_off = anchor_y * tpl_stride + anchor_x * 4
    anchor = tpl_bgra[anchor_off : anchor_off + 8]  # 2 pixels (8 bytes BGRA)

    pos = 0
    while True:
        idx = hay.find(anchor, pos)
        if idx == -1:
            break
        pos = idx + 4
        if idx % 4 != 0:
            continue
        pix_idx = idx // 4
        hy = pix_idx // cw
        hx = pix_idx % cw
        cand_x = hx - anchor_x
        cand_y = hy - anchor_y
        if 0 <= cand_x <= cw - tpl_w and 0 <= cand_y <= ch - tpl_h:
            mad = _compute_mad_at(hay, hay_stride, cand_x, cand_y, tpl_bgra, tpl_w, tpl_h, samples, max_mad)
            if mad <= max_mad:
                return rx + cand_x + tpl_w // 2, ry + cand_y + tpl_h // 2

    if not allow_mad_scan:
        return None

    # Step 2: MAD scan with step=1 (fast 4-point prefilter + full sample verification)
    quick_pts = [
        (tpl_h // 4, tpl_w // 4),
        (tpl_h // 4, (tpl_w * 3) // 4),
        ((tpl_h * 3) // 4, tpl_w // 4),
        ((tpl_h * 3) // 4, (tpl_w * 3) // 4),
    ]
    quick_tpl = [
        (
            sy,
            sx,
            tpl_bgra[sy * tpl_stride + sx * 4],
            tpl_bgra[sy * tpl_stride + sx * 4 + 1],
            tpl_bgra[sy * tpl_stride + sx * 4 + 2],
        )
        for sy, sx in quick_pts
    ]
    quick_limit = max_mad * len(quick_tpl) * 3 * 1.4

    best_mad = float(max_mad) + 1.0
    best_pos = None
    max_y = ch - tpl_h
    max_x = cw - tpl_w

    for cy in range(0, max_y + 1, 1):
        row_base = cy * hay_stride
        for cx in range(0, max_x + 1, 1):
            q_total = 0
            for sy, sx, tb, tg, tr in quick_tpl:
                hp = row_base + sy * hay_stride + (cx + sx) * 4
                q_total += abs(hay[hp] - tb) + abs(hay[hp + 1] - tg) + abs(hay[hp + 2] - tr)
                if q_total > quick_limit:
                    break
            else:
                mad = _compute_mad_at(hay, hay_stride, cx, cy, tpl_bgra, tpl_w, tpl_h, samples, best_mad)
                if mad < best_mad:
                    best_mad = mad
                    best_pos = (cx, cy)
                    if mad <= 4.0:
                        return rx + cx + tpl_w // 2, ry + cy + tpl_h // 2

    if best_pos is not None and best_mad <= max_mad:
        bx, by = best_pos
        return rx + bx + tpl_w // 2, ry + by + tpl_h // 2
    return None


def _get_window_text(hwnd: int) -> str:
    length = user32.GetWindowTextLengthW(hwnd)
    if length <= 0:
        return ""
    buf = ctypes.create_unicode_buffer(length + 1)
    user32.GetWindowTextW(hwnd, buf, length + 1)
    return buf.value


def _get_class_name(hwnd: int) -> str:
    buf = ctypes.create_unicode_buffer(256)
    user32.GetClassNameW(hwnd, buf, 256)
    return buf.value


def _get_window_rect(hwnd: int) -> tuple[int, int, int, int]:
    rect = wintypes.RECT()
    user32.GetWindowRect(hwnd, ctypes.byref(rect))
    return rect.left, rect.top, rect.right, rect.bottom


def _class_matches(actual: str, want: str) -> bool:
    """Match window class name; supports WPF HwndWrapper[App.exe;;<GUID>] prefix matching."""
    if not want:
        return True
    if ";;" in want:
        prefix = want.split(";;", 1)[0] + ";;"
        return actual.startswith(prefix)
    return actual == want


def inspect_element_at_cursor() -> dict:
    """Capture both Win32 control metadata and window-relative/absolute coordinates at cursor."""
    x, y = get_cursor_pos()
    pt = wintypes.POINT(x, y)
    ctrl_hwnd = user32.WindowFromPoint(pt)
    root_hwnd = user32.GetAncestor(ctrl_hwnd, GA_ROOT) if ctrl_hwnd else 0
    if not root_hwnd:
        root_hwnd = ctrl_hwnd

    root_left, root_top, _, _ = _get_window_rect(root_hwnd) if root_hwnd else (0, 0, 0, 0)
    is_child_control = bool(ctrl_hwnd and root_hwnd and ctrl_hwnd != root_hwnd)

    return {
        "abs_x": x,
        "abs_y": y,
        "rel_x": x - root_left,
        "rel_y": y - root_top,
        "root_title": _get_window_text(root_hwnd) if root_hwnd else "",
        "root_class": _get_class_name(root_hwnd) if root_hwnd else "",
        "is_child_control": is_child_control,
        "ctrl_text": _get_window_text(ctrl_hwnd) if is_child_control else "",
        "ctrl_class": _get_class_name(ctrl_hwnd) if is_child_control else "",
        "ctrl_id": int(user32.GetDlgCtrlID(ctrl_hwnd)) if is_child_control else 0,
    }


def capture_save_button_template(save_path: str, width: int = 84, height: int = 32) -> dict:
    """
    Inspect element at cursor, temporarily move cursor away for 0.08s to capture the button
    in its normal (non-hovered) state (84x32 around cursor), save as PNG, and restore cursor.
    """
    target = inspect_element_at_cursor()
    x, y = target["abs_x"], target["abs_y"]

    # Move mouse away briefly so button isn't in hover state
    away_x = max(0, x - 150) if x > 200 else x + 150
    away_y = max(0, y - 150) if y > 200 else y + 150
    user32.SetCursorPos(away_x, away_y)
    time.sleep(0.08)

    cap_x = x - width // 2
    cap_y = y - height // 2
    cw, ch, bgra = capture_screen_region(cap_x, cap_y, width, height)
    user32.SetCursorPos(x, y)

    if cw == width and ch == height and bgra:
        if save_bgra_as_png(save_path, cw, ch, bgra):
            target["template_path"] = os.path.abspath(save_path)
    return target


def _find_matching_top_window(target: dict) -> int:
    """Find a visible top-level window matching target's root_class (WPF-aware) and root_title."""
    want_class = target.get("root_class", "")
    want_title = target.get("root_title", "")
    if not want_class and not want_title:
        return 0

    # Check foreground window first (fastest and most accurate)
    fg = user32.GetForegroundWindow()
    if fg and user32.IsWindowVisible(fg):
        if _class_matches(_get_class_name(fg), want_class) and (
            not want_title or _get_window_text(fg) == want_title
        ):
            return fg

    found = [0]
    WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    def _enum_cb(hwnd, _lparam):
        if not user32.IsWindowVisible(hwnd):
            return True
        cls = _get_class_name(hwnd)
        title = _get_window_text(hwnd)
        if _class_matches(cls, want_class) and (not want_title or title == want_title):
            found[0] = hwnd
            return False
        return True

    user32.EnumWindows(WNDENUMPROC(_enum_cb), 0)
    return found[0]


def _find_matching_child_control(root_hwnd: int, target: dict) -> int:
    """Find the child button/control inside root_hwnd matching ctrl_id / ctrl_text / ctrl_class."""
    want_id = target.get("ctrl_id", 0)
    want_text = target.get("ctrl_text", "")
    want_class = target.get("ctrl_class", "")

    # Fast path: GetDlgItem by ctrl_id
    if want_id:
        child = user32.GetDlgItem(root_hwnd, want_id)
        if child and user32.IsWindowVisible(child):
            if not want_class or _get_class_name(child) == want_class:
                return child

    found = [0]
    WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    def _enum_child_cb(hwnd, _lparam):
        if not user32.IsWindowVisible(hwnd):
            return True
        cls = _get_class_name(hwnd)
        txt = _get_window_text(hwnd)
        cid = int(user32.GetDlgCtrlID(hwnd))
        if want_id and cid == want_id and (not want_class or cls == want_class):
            found[0] = hwnd
            return False
        if want_text and txt == want_text and (not want_class or cls == want_class):
            found[0] = hwnd
            return False
        return True

    user32.EnumChildWindows(root_hwnd, WNDENUMPROC(_enum_child_cb), 0)
    return found[0]


def force_foreground(hwnd: int) -> None:
    """Reliably bring a window to the foreground on Windows."""
    if not hwnd:
        return
    try:
        fg_hwnd = user32.GetForegroundWindow()
        fg_tid = user32.GetWindowThreadProcessId(fg_hwnd, None)
        cur_tid = kernel32.GetCurrentThreadId()
        if fg_tid and fg_tid != cur_tid:
            user32.AttachThreadInput(fg_tid, cur_tid, True)
            user32.SetForegroundWindow(hwnd)
            user32.BringWindowToTop(hwnd)
            user32.AttachThreadInput(fg_tid, cur_tid, False)
        else:
            user32.SetForegroundWindow(hwnd)
            user32.BringWindowToTop(hwnd)
    except Exception:
        pass


def wait_and_click_target(target: dict, timeout_sec: float = 5.0) -> tuple[bool, str]:
    """
    Wait until the learned Save dialog appears, then click the learned button:
      1. BM_CLICK on matching child control (if Win32 child control).
      2. Image template search inside matched window (or full screen) -> force_foreground -> click_at.
      3. Window-relative coordinates (rel_x, rel_y).
      4. Fallback to absolute coordinates (abs_x, abs_y).
    """
    deadline = time.monotonic() + max(0.5, timeout_sec)
    root_hwnd = 0

    tpl_path = target.get("template_path", "")
    tpl_data = load_image_bgra(tpl_path) if tpl_path else None

    while time.monotonic() < deadline:
        root_hwnd = _find_matching_top_window(target)
        if root_hwnd:
            time.sleep(0.08)
            break
        # If no window metadata was saved (e.g. custom image only), try fast screen search
        if tpl_data and not target.get("root_class") and not target.get("root_title"):
            vx = user32.GetSystemMetrics(SM_XVIRTUALSCREEN)
            vy = user32.GetSystemMetrics(SM_YVIRTUALSCREEN)
            vw = user32.GetSystemMetrics(SM_CXVIRTUALSCREEN) or user32.GetSystemMetrics(SM_CXSCREEN)
            vh = user32.GetSystemMetrics(SM_CYVIRTUALSCREEN) or user32.GetSystemMetrics(SM_CYSCREEN)
            pos = find_template_in_region(vx, vy, vw, vh, tpl_data[0], tpl_data[1], tpl_data[2], max_mad=18, allow_mad_scan=False)
            if pos:
                click_at(pos[0], pos[1], restore_cursor=True)
                return True, f"Tìm thấy ảnh nút Lưu toàn màn hình tại {pos}"
        time.sleep(0.05)

    if root_hwnd:
        # Priority 1: Direct Win32 control click (BM_CLICK)
        if target.get("is_child_control"):
            ctrl_hwnd = _find_matching_child_control(root_hwnd, target)
            if ctrl_hwnd:
                user32.SendMessageW(ctrl_hwnd, BM_CLICK, 0, 0)
                label = target.get("ctrl_text") or target.get("ctrl_class") or f"ID={target.get('ctrl_id')}"
                return True, f"Bấm trực tiếp nút [{label}] (BM_CLICK)"

        # Priority 2: Image template search inside window
        if tpl_data:
            force_foreground(root_hwnd)
            time.sleep(0.05)
            left, top, right, bottom = _get_window_rect(root_hwnd)
            w, h = right - left, bottom - top
            pos = find_template_in_region(left, top, w, h, tpl_data[0], tpl_data[1], tpl_data[2], max_mad=18, allow_mad_scan=True)
            if pos:
                click_at(pos[0], pos[1], restore_cursor=True)
                return True, f"Tìm ảnh nút Lưu trong cửa sổ & click tại {pos}"

        # Priority 3: Window-relative click (immune to window movement)
        if target.get("rel_x") is not None and target.get("rel_y") is not None:
            force_foreground(root_hwnd)
            time.sleep(0.04)
            left, top, _, _ = _get_window_rect(root_hwnd)
            rx = left + int(target.get("rel_x", 0))
            ry = top + int(target.get("rel_y", 0))
            click_at(rx, ry, restore_cursor=True)
            return True, f"Click theo vị trí tương đối ({rx}, {ry})"

    # Priority 2b: Full-screen image search if window not matched
    if tpl_data:
        vx = user32.GetSystemMetrics(SM_XVIRTUALSCREEN)
        vy = user32.GetSystemMetrics(SM_YVIRTUALSCREEN)
        vw = user32.GetSystemMetrics(SM_CXVIRTUALSCREEN) or user32.GetSystemMetrics(SM_CXSCREEN)
        vh = user32.GetSystemMetrics(SM_CYVIRTUALSCREEN) or user32.GetSystemMetrics(SM_CYSCREEN)
        pos = find_template_in_region(vx, vy, vw, vh, tpl_data[0], tpl_data[1], tpl_data[2], max_mad=18, allow_mad_scan=False)
        if pos:
            click_at(pos[0], pos[1], restore_cursor=True)
            return True, f"Tìm ảnh nút Lưu toàn màn hình & click tại {pos}"

    # Priority 4: Fallback to absolute coordinates
    abs_x = target.get("abs_x")
    abs_y = target.get("abs_y")
    if abs_x is not None and abs_y is not None:
        click_at(abs_x, abs_y, restore_cursor=True)
        return True, f"Fallback click tọa độ ({abs_x}, {abs_y})"

    return False, "Chưa học nút Lưu!"


class GlobalHotkeyListener:
    """
    Listens for a global hotkey in a background thread.
    Supports standalone 'Ctrl' (mods=0, vk=0x11) via GetAsyncKeyState polling (20ms),
    triggering only on a clean press+release within < 0.8s with no other key pressed.
    """

    def __init__(self, callback):
        self._callback = callback
        self._thread = None
        self._thread_id = None
        self._stop_event = threading.Event()
        self._ready_event = threading.Event()
        self._register_ok = False
        self._hotkey_id = 1

    def start(self, mods: int, vk: int) -> bool:
        self.stop()
        self._stop_event.clear()
        self._ready_event.clear()
        self._register_ok = False

        target_fn = self._run_standalone_ctrl if (mods == 0 and vk == VK_CONTROL) else self._run_register_hotkey
        self._thread = threading.Thread(
            target=target_fn, args=(mods, vk), daemon=True, name="GlobalHotkeyThread"
        )
        self._thread.start()
        self._ready_event.wait(timeout=2.0)
        return self._register_ok

    def stop(self) -> None:
        self._stop_event.set()
        if self._thread_id:
            user32.PostThreadMessageW(self._thread_id, WM_QUIT, 0, 0)
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=1.5)
        self._thread = None
        self._thread_id = None

    def _any_other_key_down(self) -> bool:
        # Check common keyboard VKs (0x08..0xFE) excluding Ctrl VKs
        for vk in range(0x08, 0xFF):
            if vk in CTRL_VKS:
                continue
            if user32.GetAsyncKeyState(vk) & 0x8000:
                return True
        return False

    def _run_standalone_ctrl(self, _mods: int, _vk: int) -> None:
        self._thread_id = kernel32.GetCurrentThreadId()
        self._register_ok = True
        self._ready_event.set()

        ctrl_down = False
        down_time = 0.0
        other_pressed = False

        while not self._stop_event.is_set():
            is_down = bool(user32.GetAsyncKeyState(VK_CONTROL) & 0x8000)
            if is_down:
                if not ctrl_down:
                    ctrl_down = True
                    down_time = time.monotonic()
                    other_pressed = self._any_other_key_down()
                elif not other_pressed:
                    if self._any_other_key_down():
                        other_pressed = True
            else:
                if ctrl_down:
                    elapsed = time.monotonic() - down_time
                    ctrl_down = False
                    if not other_pressed and elapsed < 0.8:
                        try:
                            self._callback()
                        except Exception:
                            pass
                    other_pressed = False
            time.sleep(0.02)

    def _run_register_hotkey(self, mods: int, vk: int) -> None:
        self._thread_id = kernel32.GetCurrentThreadId()
        ok = bool(user32.RegisterHotKey(None, self._hotkey_id, mods | MOD_NOREPEAT, vk))
        self._register_ok = ok
        self._ready_event.set()
        if not ok:
            return

        msg = wintypes.MSG()
        try:
            while not self._stop_event.is_set():
                res = user32.GetMessageW(ctypes.byref(msg), None, 0, 0)
                if res <= 0:
                    break
                if msg.message == WM_HOTKEY and msg.wParam == self._hotkey_id:
                    try:
                        self._callback()
                    except Exception:
                        pass
        finally:
            user32.UnregisterHotKey(None, self._hotkey_id)


# --- Native Win32 System Tray Icon (zero external dependencies) ---
LRESULT = ctypes.c_int64 if ctypes.sizeof(ctypes.c_void_p) == 8 else ctypes.c_long
WNDPROC = ctypes.WINFUNCTYPE(LRESULT, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)

user32.DefWindowProcW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
user32.DefWindowProcW.restype = LRESULT


class WNDCLASSW(ctypes.Structure):
    _fields_ = [
        ("style", wintypes.UINT),
        ("lpfnWndProc", WNDPROC),
        ("cbClsExtra", ctypes.c_int),
        ("cbWndExtra", ctypes.c_int),
        ("hInstance", wintypes.HINSTANCE),
        ("hIcon", wintypes.HICON),
        ("hCursor", wintypes.HANDLE),
        ("hbrBackground", wintypes.HBRUSH),
        ("lpszMenuName", wintypes.LPCWSTR),
        ("lpszClassName", wintypes.LPCWSTR),
    ]


class NOTIFYICONDATAW(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("hWnd", wintypes.HWND),
        ("uID", wintypes.UINT),
        ("uFlags", wintypes.UINT),
        ("uCallbackMessage", wintypes.UINT),
        ("hIcon", wintypes.HICON),
        ("szTip", wintypes.WCHAR * 128),
    ]


class SystemTrayIcon:
    """Native Windows notification-area (system tray) icon with right/left-click popup menu."""

    ID_TOGGLE = 1001
    ID_SETTINGS = 1002
    ID_OPEN_DIR = 1003
    ID_EXIT = 1004

    def __init__(self, get_status_text, on_toggle, on_settings, on_open_dir, on_exit):
        self._get_status_text = get_status_text
        self._on_toggle = on_toggle
        self._on_settings = on_settings
        self._on_open_dir = on_open_dir
        self._on_exit = on_exit
        self._hwnd = None
        self._thread = None
        self._thread_id = None
        self._wndproc_ref = None

    def start(self) -> None:
        self._thread = threading.Thread(target=self._run, daemon=True, name="SystemTrayThread")
        self._thread.start()

    def update_tooltip(self, text: str) -> None:
        if not self._hwnd:
            return
        nid = NOTIFYICONDATAW()
        nid.cbSize = ctypes.sizeof(NOTIFYICONDATAW)
        nid.hWnd = self._hwnd
        nid.uID = 1
        nid.uFlags = NIF_TIP
        nid.szTip = text[:127]
        shell32.Shell_NotifyIconW(NIM_MODIFY, ctypes.byref(nid))

    def stop(self) -> None:
        if self._hwnd:
            nid = NOTIFYICONDATAW()
            nid.cbSize = ctypes.sizeof(NOTIFYICONDATAW)
            nid.hWnd = self._hwnd
            nid.uID = 1
            shell32.Shell_NotifyIconW(NIM_DELETE, ctypes.byref(nid))
            user32.PostMessageW(self._hwnd, WM_DESTROY, 0, 0)
        if self._thread_id:
            user32.PostThreadMessageW(self._thread_id, WM_QUIT, 0, 0)

    def _run(self) -> None:
        self._thread_id = kernel32.GetCurrentThreadId()
        hinst = kernel32.GetModuleHandleW(None)
        class_name = f"SoHoaTrayClass_{self._thread_id}"

        def _wndproc(hwnd, msg, wparam, lparam):
            if msg == WM_TRAYICON:
                if lparam in (WM_RBUTTONUP, WM_LBUTTONUP):
                    self._show_menu(hwnd)
                return 0
            if msg == WM_DESTROY:
                user32.PostQuitMessage(0)
                return 0
            return user32.DefWindowProcW(hwnd, msg, wparam, lparam)

        self._wndproc_ref = WNDPROC(_wndproc)
        wc = WNDCLASSW()
        wc.style = CS_HREDRAW | CS_VREDRAW
        wc.lpfnWndProc = self._wndproc_ref
        wc.hInstance = hinst
        wc.lpszClassName = class_name
        user32.RegisterClassW(ctypes.byref(wc))

        self._hwnd = user32.CreateWindowExW(
            0, class_name, "SoHoaTray", 0, 0, 0, 0, 0, 0, 0, hinst, 0
        )

        hicon = user32.LoadIconW(0, IDI_APPLICATION)
        nid = NOTIFYICONDATAW()
        nid.cbSize = ctypes.sizeof(NOTIFYICONDATAW)
        nid.hWnd = self._hwnd
        nid.uID = 1
        nid.uFlags = NIF_MESSAGE | NIF_ICON | NIF_TIP
        nid.uCallbackMessage = WM_TRAYICON
        nid.hIcon = hicon
        nid.szTip = "Tool Số Hóa Hồ Sơ"
        shell32.Shell_NotifyIconW(NIM_ADD, ctypes.byref(nid))

        msg = wintypes.MSG()
        while user32.GetMessageW(ctypes.byref(msg), 0, 0, 0) > 0:
            user32.TranslateMessage(ctypes.byref(msg))
            user32.DispatchMessageW(ctypes.byref(msg))

    def _show_menu(self, hwnd: int) -> None:
        hmenu = user32.CreatePopupMenu()
        toggle_label = self._get_status_text()
        user32.AppendMenuW(hmenu, MF_STRING, self.ID_TOGGLE, toggle_label)
        user32.AppendMenuW(hmenu, MF_STRING, self.ID_SETTINGS, "Cài đặt...")
        user32.AppendMenuW(hmenu, MF_STRING, self.ID_OPEN_DIR, "Mở thư mục scan")
        user32.AppendMenuW(hmenu, MF_SEPARATOR, 0, None)
        user32.AppendMenuW(hmenu, MF_STRING, self.ID_EXIT, "Thoát")

        pt = wintypes.POINT()
        user32.GetCursorPos(ctypes.byref(pt))
        user32.SetForegroundWindow(hwnd)
        cmd = user32.TrackPopupMenu(
            hmenu, TPM_RIGHTBUTTON | TPM_RETURNCMD, pt.x, pt.y, 0, hwnd, None
        )
        user32.DestroyMenu(hmenu)

        if cmd == self.ID_TOGGLE:
            self._on_toggle()
        elif cmd == self.ID_SETTINGS:
            self._on_settings()
        elif cmd == self.ID_OPEN_DIR:
            self._on_open_dir()
        elif cmd == self.ID_EXIT:
            self._on_exit()
