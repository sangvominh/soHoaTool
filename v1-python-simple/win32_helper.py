import ctypes
import ctypes.wintypes as wintypes
import threading
import time

user32 = ctypes.windll.user32
kernel32 = ctypes.windll.kernel32

# Virtual-Key Codes
VK_RETURN = 0x0D
VK_RIGHT = 0x27

# Modifier flags for RegisterHotKey
MOD_ALT = 0x0001
MOD_CONTROL = 0x0002
MOD_SHIFT = 0x0004
MOD_NOREPEAT = 0x4000

VK_SHIFT = 0x10
VK_CONTROL = 0x11
VK_MENU = 0x12  # Alt

MODIFIER_VKS = {
    0x10, 0x11, 0x12,  # Shift, Ctrl, Alt
    0xA0, 0xA1,        # LShift, RShift
    0xA2, 0xA3,        # LCtrl, RCtrl
    0xA4, 0xA5,        # LAlt, RAlt
    0x5B, 0x5C,        # LWin, RWin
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

ULONG_PTR = ctypes.c_uint64 if ctypes.sizeof(ctypes.c_void_p) == 8 else ctypes.c_uint32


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


def _find_matching_top_window(target: dict) -> int:
    """Find a visible top-level window matching target's root_class and root_title."""
    want_class = target.get("root_class", "")
    want_title = target.get("root_title", "")
    if not want_class and not want_title:
        return 0

    # Check foreground window first (fastest and most accurate)
    fg = user32.GetForegroundWindow()
    if fg and user32.IsWindowVisible(fg):
        if (not want_class or _get_class_name(fg) == want_class) and (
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
        if (not want_class or cls == want_class) and (not want_title or title == want_title):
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


def wait_and_click_target(target: dict, timeout_sec: float = 5.0) -> tuple[bool, str]:
    """
    Wait until the learned Save dialog appears, then click the learned button:
      1. Priority 1: Win32 BM_CLICK on matching child control (100% position-independent).
      2. Priority 2: Click relative (rel_x, rel_y) inside the matched dialog (works even if moved).
      3. Priority 3: Fallback to absolute (abs_x, abs_y) if dialog couldn't be matched.
    """
    deadline = time.monotonic() + max(0.5, timeout_sec)
    root_hwnd = 0

    while time.monotonic() < deadline:
        root_hwnd = _find_matching_top_window(target)
        if root_hwnd:
            # Small settle delay so dialog finishes rendering controls
            time.sleep(0.08)
            break
        time.sleep(0.05)

    if root_hwnd:
        # Priority 1: Direct Win32 control click (BM_CLICK)
        if target.get("is_child_control"):
            ctrl_hwnd = _find_matching_child_control(root_hwnd, target)
            if ctrl_hwnd:
                user32.SendMessageW(ctrl_hwnd, BM_CLICK, 0, 0)
                label = target.get("ctrl_text") or target.get("ctrl_class") or f"ID={target.get('ctrl_id')}"
                return True, f"Bắt sự kiện cửa sổ & bấm trực tiếp nút [{label}] (BM_CLICK)"

        # Priority 2: Window-relative click (immune to window movement)
        left, top, _, _ = _get_window_rect(root_hwnd)
        rx = left + int(target.get("rel_x", 0))
        ry = top + int(target.get("rel_y", 0))
        click_at(rx, ry, restore_cursor=True)
        return True, f"Bắt sự kiện cửa sổ '{target.get('root_title', '')}' & click theo vị trí tương đối ({rx}, {ry})"

    # Priority 3: Fallback to absolute coordinates
    abs_x = target.get("abs_x")
    abs_y = target.get("abs_y")
    if abs_x is not None and abs_y is not None:
        click_at(abs_x, abs_y, restore_cursor=True)
        return True, f"Không thấy cửa sổ khớp sau {timeout_sec:.1f}s → fallback click tọa độ ({abs_x}, {abs_y})"

    return False, "Chưa học nút Lưu!"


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


class GlobalHotkeyListener:
    """Listens for a single global hotkey in a background thread using RegisterHotKey."""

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

        self._thread = threading.Thread(
            target=self._run, args=(mods, vk), daemon=True, name="GlobalHotkeyThread"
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

    def _run(self, mods: int, vk: int) -> None:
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
shell32 = ctypes.windll.shell32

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
