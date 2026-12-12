import ctypes
import json
import os
import re
import shutil
import threading
import time
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
import winsound

from stats_manager import DEFAULT_PRICE_PER_CASE, StatsManager, format_duration, format_vnd
from win32_helper import (
    HOTKEY_MAP,
    VK_RETURN,
    VK_RIGHT,
    GlobalHotkeyListener,
    SystemTrayIcon,
    capture_save_button_template,
    enable_dpi_awareness,
    force_foreground,
    send_key,
    wait_and_click_target,
)

APP_TITLE = "Số Hóa Hồ Sơ v2"
BASE_DIR = Path(__file__).resolve().parent
CONFIG_PATH = BASE_DIR / "config.json"
SAVE_BTN_PATH = BASE_DIR / "save_btn.png"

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
    "current_case_code": "",
    "hotkey": "Ctrl",
    "hotkey_new_case": "F3",
    "price_per_case": DEFAULT_PRICE_PER_CASE,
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
    padx: int = 12,
    pady: int = 5,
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
    """
    2-field always-on-top dialog for v2 workflow:
      - Field 1: Mã hồ sơ (auto-jumps focus to Field 2 when 5 digits are entered)
      - Field 2: Tên thư mục con (press Enter to submit)
    """

    def __init__(self, parent: tk.Tk, initial_case_code: str, new_case: bool, on_submit, on_cancel):
        super().__init__(parent)
        self.on_submit = on_submit
        self.on_cancel = on_cancel
        self._closed = False
        self._new_case = new_case

        self.title("Nhập mã hồ sơ & thư mục con")
        self.configure(bg=BG_CARD)
        self.resizable(False, False)
        self.attributes("-topmost", True)

        wrap = tk.Frame(self, bg=BG_CARD, padx=22, pady=18)
        wrap.pack(fill="both", expand=True)

        header_text = "Hồ sơ mới" if new_case else "Tiếp tục hồ sơ hiện tại"
        tk.Label(
            wrap,
            text=header_text,
            font=("Segoe UI Semibold", 12),
            bg=BG_CARD,
            fg=TEXT_PRIMARY,
        ).pack(anchor="w")

        tk.Label(
            wrap,
            text="Gõ đủ 5 số Mã hồ sơ sẽ tự nhảy xuống Tên thư mục con → Enter để gom",
            font=FONT_BODY,
            bg=BG_CARD,
            fg=TEXT_MUTED,
        ).pack(anchor="w", pady=(2, 12))

        # Field 1: Mã hồ sơ
        tk.Label(wrap, text="Mã hồ sơ (5 chữ số)", font=FONT_LABEL, bg=BG_CARD, fg=TEXT_PRIMARY).pack(
            anchor="w", pady=(0, 4)
        )
        case_box = tk.Frame(
            wrap,
            bg=BG_CARD,
            highlightthickness=2,
            highlightbackground=BORDER_FOCUS if new_case else BORDER,
            highlightcolor=BORDER_FOCUS,
            padx=8,
            pady=5,
        )
        case_box.pack(fill="x", pady=(0, 10))

        self.var_case = tk.StringVar(value="" if new_case else initial_case_code)
        self.entry_case = tk.Entry(
            case_box,
            textvariable=self.var_case,
            font=("Segoe UI", 12),
            bg=BG_CARD,
            fg=TEXT_PRIMARY,
            relief="flat",
            bd=0,
            width=28,
            insertbackground=ACCENT,
        )
        self.entry_case.pack(fill="x")
        self.var_case.trace_add("write", self._on_case_changed)

        # Field 2: Tên thư mục con
        tk.Label(wrap, text="Tên thư mục con", font=FONT_LABEL, bg=BG_CARD, fg=TEXT_PRIMARY).pack(
            anchor="w", pady=(0, 4)
        )
        sub_box = tk.Frame(
            wrap,
            bg=BG_CARD,
            highlightthickness=2,
            highlightbackground=BORDER if new_case else BORDER_FOCUS,
            highlightcolor=BORDER_FOCUS,
            padx=8,
            pady=5,
        )
        sub_box.pack(fill="x", pady=(0, 14))

        self.var_sub = tk.StringVar()
        self.entry_sub = tk.Entry(
            sub_box,
            textvariable=self.var_sub,
            font=("Segoe UI", 12),
            bg=BG_CARD,
            fg=TEXT_PRIMARY,
            relief="flat",
            bd=0,
            width=28,
            insertbackground=ACCENT,
        )
        self.entry_sub.pack(fill="x")

        btn_row = tk.Frame(wrap, bg=BG_CARD)
        btn_row.pack(fill="x")

        make_flat_button(btn_row, "Xác nhận", self._submit, primary=True, padx=16, pady=6).pack(
            side="right", padx=(8, 0)
        )
        make_flat_button(btn_row, "Hủy", self._cancel, padx=14, pady=6).pack(side="right")

        self.entry_case.bind("<Return>", lambda _e: self.entry_sub.focus_set())
        self.entry_sub.bind("<Return>", lambda _e: self._submit())
        self.bind("<Escape>", lambda _e: self._cancel())
        self.protocol("WM_DELETE_WINDOW", self._cancel)

        self.update_idletasks()
        w, h = self.winfo_width(), self.winfo_height()
        sw, sh = self.winfo_screenwidth(), self.winfo_screenheight()
        self.geometry(f"+{(sw - w) // 2}+{(sh - h) // 3}")

        self.after(30, self._focus_input)

    def _on_case_changed(self, *_args) -> None:
        val = self.var_case.get().strip()
        if len(val) == 5 and val.isdigit():
            self.entry_sub.focus_set()

    def _focus_input(self) -> None:
        try:
            self.lift()
            self.focus_force()
            hwnd = self.winfo_id()
            parent_hwnd = ctypes.windll.user32.GetParent(hwnd)
            force_foreground(parent_hwnd or hwnd)
        except Exception:
            pass
        if not self._new_case and self.var_case.get().strip():
            self.entry_sub.focus_set()
        else:
            self.entry_case.focus_set()

    def _submit(self) -> None:
        if self._closed:
            return
        raw_case = sanitize_folder_name(self.var_case.get())
        raw_sub = sanitize_folder_name(self.var_sub.get())
        if not raw_case:
            self.entry_case.focus_set()
            winsound.MessageBeep(winsound.MB_ICONEXCLAMATION)
            return
        if not raw_sub:
            self.entry_sub.focus_set()
            winsound.MessageBeep(winsound.MB_ICONEXCLAMATION)
            return
        self._closed = True
        self.destroy()
        self.on_submit(raw_case, raw_sub)

    def _cancel(self) -> None:
        if self._closed:
            return
        self._closed = True
        self.destroy()
        self.on_cancel()


class StatsReportDialog(tk.Toplevel):
    """Detailed productivity, earnings, folder count, daily history (Treeview), and CSV export."""

    def __init__(self, parent: tk.Tk, app: "SoHoaApp"):
        super().__init__(parent)
        self.app = app
        self.stats = app.stats

        self.title("Thống kê / Báo cáo Số Hóa")
        self.configure(bg=BG_APP)
        self.resizable(True, True)
        self.minsize(820, 520)

        outer = tk.Frame(self, bg=BG_APP, padx=18, pady=16)
        outer.pack(fill="both", expand=True)

        # Header + Price editor
        top = tk.Frame(outer, bg=BG_APP)
        top.pack(fill="x", pady=(0, 12))

        tk.Label(top, text="Báo cáo năng suất & thu nhập", font=FONT_TITLE, bg=BG_APP, fg=TEXT_PRIMARY).pack(
            side="left"
        )

        price_box = tk.Frame(top, bg=BG_APP)
        price_box.pack(side="right")
        tk.Label(price_box, text="Đơn giá (VNĐ/bộ):", font=FONT_LABEL, bg=BG_APP, fg=TEXT_PRIMARY).pack(
            side="left", padx=(0, 6)
        )
        self.var_price = tk.StringVar(value=str(self.app.config.get("price_per_case", DEFAULT_PRICE_PER_CASE)))
        entry_price = tk.Entry(price_box, textvariable=self.var_price, font=FONT_INPUT, width=9)
        entry_price.pack(side="left", padx=(0, 6))
        entry_price.bind("<Return>", lambda _e: self._save_price())
        make_flat_button(price_box, "Lưu giá", self._save_price, primary=True, padx=10, pady=3).pack(side="left")

        # Today summary card (4 meaningful KPIs)
        card_today = tk.Frame(
            outer, bg=BG_CARD, highlightthickness=1, highlightbackground=BORDER, padx=14, pady=12
        )
        card_today.pack(fill="x", pady=(0, 10))

        tk.Label(card_today, text="Hôm nay (tự bỏ qua khoảng nghỉ > 20 phút)", font=FONT_LABEL, bg=BG_CARD, fg=ACCENT).pack(anchor="w")
        self.lbl_today = tk.Label(card_today, text="", font=("Segoe UI Semibold", 10), bg=BG_CARD, fg=TEXT_PRIMARY)
        self.lbl_today.pack(anchor="w", pady=(5, 2))
        self.lbl_speed = tk.Label(card_today, text="", font=("Segoe UI Semibold", 9), bg=BG_CARD, fg=TEXT_PRIMARY)
        self.lbl_speed.pack(anchor="w", pady=(0, 2))

        # Direct watch_dir folder count
        self.lbl_disk = tk.Label(card_today, text="", font=FONT_BODY, bg=BG_CARD, fg=PILL_ON_FG)
        self.lbl_disk.pack(anchor="w", pady=(4, 0))

        # Daily history Treeview
        tk.Label(outer, text="Lịch sử theo ngày", font=FONT_LABEL, bg=BG_APP, fg=TEXT_PRIMARY).pack(
            anchor="w", pady=(4, 6)
        )
        tree_wrap = tk.Frame(outer, bg=BG_CARD, highlightthickness=1, highlightbackground=BORDER)
        tree_wrap.pack(fill="both", expand=True, pady=(0, 12))

        cols = ("date", "cases", "subfolders", "files", "active", "min_per_case", "speed", "vnd_per_hour", "earnings")
        self.tree = ttk.Treeview(tree_wrap, columns=cols, show="headings", height=10)
        headers = {
            "date": ("Ngày", 92),
            "cases": ("Số bộ", 60),
            "subfolders": ("Mục con", 68),
            "files": ("Tổng file", 68),
            "active": ("Đã làm", 74),
            "min_per_case": ("Phút/bộ", 72),
            "speed": ("Bộ/giờ", 68),
            "vnd_per_hour": ("VNĐ/giờ", 105),
            "earnings": ("Thành tiền", 110),
        }
        for c, (label, w) in headers.items():
            self.tree.heading(c, text=label)
            self.tree.column(c, width=w, anchor="center")

        vsb = ttk.Scrollbar(tree_wrap, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=vsb.set)
        self.tree.pack(side="left", fill="both", expand=True)
        vsb.pack(side="right", fill="y")

        # Footer buttons
        footer = tk.Frame(outer, bg=BG_APP)
        footer.pack(fill="x")
        make_flat_button(footer, "Xuất CSV", self._export_csv, primary=True, padx=14, pady=6).pack(side="left")
        make_flat_button(footer, "Làm mới", self.refresh, padx=12, pady=6).pack(side="left", padx=(8, 0))
        make_flat_button(footer, "Đóng", self.destroy, padx=14, pady=6).pack(side="right")

        self.refresh()

    def _get_price(self) -> int:
        try:
            p = int(self.var_price.get().strip().replace(".", "").replace(",", ""))
            return max(0, p)
        except ValueError:
            return int(self.app.config.get("price_per_case", DEFAULT_PRICE_PER_CASE))

    def _save_price(self) -> None:
        price = self._get_price()
        self.var_price.set(str(price))
        self.app.config["price_per_case"] = price
        self.app._save_config()
        self.app._refresh_quick_stats()
        self.refresh()

    def refresh(self) -> None:
        price = self._get_price()
        today = self.stats.get_today_summary(price_per_case=price)
        self.lbl_today.configure(
            text=(
                f"Đã làm: {format_duration(today['active_minutes'])}  |  "
                f"Thu nhập: {format_vnd(today['earnings'])}  ({format_vnd(today['vnd_per_hour'])}/giờ)"
            )
        )
        self.lbl_speed.configure(
            text=(
                f"Tốc độ: {today['minutes_per_case']:.1f} phút/bộ  ({today['cases_per_hour']:.1f} bộ/giờ)  |  "
                f"Khối lượng: {today['cases']} bộ / {today['subfolders']} mục con / {today['files']} file"
            )
        )

        watch_dir = self.app.config.get("watch_dir", "")
        disk = self.stats.count_folders_in_watch_dir(watch_dir)
        self.lbl_disk.configure(
            text=(
                f"Đếm trực tiếp trong thư mục scan: {disk['case_folders']} bộ hồ sơ  |  "
                f"{disk['subfolders']} thư mục con  |  {disk['files']} file"
            )
        )

        for item in self.tree.get_children():
            self.tree.delete(item)
        for row in self.stats.get_daily_history(price_per_case=price):
            self.tree.insert(
                "",
                "end",
                values=(
                    row["date"],
                    row["cases"],
                    row["subfolders"],
                    row["files"],
                    format_duration(row["active_minutes"]),
                    f"{row['minutes_per_case']:.1f}",
                    f"{row['cases_per_hour']:.1f}",
                    format_vnd(row["vnd_per_hour"]),
                    format_vnd(row["earnings"]),
                ),
            )

    def _export_csv(self) -> None:
        path = filedialog.asksaveasfilename(
            parent=self,
            title="Xuất báo cáo CSV",
            defaultextension=".csv",
            filetypes=[("CSV files", "*.csv")],
            initialfile="bao_cao_so_hoa.csv",
        )
        if not path:
            return
        if self.stats.export_csv(path, price_per_case=self._get_price()):
            messagebox.showinfo("Xuất CSV thành công", f"Đã lưu báo cáo tại:\n{path}", parent=self)
        else:
            messagebox.showerror("Lỗi xuất CSV", "Không thể ghi file CSV.", parent=self)


class SoHoaApp:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.root.title(APP_TITLE)
        self.root.configure(bg=BG_APP)
        self.root.resizable(False, False)

        self.config = self._load_config()
        self.stats = StatsManager()

        self.listener_continue = GlobalHotkeyListener(lambda: self._on_hotkey_triggered(new_case=False))
        self.listener_new_case = GlobalHotkeyListener(lambda: self._on_hotkey_triggered(new_case=True))
        self.is_listening = False
        self.workflow_busy = False
        self.active_dialog: CaseCodeDialog | None = None

        self._build_ui()
        self._apply_config_to_ui()
        self._refresh_quick_stats()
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
        # Ensure hotkeys are valid and not identical
        if cfg.get("hotkey") not in HOTKEY_MAP:
            cfg["hotkey"] = "Ctrl"
        if cfg.get("hotkey_new_case") not in HOTKEY_MAP:
            cfg["hotkey_new_case"] = "F3"
        if cfg["hotkey"] == cfg["hotkey_new_case"]:
            cfg["hotkey_new_case"] = "F3" if cfg["hotkey"] != "F3" else "F4"
        return cfg

    def _save_config(self) -> None:
        if hasattr(self, "var_watch_dir"):
            self.config["watch_dir"] = self.var_watch_dir.get().strip().strip('"').strip("'")
        if hasattr(self, "var_current_case"):
            self.config["current_case_code"] = sanitize_folder_name(self.var_current_case.get())
        try:
            with open(CONFIG_PATH, "w", encoding="utf-8") as f:
                json.dump(self.config, f, ensure_ascii=False, indent=2)
        except Exception:
            pass

    def _build_ui(self) -> None:
        outer = tk.Frame(self.root, bg=BG_APP, padx=20, pady=16)
        outer.pack(fill="both", expand=True)

        # Header: Title + Status Pill
        header = tk.Frame(outer, bg=BG_APP)
        header.pack(fill="x", pady=(0, 12))

        tk.Label(header, text="Số Hóa Hồ Sơ v2", font=FONT_TITLE, bg=BG_APP, fg=TEXT_PRIMARY).pack(side="left")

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
            outer, bg=BG_CARD, highlightthickness=1, highlightbackground=BORDER, padx=18, pady=14
        )
        card.pack(fill="x", pady=(0, 12))

        # 1. Watch folder
        tk.Label(card, text="Thư mục làm việc", font=FONT_LABEL, bg=BG_CARD, fg=TEXT_PRIMARY).pack(
            anchor="w", pady=(0, 5)
        )
        row_dir = tk.Frame(card, bg=BG_CARD)
        row_dir.pack(fill="x", pady=(0, 12))

        input_wrap = tk.Frame(
            row_dir, bg=BG_CARD, highlightthickness=1, highlightbackground=BORDER, padx=8, pady=4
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

        make_flat_button(row_dir, "Chọn", self._choose_dir, padx=12, pady=4).pack(side="left", padx=(0, 6))
        make_flat_button(row_dir, "Mở", self._open_dir, padx=10, pady=4).pack(side="left")

        # 2. Current case code (v2)
        row_case = tk.Frame(card, bg=BG_CARD)
        row_case.pack(fill="x", pady=(0, 12))
        tk.Label(row_case, text="Mã hồ sơ hiện tại:", font=FONT_LABEL, bg=BG_CARD, fg=TEXT_PRIMARY).pack(
            side="left", padx=(0, 8)
        )
        case_wrap = tk.Frame(
            row_case, bg=BG_CARD, highlightthickness=1, highlightbackground=BORDER, padx=8, pady=3
        )
        case_wrap.pack(side="left")
        self.var_current_case = tk.StringVar()
        entry_cur = tk.Entry(
            case_wrap,
            textvariable=self.var_current_case,
            font=FONT_INPUT,
            bg=BG_CARD,
            fg=TEXT_PRIMARY,
            relief="flat",
            bd=0,
            width=14,
            insertbackground=ACCENT,
        )
        entry_cur.pack()
        entry_cur.bind("<FocusOut>", lambda _e: self._save_config())
        entry_cur.bind("<Return>", lambda _e: self._save_config())

        tk.Frame(card, bg=BORDER, height=1).pack(fill="x", pady=(0, 12))

        # 3. Two Hotkeys
        hk_options = list(HOTKEY_MAP.keys())

        row_hk1 = tk.Frame(card, bg=BG_CARD)
        row_hk1.pack(fill="x", pady=(0, 8))
        tk.Label(
            row_hk1, text="Phím tiếp tục mã cũ", font=FONT_LABEL, bg=BG_CARD, fg=TEXT_PRIMARY
        ).pack(side="left")
        self.var_hk1 = tk.StringVar()
        self.cmb_hk1 = ttk.Combobox(
            row_hk1, textvariable=self.var_hk1, values=hk_options, state="readonly", width=14
        )
        self.cmb_hk1.pack(side="right")
        self.cmb_hk1.bind("<<ComboboxSelected>>", lambda _e: self._on_hotkey_changed("hotkey"))

        row_hk2 = tk.Frame(card, bg=BG_CARD)
        row_hk2.pack(fill="x", pady=(0, 12))
        tk.Label(
            row_hk2, text="Phím nhập mã hồ sơ mới", font=FONT_LABEL, bg=BG_CARD, fg=TEXT_PRIMARY
        ).pack(side="left")
        self.var_hk2 = tk.StringVar()
        self.cmb_hk2 = ttk.Combobox(
            row_hk2, textvariable=self.var_hk2, values=hk_options, state="readonly", width=14
        )
        self.cmb_hk2.pack(side="right")
        self.cmb_hk2.bind("<<ComboboxSelected>>", lambda _e: self._on_hotkey_changed("hotkey_new_case"))

        tk.Frame(card, bg=BORDER, height=1).pack(fill="x", pady=(0, 12))

        # 4. Save button learning + custom image picker
        row_save = tk.Frame(card, bg=BG_CARD)
        row_save.pack(fill="x")

        save_left = tk.Frame(row_save, bg=BG_CARD)
        save_left.pack(side="left")
        tk.Label(save_left, text="Nút Lưu máy scan", font=FONT_LABEL, bg=BG_CARD, fg=TEXT_PRIMARY).pack(
            anchor="w"
        )
        self.lbl_coord = tk.Label(save_left, text="Chưa học", font=FONT_BODY, bg=BG_CARD, fg=TEXT_MUTED)
        self.lbl_coord.pack(anchor="w")

        save_btns = tk.Frame(row_save, bg=BG_CARD)
        save_btns.pack(side="right")
        self.btn_pick = make_flat_button(
            save_btns, "Học nút Lưu (3s)", self._start_pick_save_coord, padx=10, pady=5
        )
        self.btn_pick.pack(side="left", padx=(0, 6))
        make_flat_button(
            save_btns, "Chọn ảnh nút Lưu...", self._choose_save_image, padx=10, pady=5
        ).pack(side="left")

        # Quick stats summary line
        stats_bar = tk.Frame(
            outer, bg=BG_CARD, highlightthickness=1, highlightbackground=BORDER, padx=14, pady=8
        )
        stats_bar.pack(fill="x", pady=(0, 12))
        self.lbl_quick_stats = tk.Label(
            stats_bar, text="Hôm nay: 0 bộ | 0 đ", font=FONT_BODY, bg=BG_CARD, fg=TEXT_PRIMARY
        )
        self.lbl_quick_stats.pack(side="left")
        make_flat_button(
            stats_bar, "Thống kê / Báo cáo", self._open_stats_report, padx=10, pady=3
        ).pack(side="right")

        # Footer buttons
        footer = tk.Frame(outer, bg=BG_APP)
        footer.pack(fill="x")

        self.btn_toggle = make_flat_button(
            footer, "Bật lắng nghe", self.toggle_listening, primary=True, padx=18, pady=7
        )
        self.btn_toggle.pack(side="left")

        make_flat_button(footer, "Ẩn xuống khay", self.hide_settings, padx=14, pady=7).pack(side="right")

        # Subtle status line
        self.lbl_status = tk.Label(outer, text="", font=FONT_BODY, bg=BG_APP, fg=TEXT_MUTED)
        self.lbl_status.pack(anchor="w", pady=(8, 0))

    def _apply_config_to_ui(self) -> None:
        self.var_watch_dir.set(self.config.get("watch_dir", ""))
        self.var_current_case.set(self.config.get("current_case_code", ""))
        self.var_hk1.set(self.config.get("hotkey", "Ctrl"))
        self.var_hk2.set(self.config.get("hotkey_new_case", "F3"))
        self._update_coord_label()

    def _refresh_quick_stats(self) -> None:
        price = int(self.config.get("price_per_case", DEFAULT_PRICE_PER_CASE))
        today = self.stats.get_today_summary(price_per_case=price)
        text = (
            f"Hôm nay: {today['cases']} bộ | {format_duration(today['active_minutes'])} | "
            f"{format_vnd(today['earnings'])} ({format_vnd(today['vnd_per_hour'])}/h)"
        )
        self.root.after(0, lambda: self.lbl_quick_stats.configure(text=text))

    def _open_stats_report(self) -> None:
        StatsReportDialog(self.root, self)

    def _set_status(self, text: str, color: str = TEXT_MUTED) -> None:
        self.root.after(0, lambda: self.lbl_status.configure(text=text, fg=color))

    def _update_coord_label(self) -> None:
        target = self.config.get("save_target")
        if isinstance(target, dict):
            has_tpl = bool(target.get("template_path") and os.path.isfile(target["template_path"]))
            if has_tpl:
                win = target.get("root_title") or Path(target["template_path"]).name
                self.lbl_coord.configure(text=f"✓ Đã có ảnh mẫu ({win})", fg=PILL_ON_FG)
                return
            if target.get("abs_x") is not None:
                win = target.get("root_title") or "cửa sổ Lưu"
                self.lbl_coord.configure(text=f"✓ Đã học trong '{win}'", fg=PILL_ON_FG)
                return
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

    def _on_hotkey_changed(self, which: str) -> None:
        hk1 = self.var_hk1.get()
        hk2 = self.var_hk2.get()
        if hk1 == hk2:
            messagebox.showwarning(
                "Trùng phím tắt",
                "Phím tiếp tục mã cũ và phím mã hồ sơ mới không được trùng nhau!",
            )
            self.var_hk1.set(self.config.get("hotkey", "Ctrl"))
            self.var_hk2.set(self.config.get("hotkey_new_case", "F3"))
            return
        self.config["hotkey"] = hk1
        self.config["hotkey_new_case"] = hk2
        self._save_config()
        self._set_status(f"✓ Đã đặt phím tắt: Tiếp tục [{hk1}] | Mã mới [{hk2}]", PILL_ON_FG)
        if self.is_listening:
            self.stop_listening()
            self.start_listening()

    def _start_pick_save_coord(self) -> None:
        self.btn_pick.configure(state="disabled")
        self._countdown_pick(3)

    def _countdown_pick(self, sec_left: int) -> None:
        if sec_left > 0:
            self.lbl_coord.configure(text=f"Di chuột lên nút Lưu... ({sec_left}s)", fg=ACCENT)
            self.root.after(1000, lambda: self._countdown_pick(sec_left - 1))
        else:
            target = capture_save_button_template(str(SAVE_BTN_PATH), width=84, height=32)
            self.config["save_target"] = target
            self._save_config()
            self._update_coord_label()
            self.btn_pick.configure(state="normal")
            self._set_status("✓ Đã học & chụp ảnh mẫu nút Lưu (84x32).", PILL_ON_FG)
            try:
                winsound.MessageBeep(winsound.MB_OK)
            except Exception:
                pass

    def _choose_save_image(self) -> None:
        chosen = filedialog.askopenfilename(
            title="Chọn ảnh nút Lưu (PNG/JPG/BMP)",
            filetypes=[("Image files", "*.png;*.jpg;*.jpeg;*.bmp")],
        )
        if not chosen:
            return
        target = self.config.get("save_target")
        if not isinstance(target, dict):
            target = {}
        target["template_path"] = os.path.abspath(chosen)
        self.config["save_target"] = target
        self._save_config()
        self._update_coord_label()
        self._set_status(f"✓ Đã chọn ảnh nút Lưu: {Path(chosen).name}", PILL_ON_FG)

    def _tray_toggle_label(self) -> str:
        hk1 = self.config.get("hotkey", "Ctrl")
        hk2 = self.config.get("hotkey_new_case", "F3")
        return f"Tắt lắng nghe ({hk1} / {hk2})" if self.is_listening else f"Bật lắng nghe ({hk1} / {hk2})"

    def show_settings(self) -> None:
        self._refresh_quick_stats()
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
        hk1 = self.config.get("hotkey", "Ctrl")
        hk2 = self.config.get("hotkey_new_case", "F3")
        mods1, vk1 = HOTKEY_MAP[hk1]
        mods2, vk2 = HOTKEY_MAP[hk2]

        if not self.listener_continue.start(mods1, vk1):
            self.show_settings()
            messagebox.showerror("Lỗi phím tắt", f"Không thể đăng ký phím {hk1}. Hãy chọn phím khác.")
            return
        if not self.listener_new_case.start(mods2, vk2):
            self.listener_continue.stop()
            self.show_settings()
            messagebox.showerror("Lỗi phím tắt", f"Không thể đăng ký phím {hk2}. Hãy chọn phím khác.")
            return

        self.is_listening = True
        self.btn_toggle.configure(
            text="Tắt lắng nghe", bg=DANGER, activebackground=DANGER_HOVER, highlightbackground=DANGER
        )
        self.btn_toggle._base_bg = DANGER
        self.btn_toggle._hover_bg = DANGER_HOVER
        self.lbl_pill.configure(text=f"● Đang chạy ({hk1} | {hk2})", bg=PILL_ON_BG, fg=PILL_ON_FG)
        self._set_status(f"Sẵn sàng — {hk1}: tiếp tục mã cũ | {hk2}: nhập mã mới.", PILL_ON_FG)
        self.tray.update_tooltip(f"Số Hóa v2 - Đang bật ({hk1} / {hk2})")

    def stop_listening(self) -> None:
        self.listener_continue.stop()
        self.listener_new_case.stop()
        self.is_listening = False
        self.btn_toggle.configure(
            text="Bật lắng nghe", bg=ACCENT, activebackground=ACCENT_HOVER, highlightbackground=ACCENT
        )
        self.btn_toggle._base_bg = ACCENT
        self.btn_toggle._hover_bg = ACCENT_HOVER
        self.lbl_pill.configure(text="● Đang tắt", bg=PILL_OFF_BG, fg=PILL_OFF_FG)
        self._set_status("Đã tạm dừng lắng nghe.", TEXT_MUTED)
        self.tray.update_tooltip("Số Hóa v2 - Đang tắt")

    def _on_hotkey_triggered(self, new_case: bool) -> None:
        self.root.after(0, lambda: self._start_auto_workflow(new_case=new_case))

    def _start_auto_workflow(self, new_case: bool) -> None:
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
                if isinstance(save_target, dict) and (
                    save_target.get("abs_x") is not None or save_target.get("template_path")
                ):
                    time.sleep(0.15)
                    wait_and_click_target(save_target, timeout_sec=dialog_wait)
            except Exception:
                pass
            self.root.after(0, lambda: self._open_case_dialog(watch_dir, new_case=new_case))

        threading.Thread(target=_send_keys_then_prompt, daemon=True).start()

    def _open_case_dialog(self, watch_dir: Path, new_case: bool) -> None:
        if self.active_dialog is not None:
            try:
                self.active_dialog.destroy()
            except Exception:
                pass

        cur_code = self.config.get("current_case_code", "")

        def _on_submit(case_code: str, subfolder: str):
            self.active_dialog = None
            self.workflow_busy = False
            self.config["current_case_code"] = case_code
            self.var_current_case.set(case_code)
            self._save_config()
            threading.Thread(
                target=self._gather_all_loose_files,
                args=(watch_dir, case_code, subfolder),
                daemon=True,
            ).start()

        def _on_cancel():
            self.active_dialog = None
            self.workflow_busy = False

        self.active_dialog = CaseCodeDialog(self.root, cur_code, new_case, _on_submit, _on_cancel)

    def _gather_all_loose_files(self, watch_dir: Path, case_code: str, subfolder: str) -> None:
        dest_dir = watch_dir / case_code / subfolder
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

        rel_label = f"{case_code}/{subfolder}"
        if moved_count > 0:
            self.stats.record_batch(str(watch_dir), case_code, subfolder, moved_count)
            self._refresh_quick_stats()
            self._set_status(f"✓ Đã gom {moved_count} file vào '{rel_label}'", PILL_ON_FG)
            try:
                winsound.MessageBeep(winsound.MB_OK)
            except Exception:
                pass
        else:
            self._set_status(f"Đã tạo '{rel_label}' (chưa thấy file ảnh/PDF)", TEXT_MUTED)

    def quit_app(self) -> None:
        self._save_config()
        self.listener_continue.stop()
        self.listener_new_case.stop()
        self.tray.stop()
        self.root.destroy()


def main() -> None:
    enable_dpi_awareness()
    root = tk.Tk()
    SoHoaApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
