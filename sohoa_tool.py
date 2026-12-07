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

from win32_helper import (
    HOTKEY_MAP,
    VK_RETURN,
    VK_RIGHT,
    GlobalHotkeyListener,
    SystemTrayIcon,
    force_foreground,
    inspect_element_at_cursor,
    send_key,
    wait_and_click_target,
)

APP_TITLE = "Cài đặt - Tool Số Hóa Hồ Sơ"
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
    "hotkey": "Ctrl+Space",
    "save_target": None,
    "delay_after_right_ms": 150,
    "dialog_wait_seconds": 5.0,
    "quiet_seconds": 1.2,
    "timeout_seconds": 20.0,
}

INVALID_FOLDER_CHARS = re.compile(r'[\\/:*?"<>|]+')


def sanitize_folder_name(name: str) -> str:
    cleaned = INVALID_FOLDER_CHARS.sub("_", name.strip())
    return cleaned.rstrip(". ")


def list_loose_scan_files(directory: Path) -> list[Path]:
    """Return all loose image/PDF files directly inside directory (non-recursive)."""
    files: list[Path] = []
    if not directory.is_dir():
        return files
    try:
        for entry in directory.iterdir():
            if entry.is_file() and entry.suffix.lower() in ALLOWED_EXTENSIONS:
                files.append(entry)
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


class CaseCodeDialog(tk.Toplevel):
    """Always-on-top, immediately focused dialog to enter mã hồ sơ."""

    def __init__(self, parent: tk.Tk, on_submit, on_cancel):
        super().__init__(parent)
        self.on_submit = on_submit
        self.on_cancel = on_cancel
        self._closed = False

        self.title("Nhập mã hồ sơ")
        self.resizable(False, False)
        self.attributes("-topmost", True)

        frame = ttk.Frame(self, padding=16)
        frame.pack(fill="both", expand=True)

        ttk.Label(
            frame,
            text="Nhập mã hồ sơ rồi bấm Enter:",
            font=("Segoe UI", 11, "bold"),
        ).pack(anchor="w", pady=(0, 8))

        self.var_code = tk.StringVar()
        self.entry = ttk.Entry(frame, textvariable=self.var_code, width=34, font=("Segoe UI", 12))
        self.entry.pack(fill="x", pady=(0, 10))

        btn_row = ttk.Frame(frame)
        btn_row.pack(fill="x")
        ttk.Button(btn_row, text="Xác nhận (Enter)", command=self._submit).pack(
            side="right", padx=(6, 0)
        )
        ttk.Button(btn_row, text="Hủy (Esc)", command=self._cancel).pack(side="right")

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
        self.root.resizable(False, False)

        self.config = self._load_config()
        self.listener = GlobalHotkeyListener(self._on_hotkey_triggered)
        self.is_listening = False
        self.workflow_busy = False
        self.active_dialog: CaseCodeDialog | None = None

        self._build_ui()
        self._apply_config_to_ui()

        # Closing settings window hides to tray instead of exiting
        self.root.protocol("WM_DELETE_WINDOW", self.hide_settings)

        # Start native System Tray icon
        self.tray = SystemTrayIcon(
            get_status_text=self._tray_toggle_label,
            on_toggle=lambda: self.root.after(0, self.toggle_listening),
            on_settings=lambda: self.root.after(0, self.show_settings),
            on_open_dir=lambda: self.root.after(0, self._open_dir),
            on_exit=lambda: self.root.after(0, self.quit_app),
        )
        self.tray.start()

        # If watch_dir is already valid, start listening and stay hidden in tray
        if self.config.get("watch_dir") and Path(self.config["watch_dir"]).is_dir():
            self.start_listening()
            self.root.withdraw()
        else:
            self._set_status("Chọn hoặc dán thư mục làm việc rồi bấm Bật lắng nghe.", "gray")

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
        self.config["hotkey"] = self.var_hotkey.get()
        try:
            with open(CONFIG_PATH, "w", encoding="utf-8") as f:
                json.dump(self.config, f, ensure_ascii=False, indent=2)
        except Exception:
            pass

    def _build_ui(self) -> None:
        main = ttk.Frame(self.root, padding=16)
        main.pack(fill="both", expand=True)

        # 1. Watch directory
        ttk.Label(main, text="Thư mục làm việc (dán đường dẫn hoặc chọn):", font=("Segoe UI", 9, "bold")).pack(
            anchor="w", pady=(0, 4)
        )
        row_dir = ttk.Frame(main)
        row_dir.pack(fill="x", pady=(0, 12))

        self.var_watch_dir = tk.StringVar()
        entry_dir = ttk.Entry(row_dir, textvariable=self.var_watch_dir, width=46)
        entry_dir.pack(side="left", fill="x", expand=True, padx=(0, 6))
        entry_dir.bind("<FocusOut>", lambda _e: self._normalize_and_save_dir())
        entry_dir.bind("<Return>", lambda _e: self._normalize_and_save_dir())
        ttk.Button(row_dir, text="Chọn...", width=8, command=self._choose_dir).pack(side="left", padx=(0, 4))
        ttk.Button(row_dir, text="Mở", width=5, command=self._open_dir).pack(side="left")

        # 2. Hotkey & Learn Save button
        row_opts = ttk.Frame(main)
        row_opts.pack(fill="x", pady=(0, 12))

        ttk.Label(row_opts, text="Phím tắt:").pack(side="left")
        self.var_hotkey = tk.StringVar(value="Ctrl+Space")
        cb_hotkey = ttk.Combobox(
            row_opts,
            textvariable=self.var_hotkey,
            values=list(HOTKEY_MAP.keys()),
            state="readonly",
            width=12,
        )
        cb_hotkey.pack(side="left", padx=(6, 16))
        cb_hotkey.bind("<<ComboboxSelected>>", lambda _e: self._on_hotkey_changed())

        self.btn_pick = ttk.Button(
            row_opts, text="Học nút Lưu (3 giây)", command=self._start_pick_save_coord
        )
        self.btn_pick.pack(side="left")

        self.lbl_coord = ttk.Label(main, text="Chưa học nút Lưu", foreground="gray")
        self.lbl_coord.pack(anchor="w", pady=(0, 12))

        # 3. Action buttons
        btn_row = ttk.Frame(main)
        btn_row.pack(fill="x", pady=(0, 8))

        self.btn_toggle = ttk.Button(btn_row, text="Bật lắng nghe", command=self.toggle_listening)
        self.btn_toggle.pack(side="left", ipadx=10, ipady=3)

        ttk.Button(btn_row, text="Ẩn xuống khay", command=self.hide_settings).pack(
            side="right", ipadx=8, ipady=3
        )

        # 4. Compact 1-line status
        self.lbl_status = ttk.Label(main, text="", foreground="gray")
        self.lbl_status.pack(anchor="w")

    def _apply_config_to_ui(self) -> None:
        self.var_watch_dir.set(self.config.get("watch_dir", ""))
        self.var_hotkey.set(self.config.get("hotkey", "F2"))
        self._update_coord_label()

    def _set_status(self, text: str, color: str = "gray") -> None:
        self.root.after(0, lambda: self.lbl_status.configure(text=text, foreground=color))

    def _update_coord_label(self) -> None:
        target = self.config.get("save_target")
        if isinstance(target, dict) and target.get("abs_x") is not None:
            if target.get("is_child_control"):
                btn = target.get("ctrl_text") or target.get("ctrl_class") or f"ID={target.get('ctrl_id')}"
                self.lbl_coord.configure(text=f"✓ Nút Lưu: [{btn}]", foreground="green")
            else:
                win = target.get("root_title") or "cửa sổ Lưu"
                self.lbl_coord.configure(text=f"✓ Đã học vị trí nút Lưu trong '{win}'", foreground="green")
        else:
            self.lbl_coord.configure(text="⚠ Chưa học nút Lưu (tùy chọn)", foreground="orange")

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

    def _on_hotkey_changed(self) -> None:
        self._save_config()
        if self.is_listening:
            self.start_listening()

    def _start_pick_save_coord(self) -> None:
        self.btn_pick.configure(state="disabled")
        self._countdown_pick(3)

    def _countdown_pick(self, sec_left: int) -> None:
        if sec_left > 0:
            self.lbl_coord.configure(text=f"Di chuột lên nút Lưu... còn {sec_left}s", foreground="blue")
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
        hk = self.var_hotkey.get()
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
        hotkey = self.var_hotkey.get()
        if not self.listener.start(hotkey):
            self.show_settings()
            messagebox.showerror(
                "Lỗi phím tắt",
                f"Không thể đăng ký phím {hotkey}. Hãy chọn phím khác.",
            )
            return

        self.is_listening = True
        self.btn_toggle.configure(text="Tắt lắng nghe")
        self._set_status(f"Đang lắng nghe phím {hotkey}", "green")
        self.tray.update_tooltip(f"Tool Số Hóa - Đang bật ({hotkey})")

    def stop_listening(self) -> None:
        self.listener.stop()
        self.is_listening = False
        self.btn_toggle.configure(text="Bật lắng nghe")
        self._set_status("Đang tắt", "gray")
        self.tray.update_tooltip("Tool Số Hóa - Đang tắt")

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
        """Move ALL loose image/PDF files in watch_dir (existing + newly arriving) into folder_name."""
        dest_dir = watch_dir / folder_name
        try:
            dest_dir.mkdir(parents=True, exist_ok=True)
        except OSError as e:
            self._set_status(f"Lỗi tạo thư mục: {e}", "red")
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
            self._set_status(f"✓ Đã gom {moved_count} file vào '{folder_name}'", "green")
            try:
                winsound.MessageBeep(winsound.MB_OK)
            except Exception:
                pass
        else:
            self._set_status(f"Đã tạo '{folder_name}' (chưa thấy file ảnh/PDF)", "orange")

    def quit_app(self) -> None:
        self._save_config()
        self.listener.stop()
        self.tray.stop()
        self.root.destroy()


def main() -> None:
    root = tk.Tk()
    try:
        style = ttk.Style()
        if "vista" in style.theme_names():
            style.theme_use("vista")
    except Exception:
        pass
    SoHoaApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
