import ctypes
import json
import os
import re
import shutil
import threading
import time
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox
import winsound

from win32_helper import (
    MOD_CONTROL,
    MODIFIER_VKS,
    VK_RETURN,
    VK_RIGHT,
    GlobalHotkeyListener,
    SystemTrayIcon,
    force_foreground,
    format_hotkey,
    get_active_modifiers,
    inspect_element_at_cursor,
    send_key,
    wait_and_click_target,
)

# Make tkinter razor-sharp on High-DPI Windows displays
try:
    ctypes.windll.shcore.SetProcessDpiAwareness(1)
except Exception:
    pass

APP_TITLE = "Số Hóa Hồ Sơ"
CONFIG_PATH = Path(__file__).resolve().parent / "config.json"

ALLOWED_EXTENSIONS = {
    ".jpg",
    ".jpeg",
    ".png",
    ".tif",
    ".tiff",
    ".bmp",
    ".pdf",
    ".webp",
}

DEFAULT_CONFIG = {
    "watch_dir": "",
    "hotkey_name": "Ctrl+Space",
    "hotkey_mods": MOD_CONTROL,
    "hotkey_vk": 0x20,
    "save_target": None,
    "delay_after_right_ms": 150,
    "dialog_wait_seconds": 5.0,
    "quiet_seconds": 1.2,
    "timeout_seconds": 20.0,
}

# Minimal Modern Palette (Slate + Blue)
BG_APP = "#F8FAFC"
BG_CARD = "#FFFFFF"
BORDER = "#E2E8F0"
BORDER_FOCUS = "#2563EB"
TEXT_PRIMARY = "#0F172A"
TEXT_MUTED = "#64748B"
ACCENT = "#2563EB"
ACCENT_HOVER = "#1D4ED8"
DANGER = "#DC2626"
DANGER_HOVER = "#B91C1C"
BTN_SEC_BG = "#FFFFFF"
BTN_SEC_HOVER = "#F1F5F9"
PILL_ON_BG = "#DCFCE7"
PILL_ON_FG = "#15803D"
PILL_OFF_BG = "#F1F5F9"
PILL_OFF_FG = "#64748B"

FONT_TITLE = ("Segoe UI Semibold", 13)
FONT_LABEL = ("Segoe UI Semibold", 9)
FONT_BODY = ("Segoe UI", 9)
FONT_INPUT = ("Segoe UI", 10)
FONT_BTN = ("Segoe UI Semibold", 9)

INVALID_FOLDER_CHARS = re.compile(r'[\\/:*?"<>|]+')


def sanitize_folder_name(name: str) -> str:
    cleaned = INVALID_FOLDER_CHARS.sub("_", name.strip())
    return cleaned.rstrip(". ")


def list_loose_scan_files(directory: Path) -> list[Path]:
    files: list[Path] = []
    if not directory.is_dir():
        return files
    try:
        with os.scandir(directory) as entries:
            for entry in entries:
                if entry.is_file() and os.path.splitext(entry.name)[1].lower() in ALLOWED_EXTENSIONS:
                    files.append(Path(entry.path))
    except OSError:
        pass
    return files


def unique_destination_path(dest_dir: Path, filename: str) -> Path:
    candidate = dest_dir / filename
    if not candidate.exists():
        return candidate
    stem = candidate.stem
    suffix = candidate.suffix
    idx = 1
    while True:
        alt = dest_dir / f"{stem} ({idx}){suffix}"
        if not alt.exists():
            return alt
        idx += 1


def is_file_ready(path: Path) -> bool:
    try:
        if not path.is_file():
            return False
        if path.stat().st_size == 0:
            return False
        with open(path, "rb"):
            pass
        return True
    except OSError:
        return False


def make_flat_button(
    parent,
    text: str,
    command,
    primary: bool = False,
    danger: bool = False,
    padx: int = 14,
    pady: int = 6,
    width: int | None = None,
) -> tk.Button:
    if primary:
        bg, fg, hover = ACCENT, "#FFFFFF", ACCENT_HOVER
        bd_color = ACCENT
    elif danger:
        bg, fg, hover = DANGER, "#FFFFFF", DANGER_HOVER
        bd_color = DANGER
    else:
        bg, fg, hover = BTN_SEC_BG, TEXT_PRIMARY, BTN_SEC_HOVER
        bd_color = BORDER

    kwargs = dict(
        text=text,
        command=command,
        font=FONT_BTN,
        bg=bg,
        fg=fg,
        activebackground=hover,
        activeforeground=fg,
        relief="flat",
        bd=0,
        padx=padx,
        pady=pady,
        cursor="hand2",
        highlightthickness=1,
        highlightbackground=bd_color,
        highlightcolor=bd_color,
    )
    if width is not None:
        kwargs["width"] = width

    btn = tk.Button(parent, **kwargs)
    btn._base_bg = bg
    btn._hover_bg = hover

    btn.bind("<Enter>", lambda _e: btn.configure(bg=btn._hover_bg) if btn["state"] != "disabled" else None)
    btn.bind("<Leave>", lambda _e: btn.configure(bg=btn._base_bg) if btn["state"] != "disabled" else None)
    return btn


class CaseCodeDialog(tk.Toplevel):
    """Minimal, modern, always-on-top dialog to enter mã hồ sơ."""

    def __init__(self, parent: tk.Tk, on_submit, on_cancel):
        super().__init__(parent)
        self.on_submit = on_submit
        self.on_cancel = on_cancel
        self._closed = False

        self.title("Nhập mã hồ sơ")
        self.configure(bg=BG_CARD)
        self.resizable(False, False)
        self.attributes("-topmost", True)

        wrap = tk.Frame(self, bg=BG_CARD, padx=22, pady=18)
        wrap.pack(fill="both", expand=True)

        tk.Label(
            wrap,
            text="Nhập mã hồ sơ",
            font=("Segoe UI Semibold", 12),
            bg=BG_CARD,
            fg=TEXT_PRIMARY,
        ).pack(anchor="w")

        tk.Label(
            wrap,
            text="Nhấn Enter để tạo thư mục và gom ảnh",
            font=FONT_BODY,
            bg=BG_CARD,
            fg=TEXT_MUTED,
        ).pack(anchor="w", pady=(2, 12))

        entry_box = tk.Frame(
            wrap,
            bg=BG_CARD,
            highlightthickness=2,
            highlightbackground=BORDER_FOCUS,
            highlightcolor=BORDER_FOCUS,
            padx=8,
            pady=6,
        )
        entry_box.pack(fill="x", pady=(0, 14))

        self.var_code = tk.StringVar()
        self.entry = tk.Entry(
            entry_box,
            textvariable=self.var_code,
            font=("Segoe UI", 12),
            bg=BG_CARD,
            fg=TEXT_PRIMARY,
            relief="flat",
            bd=0,
            width=28,
            insertbackground=ACCENT,
        )
        self.entry.pack(fill="x")

        btn_row = tk.Frame(wrap, bg=BG_CARD)
        btn_row.pack(fill="x")

        make_flat_button(btn_row, "Xác nhận", self._submit, primary=True, padx=16, pady=6).pack(
            side="right", padx=(8, 0)
        )
        make_flat_button(btn_row, "Hủy", self._cancel, padx=14, pady=6).pack(side="right")

        self.bind("<Return>", lambda _e: self._submit())
        self.bind("<Escape>", lambda _e: self._cancel())
        self.protocol("WM_DELETE_WINDOW", self._cancel)

        self.update_idletasks()
        w, h = self.winfo_width(), self.winfo_height()
        sw, sh = self.winfo_screenwidth(), self.winfo_screenheight()
        self.geometry(f"+{(sw - w) // 2}+{(sh - h) // 3}")

        self.after(30, self._focus_input)

    def _focus_input(self):
        try:
            self.lift()
            self.focus_force()
            hwnd = self.winfo_id()
            parent_hwnd = ctypes.windll.user32.GetParent(hwnd)
            force_foreground(parent_hwnd or hwnd)
            self.entry.focus_set()
        except Exception:
            self.entry.focus_set()

    def _submit(self):
        if self._closed:
            return
        raw = self.var_code.get().strip()
        if not raw:
            self.entry.focus_set()
            winsound.MessageBeep(winsound.MB_ICONEXCLAMATION)
            return
        cleaned = sanitize_folder_name(raw)
        if not cleaned:
            self.entry.focus_set()
            return
        self._closed = True
        self.destroy()
        self.on_submit(cleaned)

    def _cancel(self):
        if self._closed:
            return
        self._closed = True
        self.destroy()
        self.on_cancel()


class SoHoaApp:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.root.title(APP_TITLE)
        self.root.configure(bg=BG_APP)
        self.root.resizable(False, False)

        self.config = self._load_config()
        self.listener = GlobalHotkeyListener(self._on_hotkey_triggered)
        self.is_listening = False
        self.workflow_busy = False
        self.recording_hotkey = False
        self.active_dialog: CaseCodeDialog | None = None

        self._build_ui()
        self._apply_config_to_ui()
        self.root.protocol("WM_DELETE_WINDOW", self.hide_settings)

        self.tray = SystemTrayIcon(
            get_status_text=self._tray_toggle_label,
            on_toggle=lambda: self.root.after(0, self.toggle_listening),
            on_settings=lambda: self.root.after(0, self.show_settings),
            on_open_dir=lambda: self.root.after(0, self._open_dir),
            on_exit=lambda: self.root.after(0, self.quit_app),
        )
        self.tray.start()

        if self.config.get("watch_dir") and Path(self.config["watch_dir"]).is_dir():
            self.start_listening()
            self.root.withdraw()
        else:
            self._set_status("Dán hoặc chọn thư mục làm việc để bắt đầu.", TEXT_MUTED)

    def _load_config(self) -> dict:
        cfg = dict(DEFAULT_CONFIG)
        if CONFIG_PATH.is_file():
            try:
                with open(CONFIG_PATH, "r", encoding="utf-8") as f:
                    data = json.load(f)
                if isinstance(data, dict):
                    cfg.update(data)
            except Exception:
                pass
        return cfg

    def _save_config(self) -> None:
        self.config["watch_dir"] = self.var_watch_dir.get().strip().strip('"').strip("'")
        try:
            with open(CONFIG_PATH, "w", encoding="utf-8") as f:
                json.dump(self.config, f, ensure_ascii=False, indent=2)
        except Exception:
            pass

    def _build_ui(self) -> None:
        outer = tk.Frame(self.root, bg=BG_APP, padx=20, pady=18)
        outer.pack(fill="both", expand=True)

        # Header: Title + Status Pill
        header = tk.Frame(outer, bg=BG_APP)
        header.pack(fill="x", pady=(0, 14))

        tk.Label(header, text="Số Hóa Hồ Sơ", font=FONT_TITLE, bg=BG_APP, fg=TEXT_PRIMARY).pack(
            side="left"
        )

        self.lbl_pill = tk.Label(
            header,
            text="● Đang tắt",
            font=("Segoe UI Semibold", 8),
            bg=PILL_OFF_BG,
            fg=PILL_OFF_FG,
            padx=10,
            pady=3,
        )
        self.lbl_pill.pack(side="right")

        # White Card
        card = tk.Frame(
            outer,
            bg=BG_CARD,
            highlightthickness=1,
            highlightbackground=BORDER,
            padx=18,
            pady=16,
        )
        card.pack(fill="x", pady=(0, 14))

        # 1. Watch folder
        tk.Label(card, text="Thư mục làm việc", font=FONT_LABEL, bg=BG_CARD, fg=TEXT_PRIMARY).pack(
            anchor="w", pady=(0, 6)
        )

        row_dir = tk.Frame(card, bg=BG_CARD)
        row_dir.pack(fill="x", pady=(0, 14))

        input_wrap = tk.Frame(
            row_dir,
            bg=BG_CARD,
            highlightthickness=1,
            highlightbackground=BORDER,
            padx=8,
            pady=5,
        )
        input_wrap.pack(side="left", fill="x", expand=True, padx=(0, 8))

        self.var_watch_dir = tk.StringVar()
        entry_dir = tk.Entry(
            input_wrap,
            textvariable=self.var_watch_dir,
            font=FONT_INPUT,
            bg=BG_CARD,
            fg=TEXT_PRIMARY,
            relief="flat",
            bd=0,
            width=36,
            insertbackground=ACCENT,
        )
        entry_dir.pack(fill="x")
        entry_dir.bind("<FocusOut>", lambda _e: self._normalize_and_save_dir())
        entry_dir.bind("<Return>", lambda _e: self._normalize_and_save_dir())

        make_flat_button(row_dir, "Chọn", self._choose_dir, padx=12, pady=5).pack(
            side="left", padx=(0, 6)
        )
        make_flat_button(row_dir, "Mở", self._open_dir, padx=10, pady=5).pack(side="left")

        # Divider
        tk.Frame(card, bg=BORDER, height=1).pack(fill="x", pady=(0, 14))

        # 2. Hotkey row
        row_hk = tk.Frame(card, bg=BG_CARD)
        row_hk.pack(fill="x", pady=(0, 12))

        hk_left = tk.Frame(row_hk, bg=BG_CARD)
        hk_left.pack(side="left")
        tk.Label(hk_left, text="Phím tắt kích hoạt", font=FONT_LABEL, bg=BG_CARD, fg=TEXT_PRIMARY).pack(
            anchor="w"
        )
        tk.Label(hk_left, text="Bấm vào nút bên phải để đổi", font=FONT_BODY, bg=BG_CARD, fg=TEXT_MUTED).pack(
            anchor="w"
        )

        self.btn_hotkey = make_flat_button(
            row_hk, "Ctrl+Space", self._start_record_hotkey, padx=14, pady=5, width=15
        )
        self.btn_hotkey.pack(side="right")

        # 3. Save button learning row
        row_save = tk.Frame(card, bg=BG_CARD)
        row_save.pack(fill="x")

        save_left = tk.Frame(row_save, bg=BG_CARD)
        save_left.pack(side="left")
        tk.Label(save_left, text="Nút Lưu máy scan", font=FONT_LABEL, bg=BG_CARD, fg=TEXT_PRIMARY).pack(
            anchor="w"
        )
        self.lbl_coord = tk.Label(save_left, text="Chưa học", font=FONT_BODY, bg=BG_CARD, fg=TEXT_MUTED)
        self.lbl_coord.pack(anchor="w")

        self.btn_pick = make_flat_button(
            row_save, "Học nút Lưu (3s)", self._start_pick_save_coord, padx=14, pady=5, width=15
        )
        self.btn_pick.pack(side="right")

        # Footer buttons
        footer = tk.Frame(outer, bg=BG_APP)
        footer.pack(fill="x")

        self.btn_toggle = make_flat_button(
            footer, "Bật lắng nghe", self.toggle_listening, primary=True, padx=18, pady=7
        )
        self.btn_toggle.pack(side="left")

        make_flat_button(footer, "Ẩn xuống khay", self.hide_settings, padx=14, pady=7).pack(
            side="right"
        )

        # Subtle status line
        self.lbl_status = tk.Label(outer, text="", font=FONT_BODY, bg=BG_APP, fg=TEXT_MUTED)
        self.lbl_status.pack(anchor="w", pady=(10, 0))

    def _apply_config_to_ui(self) -> None:
        self.var_watch_dir.set(self.config.get("watch_dir", ""))
        self.btn_hotkey.configure(text=self.config.get("hotkey_name", "Ctrl+Space"))
        self._update_coord_label()

    def _set_status(self, text: str, color: str = TEXT_MUTED) -> None:
        self.root.after(0, lambda: self.lbl_status.configure(text=text, fg=color))

    def _update_coord_label(self) -> None:
        target = self.config.get("save_target")
        if isinstance(target, dict) and target.get("abs_x") is not None:
            if target.get("is_child_control"):
                btn = target.get("ctrl_text") or target.get("ctrl_class") or f"ID={target.get('ctrl_id')}"
                self.lbl_coord.configure(text=f"✓ Đã học nút [{btn}]", fg=PILL_ON_FG)
            else:
                win = target.get("root_title") or "cửa sổ Lưu"
                self.lbl_coord.configure(text=f"✓ Đã học trong '{win}'", fg=PILL_ON_FG)
        else:
            self.lbl_coord.configure(text="Chưa học (tùy chọn)", fg=TEXT_MUTED)

    def _normalize_and_save_dir(self) -> None:
        raw = self.var_watch_dir.get().strip().strip('"').strip("'")
        if raw != self.var_watch_dir.get():
            self.var_watch_dir.set(raw)
        self._save_config()

    def _choose_dir(self) -> None:
        initial = self.var_watch_dir.get() or str(Path.home())
        chosen = filedialog.askdirectory(title="Chọn thư mục làm việc", initialdir=initial)
        if chosen:
            self.var_watch_dir.set(chosen)
            self._save_config()

    def _open_dir(self) -> None:
        self._normalize_and_save_dir()
        d = self.var_watch_dir.get().strip()
        if d and Path(d).is_dir():
            os.startfile(d)
        else:
            self.show_settings()
            messagebox.showinfo("Chưa có thư mục", "Vui lòng chọn hoặc dán thư mục làm việc trước.")

    def _start_record_hotkey(self) -> None:
        if self.recording_hotkey:
            return
        self.recording_hotkey = True
        self._was_listening_before_record = self.is_listening
        if self.is_listening:
            self.listener.stop()
        self.btn_hotkey.configure(
            text="Nhấn phím...", bg=ACCENT, fg="#FFFFFF", highlightbackground=ACCENT
        )
        self._set_status("Nhấn phím hoặc tổ hợp phím bất kỳ (Esc để hủy)...", ACCENT)
        self.root.bind("<KeyPress>", self._on_record_keypress)
        self.root.focus_force()

    def _reset_hotkey_btn_style(self, label: str) -> None:
        self.btn_hotkey.configure(
            text=label, bg=BTN_SEC_BG, fg=TEXT_PRIMARY, highlightbackground=BORDER
        )

    def _on_record_keypress(self, event: tk.Event) -> None:
        if not self.recording_hotkey:
            return
        vk = int(event.keycode)
        if vk in MODIFIER_VKS:
            return

        self.recording_hotkey = False
        self.root.unbind("<KeyPress>")

        if vk == 0x1B:
            self._reset_hotkey_btn_style(self.config.get("hotkey_name", "Ctrl+Space"))
            self._set_status("Đã hủy đổi phím tắt.", TEXT_MUTED)
            if self._was_listening_before_record:
                self.start_listening()
            return

        mods = get_active_modifiers()
        key_label = event.keysym
        if key_label == "space":
            key_label = "Space"
        elif len(key_label) == 1:
            key_label = key_label.upper()

        hk_name = format_hotkey(mods, key_label)
        self.config["hotkey_name"] = hk_name
        self.config["hotkey_mods"] = mods
        self.config["hotkey_vk"] = vk
        self._save_config()
        self._reset_hotkey_btn_style(hk_name)
        self._set_status(f"✓ Đã đặt phím tắt: {hk_name}", PILL_ON_FG)

        if self._was_listening_before_record:
            self.start_listening()

    def _start_pick_save_coord(self) -> None:
        self.btn_pick.configure(state="disabled")
        self._countdown_pick(3)

    def _countdown_pick(self, sec_left: int) -> None:
        if sec_left > 0:
            self.lbl_coord.configure(text=f"Di chuột lên nút Lưu... ({sec_left}s)", fg=ACCENT)
            self.root.after(1000, lambda: self._countdown_pick(sec_left - 1))
        else:
            target = inspect_element_at_cursor()
            self.config["save_target"] = target
            self._save_config()
            self._update_coord_label()
            self.btn_pick.configure(state="normal")
            try:
                winsound.MessageBeep(winsound.MB_OK)
            except Exception:
                pass

    def _tray_toggle_label(self) -> str:
        hk = self.config.get("hotkey_name", "Ctrl+Space")
        return f"Tắt lắng nghe (đang bật {hk})" if self.is_listening else f"Bật lắng nghe ({hk})"

    def show_settings(self) -> None:
        self.root.deiconify()
        self.root.lift()
        self.root.focus_force()

    def hide_settings(self) -> None:
        self._normalize_and_save_dir()
        self.root.withdraw()

    def toggle_listening(self) -> None:
        if self.is_listening:
            self.stop_listening()
        else:
            self.start_listening()

    def start_listening(self) -> None:
        self._normalize_and_save_dir()
        watch_dir = self.var_watch_dir.get().strip()
        if not watch_dir or not Path(watch_dir).is_dir():
            self.show_settings()
            messagebox.showwarning(
                "Chưa chọn thư mục",
                "Vui lòng dán hoặc chọn 'Thư mục làm việc' hợp lệ trước khi bật.",
            )
            return

        self._save_config()
        hk_name = self.config.get("hotkey_name", "Ctrl+Space")
        hk_mods = int(self.config.get("hotkey_mods", MOD_CONTROL))
        hk_vk = int(self.config.get("hotkey_vk", 0x20))
        if not self.listener.start(hk_mods, hk_vk):
            self.show_settings()
            messagebox.showerror(
                "Lỗi phím tắt",
                f"Không thể đăng ký phím {hk_name}. Hãy bấm vào nút Phím tắt để chọn phím khác.",
            )
            return

        self.is_listening = True
        self.btn_toggle.configure(
            text="Tắt lắng nghe", bg=DANGER, activebackground=DANGER_HOVER, highlightbackground=DANGER
        )
        self.btn_toggle._base_bg = DANGER
        self.btn_toggle._hover_bg = DANGER_HOVER
        self.lbl_pill.configure(text=f"● Đang chạy ({hk_name})", bg=PILL_ON_BG, fg=PILL_ON_FG)
        self._set_status(f"Sẵn sàng — bấm {hk_name} sau khi scan xong.", PILL_ON_FG)
        self.tray.update_tooltip(f"Số Hóa Hồ Sơ - Đang bật ({hk_name})")

    def stop_listening(self) -> None:
        self.listener.stop()
        self.is_listening = False
        self.btn_toggle.configure(
            text="Bật lắng nghe", bg=ACCENT, activebackground=ACCENT_HOVER, highlightbackground=ACCENT
        )
        self.btn_toggle._base_bg = ACCENT
        self.btn_toggle._hover_bg = ACCENT_HOVER
        self.lbl_pill.configure(text="● Đang tắt", bg=PILL_OFF_BG, fg=PILL_OFF_FG)
        self._set_status("Đã tạm dừng lắng nghe.", TEXT_MUTED)
        self.tray.update_tooltip("Số Hóa Hồ Sơ - Đang tắt")

    def _on_hotkey_triggered(self) -> None:
        self.root.after(0, self._start_auto_workflow)

    def _start_auto_workflow(self) -> None:
        if self.workflow_busy:
            return
        self._normalize_and_save_dir()
        watch_dir = Path(self.var_watch_dir.get().strip())
        if not watch_dir.is_dir():
            return

        self.workflow_busy = True
        delay_right = int(self.config.get("delay_after_right_ms", 150)) / 1000.0
        save_target = self.config.get("save_target")
        dialog_wait = float(self.config.get("dialog_wait_seconds", 5.0))

        def _send_keys_then_prompt():
            try:
                send_key(VK_RIGHT)
                time.sleep(delay_right)
                send_key(VK_RETURN)
                if isinstance(save_target, dict) and save_target.get("abs_x") is not None:
                    time.sleep(0.15)
                    wait_and_click_target(save_target, timeout_sec=dialog_wait)
            except Exception:
                pass
            self.root.after(0, lambda: self._open_case_dialog(watch_dir))

        threading.Thread(target=_send_keys_then_prompt, daemon=True).start()

    def _open_case_dialog(self, watch_dir: Path) -> None:
        if self.active_dialog is not None:
            try:
                self.active_dialog.destroy()
            except Exception:
                pass

        def _on_submit(folder_name: str):
            self.active_dialog = None
            self.workflow_busy = False
            threading.Thread(
                target=self._gather_all_loose_files,
                args=(watch_dir, folder_name),
                daemon=True,
            ).start()

        def _on_cancel():
            self.active_dialog = None
            self.workflow_busy = False

        self.active_dialog = CaseCodeDialog(self.root, _on_submit, _on_cancel)

    def _gather_all_loose_files(self, watch_dir: Path, folder_name: str) -> None:
        dest_dir = watch_dir / folder_name
        try:
            dest_dir.mkdir(parents=True, exist_ok=True)
        except OSError as e:
            self._set_status(f"Lỗi tạo thư mục: {e}", DANGER)
            return

        quiet_sec = float(self.config.get("quiet_seconds", 1.2))
        timeout_sec = float(self.config.get("timeout_seconds", 20.0))
        start_time = time.monotonic()
        last_activity_time: float | None = None
        moved_count = 0
        seen_sizes: dict[str, int] = {}

        while True:
            candidates = list_loose_scan_files(watch_dir)
            if candidates:
                last_activity_time = time.monotonic()
                for fpath in candidates:
                    if not is_file_ready(fpath):
                        continue
                    try:
                        cur_size = fpath.stat().st_size
                    except OSError:
                        continue

                    prev_size = seen_sizes.get(fpath.name)
                    if prev_size is None or prev_size != cur_size:
                        seen_sizes[fpath.name] = cur_size
                        continue

                    target = unique_destination_path(dest_dir, fpath.name)
                    try:
                        shutil.move(str(fpath), str(target))
                        moved_count += 1
                        seen_sizes.pop(fpath.name, None)
                        last_activity_time = time.monotonic()
                    except OSError:
                        pass

            now = time.monotonic()
            if last_activity_time is not None and not candidates:
                if now - last_activity_time >= quiet_sec:
                    break

            if now - start_time >= timeout_sec:
                break

            time.sleep(0.2)

        if moved_count > 0:
            self._set_status(f"✓ Đã gom {moved_count} file vào '{folder_name}'", PILL_ON_FG)
            try:
                winsound.MessageBeep(winsound.MB_OK)
            except Exception:
                pass
        else:
            self._set_status(f"Đã tạo '{folder_name}' (chưa thấy file ảnh/PDF)", TEXT_MUTED)

    def quit_app(self) -> None:
        self._save_config()
        self.listener.stop()
        self.tray.stop()
        self.root.destroy()


def main() -> None:
    root = tk.Tk()
    SoHoaApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
