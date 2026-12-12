#![windows_subsystem = "windows"]

mod config;
mod stats;
mod win32_helper;
mod workflow;

use crate::config::{
    is_valid_dir, load_config, lookup_hotkey, sanitize_folder_name, save_config, AppConfig,
    FlowStep, HOTKEY_OPTIONS,
};
use crate::stats::{
    add_checkpoint, count_folders_in_watch_dir, export_csv, format_duration, format_vnd,
    get_daily_history, get_today_summary, load_checkpoints, local_date_string, reset_today,
};
use crate::win32_helper::{
    cleanup_step_templates, enable_dpi_awareness, force_foreground, get_window_text,
    record_flow_until_esc, replay_flow, self_destruct_tool, to_wide, GlobalHotkeyListener,
    VK_RETURN,
};
use crate::workflow::gather_all_loose_files;

use std::cell::RefCell;
use std::mem::{size_of, zeroed};
use std::path::{Path, PathBuf};
use std::ptr::{null, null_mut};
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::Arc;
use std::thread;

use windows_sys::Win32::Foundation::{COLORREF, HWND, LPARAM, LRESULT, POINT, WPARAM};
use windows_sys::Win32::Graphics::Gdi::{
    CreateFontW, CreateSolidBrush, GetStockObject, CLEARTYPE_QUALITY, CLIP_DEFAULT_PRECIS,
    COLOR_BTNFACE, DEFAULT_CHARSET, DEFAULT_GUI_FONT, DEFAULT_PITCH, FW_NORMAL, FW_SEMIBOLD,
    HFONT, OUT_DEFAULT_PRECIS,
};
use windows_sys::Win32::System::Com::{CoInitializeEx, CoTaskMemFree, COINIT_APARTMENTTHREADED};
use windows_sys::Win32::System::Diagnostics::Debug::MessageBeep;
use windows_sys::Win32::System::LibraryLoader::GetModuleHandleW;
use windows_sys::Win32::UI::Controls::Dialogs::{
    GetOpenFileNameW, GetSaveFileNameW, OFN_FILEMUSTEXIST, OFN_OVERWRITEPROMPT, OFN_PATHMUSTEXIST,
    OPENFILENAMEW,
};
use windows_sys::Win32::UI::Controls::{
    InitCommonControlsEx, ICC_LISTVIEW_CLASSES, INITCOMMONCONTROLSEX, LVCFMT_CENTER, LVCF_FMT,
    LVCF_TEXT, LVCF_WIDTH, LVCOLUMNW, LVIF_TEXT, LVITEMW, LVM_DELETEALLITEMS, LVM_INSERTCOLUMNW,
    LVM_INSERTITEMW, LVM_SETEXTENDEDLISTVIEWSTYLE, LVM_SETITEMTEXTW, LVS_EX_FULLROWSELECT,
    LVS_EX_GRIDLINES, LVS_REPORT, LVS_SINGLESEL, WC_LISTVIEWW,
};
use windows_sys::Win32::UI::Input::KeyboardAndMouse::{EnableWindow, SetFocus, VK_ESCAPE};
use windows_sys::Win32::UI::Shell::{
    SHBrowseForFolderW, SHGetPathFromIDListW, ShellExecuteW, Shell_NotifyIconW, BIF_NEWDIALOGSTYLE,
    BIF_RETURNONLYFSDIRS, BROWSEINFOW, NIF_ICON, NIF_MESSAGE, NIF_TIP, NIM_ADD, NIM_DELETE,
    NIM_MODIFY, NOTIFYICONDATAW,
};
use windows_sys::Win32::UI::WindowsAndMessaging::{
    AppendMenuW, CallWindowProcW, CreatePopupMenu, CreateWindowExW, DefWindowProcW, DestroyMenu,
    DestroyWindow, DispatchMessageW, GetCursorPos, GetMessageW, GetSystemMetrics, KillTimer,
    LoadCursorW, LoadIconW, MessageBoxW, PostMessageW, PostQuitMessage, RegisterClassW,
    SendMessageW, SetForegroundWindow, SetTimer, SetWindowLongPtrW, SetWindowPos, SetWindowTextW,
    ShowWindow, TrackPopupMenu, TranslateMessage, BS_DEFPUSHBUTTON as RAW_BS_DEFPUSH,
    BS_PUSHBUTTON as RAW_BS_PUSH, CBN_SELCHANGE, CB_ADDSTRING, CB_GETCURSEL, CB_SETCURSEL,
    CBS_DROPDOWNLIST as RAW_CBS_DDLIST, CS_HREDRAW, CS_VREDRAW, EN_CHANGE,
    ES_AUTOHSCROLL as RAW_ES_AUTO, GWLP_WNDPROC, HWND_TOPMOST, IDC_ARROW, IDI_APPLICATION, IDYES,
    MB_ICONERROR, MB_ICONEXCLAMATION, MB_ICONINFORMATION, MB_ICONQUESTION, MB_ICONWARNING, MB_OK,
    MB_YESNO, MF_SEPARATOR, MF_STRING, MSG, SM_CXSCREEN, SM_CYSCREEN, SWP_NOSIZE, SW_HIDE,
    SW_RESTORE, SW_SHOW, TPM_RETURNCMD, TPM_RIGHTBUTTON, WM_CLOSE, WM_COMMAND, WM_DESTROY,
    WM_KEYDOWN, WM_LBUTTONUP, WM_RBUTTONUP, WM_SETFONT, WM_TIMER, WM_USER, WNDCLASSW, WS_BORDER,
    WS_CAPTION, WS_CHILD, WS_EX_TOPMOST, WS_MINIMIZEBOX, WS_OVERLAPPED, WS_SYSMENU, WS_TABSTOP,
    WS_VISIBLE, WS_VSCROLL,
};

const SS_LEFT: u32 = 0;
const ES_AUTOHSCROLL: u32 = RAW_ES_AUTO as u32;
const BS_PUSHBUTTON: u32 = RAW_BS_PUSH as u32;
const BS_DEFPUSHBUTTON: u32 = RAW_BS_DEFPUSH as u32;
const CBS_DROPDOWNLIST: u32 = RAW_CBS_DDLIST as u32;

// Custom messages
const WM_TRAYICON: u32 = WM_USER + 20;
const WM_HOTKEY_TRIGGER: u32 = WM_USER + 21;
const WM_OPEN_CASE_DLG: u32 = WM_USER + 22;
const WM_GATHER_DONE: u32 = WM_USER + 23;
const WM_RECORD_DONE: u32 = WM_USER + 24;

// ListBox messages
const LB_ADDSTRING: u32 = 0x0180;
const LB_RESETCONTENT: u32 = 0x0184;
const LB_GETCURSEL: u32 = 0x0188;
const LBS_NOTIFY: u32 = 0x0001;

// Control IDs - Main Window
const ID_EDIT_DIR: usize = 101;
const ID_BTN_CHOOSE_DIR: usize = 102;
const ID_BTN_OPEN_DIR: usize = 103;
const ID_CMB_HK1: usize = 105;
const ID_CMB_HK2: usize = 106;
const ID_BTN_RECORD_FLOW: usize = 107;
const ID_BTN_VIEW_STEPS: usize = 108;
const ID_BTN_STATS: usize = 109;
const ID_BTN_TOGGLE: usize = 110;
const ID_BTN_HIDE: usize = 111;
const ID_BTN_SELF_DESTRUCT: usize = 112;

// Tray Menu IDs
const ID_TRAY_TOGGLE: usize = 201;
const ID_TRAY_SETTINGS: usize = 202;
const ID_TRAY_OPEN_DIR: usize = 203;
const ID_TRAY_SELF_DESTRUCT: usize = 204;
const ID_TRAY_EXIT: usize = 205;

// Steps Dialog IDs
const ID_STEPS_LIST: usize = 501;
const ID_STEPS_BTN_DEL: usize = 502;
const ID_STEPS_BTN_TEST: usize = 503;
const ID_STEPS_BTN_CLEAR: usize = 504;
const ID_STEPS_BTN_CLOSE: usize = 505;

// Case Dialog IDs
const ID_CASE_EDIT_CODE: usize = 301;
const ID_CASE_EDIT_SUB: usize = 302;
const ID_CASE_BTN_OK: usize = 303;
const ID_CASE_BTN_CANCEL: usize = 304;

// Stats Dialog IDs
const ID_STATS_EDIT_PRICE: usize = 401;
const ID_STATS_BTN_SAVE_PRICE: usize = 402;
const ID_STATS_BTN_START_SESSION: usize = 403;
const ID_STATS_BTN_CHECKPOINT: usize = 404;
const ID_STATS_BTN_RESET: usize = 405;
const ID_STATS_BTN_EXPORT: usize = 406;
const ID_STATS_BTN_REFRESH: usize = 407;

const TIMER_PICK_SAVE: usize = 1;

struct AppState {
    hwnd_main: HWND,
    hwnd_dir: HWND,
    hwnd_cmb_hk1: HWND,
    hwnd_cmb_hk2: HWND,
    hwnd_lbl_coord: HWND,
    hwnd_btn_pick: HWND,
    hwnd_lbl_quick_stats: HWND,
    hwnd_btn_toggle: HWND,
    hwnd_lbl_status: HWND,
    hwnd_case_dlg: HWND,
    hwnd_case_edit_code: HWND,
    hwnd_case_edit_sub: HWND,
    hwnd_stats_dlg: HWND,
    hwnd_stats_price: HWND,
    hwnd_stats_line1: HWND,
    hwnd_stats_line2: HWND,
    hwnd_stats_line3: HWND,
    hwnd_stats_line4: HWND,
    hwnd_stats_line5: HWND,
    hwnd_stats_list: HWND,
    hwnd_stats_cp_list: HWND,
    hwnd_steps_dlg: HWND,
    hwnd_steps_list: HWND,
    font_normal: HFONT,
    font_bold: HFONT,
    font_title: HFONT,
    config: AppConfig,
    listener_continue: GlobalHotkeyListener,
    listener_new_case: GlobalHotkeyListener,
    is_listening: bool,
    is_recording: bool,
    record_stop_flag: Arc<AtomicBool>,
    workflow_busy: bool,
    case_dlg_new: bool,
    old_edit_code_proc: isize,
    old_edit_sub_proc: isize,
}

thread_local! {
    static APP: RefCell<Option<AppState>> = const { RefCell::new(None) };
}

fn with_app<F, R>(f: F) -> Option<R>
where
    F: FnOnce(&mut AppState) -> R,
{
    APP.with(|cell| {
        let mut borrow = cell.borrow_mut();
        borrow.as_mut().map(f)
    })
}

fn set_text(hwnd: HWND, text: &str) {
    if hwnd.is_null() {
        return;
    }
    let w = to_wide(text);
    unsafe {
        SetWindowTextW(hwnd, w.as_ptr());
    }
}

fn set_font(hwnd: HWND, font: HFONT) {
    unsafe {
        SendMessageW(hwnd, WM_SETFONT, font as WPARAM, 1);
    }
}

fn create_font(height: i32, bold: bool) -> HFONT {
    let face = to_wide("Segoe UI");
    unsafe {
        let f = CreateFontW(
            height,
            0,
            0,
            0,
            if bold { FW_SEMIBOLD as i32 } else { FW_NORMAL as i32 },
            0,
            0,
            0,
            DEFAULT_CHARSET as u32,
            OUT_DEFAULT_PRECIS as u32,
            CLIP_DEFAULT_PRECIS as u32,
            CLEARTYPE_QUALITY as u32,
            DEFAULT_PITCH as u32,
            face.as_ptr(),
        );
        if f.is_null() {
            GetStockObject(DEFAULT_GUI_FONT) as HFONT
        } else {
            f
        }
    }
}

fn make_ctrl(
    parent: HWND,
    class: &str,
    text: &str,
    style: u32,
    x: i32,
    y: i32,
    w: i32,
    h: i32,
    id: usize,
    font: HFONT,
) -> HWND {
    let cls_w = to_wide(class);
    let txt_w = to_wide(text);
    unsafe {
        let hinst = GetModuleHandleW(null());
        let hwnd = CreateWindowExW(
            0,
            cls_w.as_ptr(),
            txt_w.as_ptr(),
            WS_CHILD | WS_VISIBLE | style,
            x,
            y,
            w,
            h,
            parent,
            id as _,
            hinst,
            null(),
        );
        set_font(hwnd, font);
        hwnd
    }
}

fn msg_box(hwnd: HWND, title: &str, text: &str, flags: u32) -> i32 {
    let t = to_wide(title);
    let m = to_wide(text);
    unsafe { MessageBoxW(hwnd, m.as_ptr(), t.as_ptr(), flags) }
}

fn add_tray_icon(hwnd: HWND, tip: &str) {
    unsafe {
        let mut nid: NOTIFYICONDATAW = zeroed();
        nid.cbSize = size_of::<NOTIFYICONDATAW>() as u32;
        nid.hWnd = hwnd;
        nid.uID = 1;
        nid.uFlags = NIF_MESSAGE | NIF_ICON | NIF_TIP;
        nid.uCallbackMessage = WM_TRAYICON;
        nid.hIcon = LoadIconW(null_mut(), IDI_APPLICATION);
        let tip_w = to_wide(tip);
        let copy_len = tip_w.len().min(nid.szTip.len() - 1);
        nid.szTip[..copy_len].copy_from_slice(&tip_w[..copy_len]);
        Shell_NotifyIconW(NIM_ADD, &nid);
    }
}

fn update_tray_tooltip(hwnd: HWND, tip: &str) {
    unsafe {
        let mut nid: NOTIFYICONDATAW = zeroed();
        nid.cbSize = size_of::<NOTIFYICONDATAW>() as u32;
        nid.hWnd = hwnd;
        nid.uID = 1;
        nid.uFlags = NIF_TIP;
        let tip_w = to_wide(tip);
        let copy_len = tip_w.len().min(nid.szTip.len() - 1);
        nid.szTip[..copy_len].copy_from_slice(&tip_w[..copy_len]);
        Shell_NotifyIconW(NIM_MODIFY, &nid);
    }
}

fn remove_tray_icon(hwnd: HWND) {
    unsafe {
        let mut nid: NOTIFYICONDATAW = zeroed();
        nid.cbSize = size_of::<NOTIFYICONDATAW>() as u32;
        nid.hWnd = hwnd;
        nid.uID = 1;
        Shell_NotifyIconW(NIM_DELETE, &nid);
    }
}

fn browse_for_folder(hwnd: HWND, title: &str) -> Option<String> {
    let title_w = to_wide(title);
    unsafe {
        let mut bi: BROWSEINFOW = zeroed();
        bi.hwndOwner = hwnd;
        bi.lpszTitle = title_w.as_ptr();
        bi.ulFlags = BIF_RETURNONLYFSDIRS | BIF_NEWDIALOGSTYLE;
        let pidl = SHBrowseForFolderW(&mut bi);
        if pidl.is_null() {
            return None;
        }
        let mut buf = [0u16; 260];
        let ok = SHGetPathFromIDListW(pidl, buf.as_mut_ptr());
        CoTaskMemFree(pidl as *const _);
        if ok != 0 {
            let len = buf.iter().position(|&c| c == 0).unwrap_or(buf.len());
            Some(String::from_utf16_lossy(&buf[..len]))
        } else {
            None
        }
    }
}

fn open_image_dialog(hwnd: HWND) -> Option<String> {
    let mut file_buf = [0u16; 260];
    let filter: Vec<u16> =
        "Image files (*.png;*.jpg;*.bmp)\0*.png;*.jpg;*.jpeg;*.bmp\0All files\0*.*\0\0"
            .encode_utf16()
            .collect();
    let title = to_wide("Chọn ảnh nút Lưu");
    unsafe {
        let mut ofn: OPENFILENAMEW = zeroed();
        ofn.lStructSize = size_of::<OPENFILENAMEW>() as u32;
        ofn.hwndOwner = hwnd;
        ofn.lpstrFilter = filter.as_ptr();
        ofn.lpstrFile = file_buf.as_mut_ptr();
        ofn.nMaxFile = file_buf.len() as u32;
        ofn.lpstrTitle = title.as_ptr();
        ofn.Flags = OFN_FILEMUSTEXIST | OFN_PATHMUSTEXIST;
        if GetOpenFileNameW(&mut ofn) != 0 {
            let len = file_buf.iter().position(|&c| c == 0).unwrap_or(file_buf.len());
            Some(String::from_utf16_lossy(&file_buf[..len]))
        } else {
            None
        }
    }
}

fn save_csv_dialog(hwnd: HWND) -> Option<String> {
    let mut file_buf = [0u16; 260];
    let default_name = to_wide("bao_cao_so_hoa.csv");
    file_buf[..default_name.len()].copy_from_slice(&default_name);
    let filter: Vec<u16> = "CSV files (*.csv)\0*.csv\0\0".encode_utf16().collect();
    let def_ext = to_wide("csv");
    let title = to_wide("Xuất báo cáo CSV");
    unsafe {
        let mut ofn: OPENFILENAMEW = zeroed();
        ofn.lStructSize = size_of::<OPENFILENAMEW>() as u32;
        ofn.hwndOwner = hwnd;
        ofn.lpstrFilter = filter.as_ptr();
        ofn.lpstrFile = file_buf.as_mut_ptr();
        ofn.nMaxFile = file_buf.len() as u32;
        ofn.lpstrDefExt = def_ext.as_ptr();
        ofn.lpstrTitle = title.as_ptr();
        ofn.Flags = OFN_OVERWRITEPROMPT;
        if GetSaveFileNameW(&mut ofn) != 0 {
            let len = file_buf.iter().position(|&c| c == 0).unwrap_or(file_buf.len());
            Some(String::from_utf16_lossy(&file_buf[..len]))
        } else {
            None
        }
    }
}

fn sync_config_from_ui(st: &mut AppState) {
    let dir = get_window_text(st.hwnd_dir)
        .trim()
        .trim_matches('"')
        .trim_matches('\'')
        .to_string();
    st.config.watch_dir = dir;
    save_config(&st.config);
}

fn update_coord_label(st: &AppState) {
    let n = st.config.learned_steps.len();
    let txt = if n > 0 {
        format!("✓ Đã học {} bước", n)
    } else {
        "Chưa học (chỉ gom file)".to_string()
    };
    set_text(st.hwnd_lbl_coord, &txt);
}

fn refresh_quick_stats(st: &AppState) {
    let today = get_today_summary(st.config.price_per_case);
    let txt = format!(
        "{} bộ | {} | {} ({}/h)",
        today.cases,
        format_duration(today.active_minutes),
        format_vnd(today.earnings as f64),
        format_vnd(today.vnd_per_hour)
    );
    set_text(st.hwnd_lbl_quick_stats, &txt);
}

fn start_listening(st: &mut AppState) {
    sync_config_from_ui(st);
    if !is_valid_dir(&st.config.watch_dir) {
        unsafe {
            ShowWindow(st.hwnd_main, SW_RESTORE);
        }
        msg_box(
            st.hwnd_main,
            "Chưa chọn thư mục",
            "Vui lòng chọn thư mục làm việc trước khi bật.",
            MB_OK | MB_ICONWARNING,
        );
        return;
    }

    let (m1, v1) = lookup_hotkey(&st.config.hotkey).unwrap_or((0, 0x11));
    let (m2, v2) = lookup_hotkey(&st.config.hotkey_new_case).unwrap_or((0, 0x72));
    let hwnd_val = st.hwnd_main as usize;

    let ok1 = st.listener_continue.start(m1, v1, move || unsafe {
        PostMessageW(hwnd_val as HWND, WM_HOTKEY_TRIGGER, 0, 0);
    });
    if !ok1 {
        msg_box(
            st.hwnd_main,
            "Lỗi phím tắt",
            &format!("Không đăng ký được phím {}.", st.config.hotkey),
            MB_OK | MB_ICONERROR,
        );
        return;
    }

    let ok2 = st.listener_new_case.start(m2, v2, move || unsafe {
        PostMessageW(hwnd_val as HWND, WM_HOTKEY_TRIGGER, 1, 0);
    });
    if !ok2 {
        st.listener_continue.stop();
        msg_box(
            st.hwnd_main,
            "Lỗi phím tắt",
            &format!("Không đăng ký được phím {}.", st.config.hotkey_new_case),
            MB_OK | MB_ICONERROR,
        );
        return;
    }

    st.is_listening = true;
    set_text(st.hwnd_btn_toggle, "■ Tắt");
    set_text(
        st.hwnd_lbl_status,
        &format!("● Đang chạy ({} / {})", st.config.hotkey, st.config.hotkey_new_case),
    );
    update_tray_tooltip(
        st.hwnd_main,
        &format!("Số Hóa v4 - Bật ({} / {})", st.config.hotkey, st.config.hotkey_new_case),
    );
}

fn stop_listening(st: &mut AppState) {
    st.listener_continue.stop();
    st.listener_new_case.stop();
    st.is_listening = false;
    set_text(st.hwnd_btn_toggle, "▶ Bật");
    set_text(st.hwnd_lbl_status, "Đã tắt.");
    update_tray_tooltip(st.hwnd_main, "Số Hóa v4 - Tắt");
}

fn open_watch_dir(st: &mut AppState) {
    sync_config_from_ui(st);
    if is_valid_dir(&st.config.watch_dir) {
        let op = to_wide("open");
        let path = to_wide(&st.config.watch_dir);
        unsafe {
            ShellExecuteW(null_mut(), op.as_ptr(), path.as_ptr(), null(), null(), SW_SHOW);
        }
    } else {
        unsafe {
            ShowWindow(st.hwnd_main, SW_RESTORE);
        }
        msg_box(st.hwnd_main, "Chưa có thư mục", "Chọn thư mục trước.", MB_OK | MB_ICONINFORMATION);
    }
}

fn trigger_auto_workflow(st: &mut AppState, new_case: bool) {
    if st.workflow_busy || st.is_recording {
        return;
    }
    sync_config_from_ui(st);
    if !is_valid_dir(&st.config.watch_dir) {
        return;
    }
    st.workflow_busy = true;
    let steps = st.config.learned_steps.clone();
    let dialog_wait = st.config.dialog_wait_seconds;
    let hwnd_val = st.hwnd_main as usize;
    let flag: WPARAM = if new_case { 1 } else { 0 };

    thread::spawn(move || {
        if !steps.is_empty() {
            replay_flow(&steps, dialog_wait);
        }
        unsafe {
            PostMessageW(hwnd_val as HWND, WM_OPEN_CASE_DLG, flag, 0);
        }
    });
}

fn start_recording_flow(st: &mut AppState) {
    if st.is_recording {
        st.record_stop_flag.store(true, Ordering::SeqCst);
        return;
    }
    if st.is_listening {
        stop_listening(st);
    }
    st.is_recording = true;
    st.record_stop_flag.store(false, Ordering::SeqCst);
    set_text(st.hwnd_btn_pick, "Dừng (Esc)");
    set_text(st.hwnd_lbl_coord, "● Đang học... Bấm ESC để dừng");
    set_text(
        st.hwnd_lbl_status,
        "Hãy thao tác 1 lần trên phần mềm scan, xong nhấn ESC.",
    );

    let main_hwnd_val = st.hwnd_main as usize;
    let stop_flag = st.record_stop_flag.clone();
    thread::spawn(move || {
        let recorded = record_flow_until_esc(main_hwnd_val as HWND, stop_flag);
        let boxed = Box::into_raw(Box::new(recorded)) as LPARAM;
        unsafe {
            PostMessageW(main_hwnd_val as HWND, WM_RECORD_DONE, 0, boxed);
        }
    });
}

fn confirm_and_self_destruct(st: &mut AppState) {
    let ans = msg_box(
        st.hwnd_main,
        "Xác nhận Tự hủy",
        "Bạn có chắc muốn XÓA HOÀN TOÀN tool này không?\n\nSẽ xóa: file .exe, config.json, ảnh mẫu và file thống kê của tool.\n(KHÔNG xóa thư mục hồ sơ đã số hóa của bạn).",
        MB_YESNO | MB_ICONWARNING,
    );
    if ans != IDYES {
        return;
    }
    st.record_stop_flag.store(true, Ordering::SeqCst);
    st.listener_continue.stop();
    st.listener_new_case.stop();
    remove_tray_icon(st.hwnd_main);
    self_destruct_tool();
    unsafe {
        DestroyWindow(st.hwnd_main);
    }
}

fn refresh_steps_dialog(st: &AppState) {
    if st.hwnd_steps_dlg.is_null() || st.hwnd_steps_list.is_null() {
        return;
    }
    unsafe {
        SendMessageW(st.hwnd_steps_list, LB_RESETCONTENT, 0, 0);
        for (i, step) in st.config.learned_steps.iter().enumerate() {
            let line = format!("{}. {}", i + 1, step.display_text());
            let w = to_wide(&line);
            SendMessageW(st.hwnd_steps_list, LB_ADDSTRING, 0, w.as_ptr() as LPARAM);
        }
    }
}

fn open_steps_dialog(st: &mut AppState) {
    if !st.hwnd_steps_dlg.is_null() {
        refresh_steps_dialog(st);
        unsafe {
            ShowWindow(st.hwnd_steps_dlg, SW_RESTORE);
            force_foreground(st.hwnd_steps_dlg);
        }
        return;
    }
    let cls = to_wide("SoHoaStepsDlgClass");
    let title = to_wide("Các bước đã học");
    let w = 460;
    let h = 320;
    unsafe {
        let sw = GetSystemMetrics(SM_CXSCREEN);
        let sh = GetSystemMetrics(SM_CYSCREEN);
        let hinst = GetModuleHandleW(null());
        let dlg = CreateWindowExW(
            0,
            cls.as_ptr(),
            title.as_ptr(),
            WS_OVERLAPPED | WS_CAPTION | WS_SYSMENU | WS_VISIBLE,
            (sw - w) / 2,
            (sh - h) / 2,
            w,
            h,
            st.hwnd_main,
            null_mut(),
            hinst,
            null(),
        );
        st.hwnd_steps_dlg = dlg;
        make_ctrl(
            dlg,
            "STATIC",
            "Danh sách thao tác sẽ chạy lại (chọn bước thừa để xóa):",
            SS_LEFT,
            12,
            10,
            420,
            18,
            0,
            st.font_bold,
        );
        st.hwnd_steps_list = make_ctrl(
            dlg,
            "LISTBOX",
            "",
            WS_BORDER | WS_VSCROLL | WS_TABSTOP | LBS_NOTIFY,
            12,
            34,
            420,
            200,
            ID_STEPS_LIST,
            st.font_normal,
        );
        make_ctrl(
            dlg,
            "BUTTON",
            "Xóa bước",
            BS_PUSHBUTTON | WS_TABSTOP,
            12,
            242,
            96,
            28,
            ID_STEPS_BTN_DEL,
            st.font_normal,
        );
        make_ctrl(
            dlg,
            "BUTTON",
            "Chạy thử",
            BS_PUSHBUTTON | WS_TABSTOP,
            116,
            242,
            96,
            28,
            ID_STEPS_BTN_TEST,
            st.font_bold,
        );
        make_ctrl(
            dlg,
            "BUTTON",
            "Xóa tất cả",
            BS_PUSHBUTTON | WS_TABSTOP,
            220,
            242,
            100,
            28,
            ID_STEPS_BTN_CLEAR,
            st.font_normal,
        );
        make_ctrl(
            dlg,
            "BUTTON",
            "Đóng",
            BS_DEFPUSHBUTTON | WS_TABSTOP,
            348,
            242,
            84,
            28,
            ID_STEPS_BTN_CLOSE,
            st.font_normal,
        );
    }
    refresh_steps_dialog(st);
}

unsafe extern "system" fn steps_dlg_proc(
    hwnd: HWND,
    msg: u32,
    wparam: WPARAM,
    lparam: LPARAM,
) -> LRESULT {
    match msg {
        WM_COMMAND => {
            let id = wparam & 0xFFFF;
            match id {
                ID_STEPS_BTN_DEL => {
                    with_app(|st| {
                        let sel = SendMessageW(st.hwnd_steps_list, LB_GETCURSEL, 0, 0);
                        if sel >= 0 && (sel as usize) < st.config.learned_steps.len() {
                            st.config.learned_steps.remove(sel as usize);
                            save_config(&st.config);
                            update_coord_label(st);
                            refresh_steps_dialog(st);
                        }
                    });
                    return 0;
                }
                ID_STEPS_BTN_TEST => {
                    with_app(|st| {
                        let steps = st.config.learned_steps.clone();
                        let wait = st.config.dialog_wait_seconds;
                        if steps.is_empty() {
                            msg_box(hwnd, "Chưa có bước", "Chưa có bước nào để chạy thử.", MB_OK | MB_ICONINFORMATION);
                            return;
                        }
                        ShowWindow(hwnd, SW_HIDE);
                        ShowWindow(st.hwnd_main, SW_HIDE);
                        thread::spawn(move || {
                            std::thread::sleep(std::time::Duration::from_millis(300));
                            replay_flow(&steps, wait);
                        });
                    });
                    return 0;
                }
                ID_STEPS_BTN_CLEAR => {
                    with_app(|st| {
                        st.config.learned_steps.clear();
                        cleanup_step_templates();
                        save_config(&st.config);
                        update_coord_label(st);
                        refresh_steps_dialog(st);
                    });
                    return 0;
                }
                ID_STEPS_BTN_CLOSE => {
                    DestroyWindow(hwnd);
                    return 0;
                }
                _ => {}
            }
        }
        WM_CLOSE => {
            DestroyWindow(hwnd);
            return 0;
        }
        WM_DESTROY => {
            with_app(|st| {
                st.hwnd_steps_dlg = null_mut();
                st.hwnd_steps_list = null_mut();
            });
            return 0;
        }
        _ => {}
    }
    DefWindowProcW(hwnd, msg, wparam, lparam)
}

// --- Subclassed Edit for Enter/Esc in CaseCodeDialog ---
unsafe extern "system" fn case_edit_subclass(
    hwnd: HWND,
    msg: u32,
    wparam: WPARAM,
    lparam: LPARAM,
) -> LRESULT {
    if msg == WM_KEYDOWN {
        let vk = wparam as u16;
        if vk == VK_RETURN {
            let is_code_edit = with_app(|st| hwnd == st.hwnd_case_edit_code).unwrap_or(false);
            if is_code_edit {
                with_app(|st| {
                    SetFocus(st.hwnd_case_edit_sub);
                });
            } else {
                with_app(|st| {
                    PostMessageW(st.hwnd_case_dlg, WM_COMMAND, ID_CASE_BTN_OK, 0);
                });
            }
            return 0;
        }
        if vk == VK_ESCAPE {
            with_app(|st| {
                PostMessageW(st.hwnd_case_dlg, WM_COMMAND, ID_CASE_BTN_CANCEL, 0);
            });
            return 0;
        }
    }
    let old_proc = with_app(|st| {
        if hwnd == st.hwnd_case_edit_code {
            st.old_edit_code_proc
        } else {
            st.old_edit_sub_proc
        }
    })
    .unwrap_or(0);
    CallWindowProcW(std::mem::transmute(old_proc), hwnd, msg, wparam, lparam)
}

fn open_case_dialog(st: &mut AppState, new_case: bool) {
    if !st.hwnd_case_dlg.is_null() {
        unsafe {
            DestroyWindow(st.hwnd_case_dlg);
        }
        st.hwnd_case_dlg = null_mut();
    }
    st.case_dlg_new = new_case;

    let cls = to_wide("SoHoaCaseDlgClass");
    let title = to_wide(if new_case { "Mã mới" } else { "Tiếp tục" });
    let w = 340;
    let h = 196;
    unsafe {
        let sw = GetSystemMetrics(SM_CXSCREEN);
        let sh = GetSystemMetrics(SM_CYSCREEN);
        let x = (sw - w) / 2;
        let y = (sh - h) / 3;
        let hinst = GetModuleHandleW(null());
        let dlg = CreateWindowExW(
            WS_EX_TOPMOST,
            cls.as_ptr(),
            title.as_ptr(),
            WS_OVERLAPPED | WS_CAPTION | WS_SYSMENU | WS_VISIBLE,
            x,
            y,
            w,
            h,
            null_mut(),
            null_mut(),
            hinst,
            null(),
        );
        st.hwnd_case_dlg = dlg;

        make_ctrl(dlg, "STATIC", "Mã hồ sơ (5 số):", SS_LEFT, 14, 12, 160, 18, 0, st.font_bold);
        let initial_code = if new_case { "" } else { &st.config.current_case_code };
        st.hwnd_case_edit_code = make_ctrl(
            dlg,
            "EDIT",
            initial_code,
            WS_BORDER | WS_TABSTOP | ES_AUTOHSCROLL,
            14,
            32,
            296,
            26,
            ID_CASE_EDIT_CODE,
            st.font_normal,
        );

        make_ctrl(dlg, "STATIC", "Thư mục con:", SS_LEFT, 14, 66, 160, 18, 0, st.font_bold);
        st.hwnd_case_edit_sub = make_ctrl(
            dlg,
            "EDIT",
            "",
            WS_BORDER | WS_TABSTOP | ES_AUTOHSCROLL,
            14,
            86,
            296,
            26,
            ID_CASE_EDIT_SUB,
            st.font_normal,
        );

        make_ctrl(dlg, "BUTTON", "Hủy", BS_PUSHBUTTON | WS_TABSTOP, 152, 122, 74, 26, ID_CASE_BTN_CANCEL, st.font_normal);
        make_ctrl(dlg, "BUTTON", "OK", BS_DEFPUSHBUTTON | WS_TABSTOP, 234, 122, 76, 26, ID_CASE_BTN_OK, st.font_bold);

        st.old_edit_code_proc = SetWindowLongPtrW(
            st.hwnd_case_edit_code,
            GWLP_WNDPROC,
            case_edit_subclass as *const () as isize,
        );
        st.old_edit_sub_proc = SetWindowLongPtrW(
            st.hwnd_case_edit_sub,
            GWLP_WNDPROC,
            case_edit_subclass as *const () as isize,
        );

        SetWindowPos(dlg, HWND_TOPMOST, x, y, 0, 0, SWP_NOSIZE);
        force_foreground(dlg);
        if !new_case && !initial_code.is_empty() {
            SetFocus(st.hwnd_case_edit_sub);
        } else {
            SetFocus(st.hwnd_case_edit_code);
        }
    }
}

unsafe extern "system" fn case_dlg_proc(
    hwnd: HWND,
    msg: u32,
    wparam: WPARAM,
    lparam: LPARAM,
) -> LRESULT {
    match msg {
        WM_COMMAND => {
            let id = wparam & 0xFFFF;
            let code = (wparam >> 16) & 0xFFFF;
            if id == ID_CASE_EDIT_CODE && code == EN_CHANGE as usize {
                with_app(|st| {
                    let val = get_window_text(st.hwnd_case_edit_code);
                    let trimmed = val.trim();
                    if trimmed.len() == 5 && trimmed.chars().all(|c| c.is_ascii_digit()) {
                        SetFocus(st.hwnd_case_edit_sub);
                    }
                });
                return 0;
            }
            if id == ID_CASE_BTN_OK {
                with_app(|st| {
                    let case_code = sanitize_folder_name(&get_window_text(st.hwnd_case_edit_code));
                    let subfolder = sanitize_folder_name(&get_window_text(st.hwnd_case_edit_sub));
                    if case_code.is_empty() {
                        MessageBeep(MB_ICONEXCLAMATION);
                        SetFocus(st.hwnd_case_edit_code);
                        return;
                    }
                    if subfolder.is_empty() {
                        MessageBeep(MB_ICONEXCLAMATION);
                        SetFocus(st.hwnd_case_edit_sub);
                        return;
                    }
                    DestroyWindow(hwnd);
                    st.hwnd_case_dlg = null_mut();
                    st.workflow_busy = false;
                    st.config.current_case_code = case_code.clone();
                    save_config(&st.config);

                    let watch_dir = PathBuf::from(st.config.watch_dir.clone());
                    let quiet = st.config.quiet_seconds;
                    let timeout = st.config.timeout_seconds;
                    let main_val = st.hwnd_main as usize;

                    thread::spawn(move || {
                        let res = gather_all_loose_files(&watch_dir, &case_code, &subfolder, quiet, timeout);
                        let rel = format!("{}/{}", case_code, subfolder);
                        let msg_str = match res {
                            Ok(n) if n > 0 => {
                                MessageBeep(MB_OK);
                                format!("✓ +{} file → {}", n, rel)
                            }
                            Ok(_) => format!("Đã tạo {} (0 file)", rel),
                            Err(e) => e,
                        };
                        let boxed = Box::into_raw(Box::new(msg_str)) as LPARAM;
                        PostMessageW(main_val as HWND, WM_GATHER_DONE, 0, boxed);
                    });
                });
                return 0;
            }
            if id == ID_CASE_BTN_CANCEL {
                with_app(|st| {
                    DestroyWindow(hwnd);
                    st.hwnd_case_dlg = null_mut();
                    st.workflow_busy = false;
                });
                return 0;
            }
        }
        WM_CLOSE => {
            with_app(|st| {
                DestroyWindow(hwnd);
                st.hwnd_case_dlg = null_mut();
                st.workflow_busy = false;
            });
            return 0;
        }
        _ => {}
    }
    DefWindowProcW(hwnd, msg, wparam, lparam)
}

// --- Rich Stats Report Dialog ---
fn lv_insert_row(lv: HWND, idx: usize, cols: &[String]) {
    unsafe {
        let mut w0 = to_wide(&cols[0]);
        let mut item: LVITEMW = zeroed();
        item.mask = LVIF_TEXT;
        item.iItem = idx as i32;
        item.iSubItem = 0;
        item.pszText = w0.as_mut_ptr();
        SendMessageW(lv, LVM_INSERTITEMW, 0, &item as *const _ as LPARAM);

        for (sub_i, text) in cols.iter().enumerate().skip(1) {
            let mut ws = to_wide(text);
            let mut sub: LVITEMW = zeroed();
            sub.iSubItem = sub_i as i32;
            sub.pszText = ws.as_mut_ptr();
            SendMessageW(lv, LVM_SETITEMTEXTW, idx, &sub as *const _ as LPARAM);
        }
    }
}

fn refresh_stats_dialog(st: &AppState) {
    if st.hwnd_stats_dlg.is_null() {
        return;
    }
    let price = st.config.price_per_case;
    let today = get_today_summary(price);
    let today_str = local_date_string();
    let cps = load_checkpoints(Some(&today_str));

    set_text(
        st.hwnd_stats_line1,
        &format!(
            "Thu nhập: {}   |   Tiền/giờ: {}/h   |   Ước tính 8h: {}",
            format_vnd(today.earnings as f64),
            format_vnd(today.vnd_per_hour),
            format_vnd(today.est_8h_earnings)
        ),
    );
    let span = if !today.first_hm.is_empty() {
        format!(" ({} → {})", today.first_hm, today.last_hm)
    } else {
        String::new()
    };
    set_text(
        st.hwnd_stats_line2,
        &format!(
            "Thời gian làm: {}{}   |   Tốc độ: {:.1} phút/bộ ({:.1} bộ/h)   |   {:.0} giây/đợt gom",
            format_duration(today.active_minutes),
            span,
            today.minutes_per_case,
            today.cases_per_hour,
            today.sec_per_batch
        ),
    );
    set_text(
        st.hwnd_stats_line3,
        &format!(
            "Sản lượng: {} bộ  |  {} mục con ({} đợt)  |  {} file ({:.0} file/h)  |  TB: {:.1} file/bộ · {:.1} mục/bộ",
            today.cases,
            today.subfolders,
            today.batches,
            today.files,
            today.files_per_hour,
            today.files_per_case,
            today.subs_per_case
        ),
    );

    let cp_summary = if let Some(last) = cps.last() {
        if last.kind == "start" {
            format!("Ca bắt đầu lúc {} (tổng {} mốc hôm nay)", last.hm, cps.len())
        } else {
            format!(
                "Mốc gần nhất [{}]: +{} bộ trong {} ({:.1} bộ/h)  |  Tổng {} mốc hôm nay",
                last.hm,
                last.delta_cases,
                format_duration(last.delta_minutes),
                last.delta_cph,
                cps.len()
            )
        }
    } else {
        "Chưa có mốc — bấm 'Bắt đầu ca' để tính giờ ngay, hoặc 'Checkpoint' để đo từng chặng.".to_string()
    };
    set_text(st.hwnd_stats_line4, &cp_summary);

    let disk = count_folders_in_watch_dir(&st.config.watch_dir);
    set_text(
        st.hwnd_stats_line5,
        &format!(
            "Đếm trực tiếp thư mục scan: {} bộ hồ sơ  |  {} thư mục con  |  {} file",
            disk.case_folders, disk.subfolders, disk.files
        ),
    );

    unsafe {
        SendMessageW(st.hwnd_stats_list, LVM_DELETEALLITEMS, 0, 0);
        for (idx, row) in get_daily_history(price).iter().enumerate() {
            let cols = [
                row.date.clone(),
                row.cases.to_string(),
                row.subfolders.to_string(),
                row.files.to_string(),
                format!("{:.1}", row.files_per_case),
                format_duration(row.active_minutes),
                format!("{:.1}", row.minutes_per_case),
                format!("{:.1}", row.cases_per_hour),
                format_vnd(row.vnd_per_hour),
                format_vnd(row.earnings as f64),
            ];
            lv_insert_row(st.hwnd_stats_list, idx, &cols);
        }

        SendMessageW(st.hwnd_stats_cp_list, LVM_DELETEALLITEMS, 0, 0);
        for (idx, cp) in cps.iter().rev().enumerate() {
            let kind_lbl = if cp.kind == "start" { "Bắt đầu ca" } else { "Checkpoint" };
            let delta_lbl = if cp.kind == "start" {
                "-".to_string()
            } else {
                format!("+{} bộ / {}", cp.delta_cases, format_duration(cp.delta_minutes))
            };
            let rate_lbl = if cp.kind == "start" {
                "-".to_string()
            } else {
                format!("{:.1} bộ/h", cp.delta_cph)
            };
            let cols = [
                cp.hm.clone(),
                kind_lbl.to_string(),
                cp.cases.to_string(),
                cp.files.to_string(),
                delta_lbl,
                rate_lbl,
            ];
            lv_insert_row(st.hwnd_stats_cp_list, idx, &cols);
        }
    }
}

fn open_stats_dialog(st: &mut AppState) {
    if !st.hwnd_stats_dlg.is_null() {
        unsafe {
            ShowWindow(st.hwnd_stats_dlg, SW_RESTORE);
            force_foreground(st.hwnd_stats_dlg);
        }
        refresh_stats_dialog(st);
        return;
    }

    let cls = to_wide("SoHoaStatsDlgClass");
    let title = to_wide("Báo cáo & Phiên làm việc");
    let w = 880;
    let h = 570;
    unsafe {
        let sw = GetSystemMetrics(SM_CXSCREEN);
        let sh = GetSystemMetrics(SM_CYSCREEN);
        let hinst = GetModuleHandleW(null());
        let dlg = CreateWindowExW(
            0,
            cls.as_ptr(),
            title.as_ptr(),
            WS_OVERLAPPED | WS_CAPTION | WS_SYSMENU | WS_MINIMIZEBOX | WS_VISIBLE,
            (sw - w) / 2,
            (sh - h) / 2,
            w,
            h,
            st.hwnd_main,
            null_mut(),
            hinst,
            null(),
        );
        st.hwnd_stats_dlg = dlg;

        // Top row: Title + Price
        make_ctrl(dlg, "STATIC", "Báo cáo năng suất & thu nhập", SS_LEFT, 14, 12, 300, 22, 0, st.font_title);
        make_ctrl(dlg, "STATIC", "Đơn giá:", SS_LEFT, 610, 14, 62, 20, 0, st.font_bold);
        st.hwnd_stats_price = make_ctrl(
            dlg,
            "EDIT",
            &st.config.price_per_case.to_string(),
            WS_BORDER | WS_TABSTOP | ES_AUTOHSCROLL,
            676,
            11,
            88,
            24,
            ID_STATS_EDIT_PRICE,
            st.font_normal,
        );
        make_ctrl(dlg, "BUTTON", "Lưu", BS_PUSHBUTTON | WS_TABSTOP, 770, 10, 80, 26, ID_STATS_BTN_SAVE_PRICE, st.font_bold);

        // Action row: Session Start, Checkpoint, Reset, Export, Refresh
        make_ctrl(dlg, "BUTTON", "▶ Bắt đầu ca", BS_DEFPUSHBUTTON | WS_TABSTOP, 14, 42, 114, 28, ID_STATS_BTN_START_SESSION, st.font_bold);
        make_ctrl(dlg, "BUTTON", "⚑ Checkpoint", BS_PUSHBUTTON | WS_TABSTOP, 134, 42, 114, 28, ID_STATS_BTN_CHECKPOINT, st.font_bold);
        make_ctrl(dlg, "BUTTON", "↺ Reset hôm nay", BS_PUSHBUTTON | WS_TABSTOP, 254, 42, 126, 28, ID_STATS_BTN_RESET, st.font_normal);

        make_ctrl(dlg, "BUTTON", "Xuất CSV", BS_PUSHBUTTON | WS_TABSTOP, 666, 42, 90, 28, ID_STATS_BTN_EXPORT, st.font_normal);
        make_ctrl(dlg, "BUTTON", "Làm mới", BS_PUSHBUTTON | WS_TABSTOP, 762, 42, 88, 28, ID_STATS_BTN_REFRESH, st.font_normal);

        // 5 detailed KPI lines
        st.hwnd_stats_line1 = make_ctrl(dlg, "STATIC", "", SS_LEFT, 14, 80, 836, 20, 0, st.font_bold);
        st.hwnd_stats_line2 = make_ctrl(dlg, "STATIC", "", SS_LEFT, 14, 102, 836, 20, 0, st.font_normal);
        st.hwnd_stats_line3 = make_ctrl(dlg, "STATIC", "", SS_LEFT, 14, 124, 836, 20, 0, st.font_normal);
        st.hwnd_stats_line4 = make_ctrl(dlg, "STATIC", "", SS_LEFT, 14, 146, 836, 20, 0, st.font_bold);
        st.hwnd_stats_line5 = make_ctrl(dlg, "STATIC", "", SS_LEFT, 14, 168, 836, 20, 0, st.font_normal);

        // Table 1: Daily History
        make_ctrl(dlg, "STATIC", "Lịch sử theo ngày:", SS_LEFT, 14, 194, 200, 18, 0, st.font_bold);
        let lv = CreateWindowExW(
            0,
            WC_LISTVIEWW,
            null(),
            WS_CHILD | WS_VISIBLE | WS_BORDER | LVS_REPORT | LVS_SINGLESEL,
            14,
            214,
            836,
            174,
            dlg,
            null_mut(),
            hinst,
            null(),
        );
        set_font(lv, st.font_normal);
        SendMessageW(lv, LVM_SETEXTENDEDLISTVIEWSTYLE, 0, (LVS_EX_FULLROWSELECT | LVS_EX_GRIDLINES) as LPARAM);
        let cols = [
            ("Ngày", 86),
            ("Số bộ", 54),
            ("Mục con", 62),
            ("File", 56),
            ("File/bộ", 60),
            ("Đã làm", 68),
            ("Phút/bộ", 66),
            ("Bộ/giờ", 64),
            ("VNĐ/giờ", 110),
            ("Thành tiền", 116),
        ];
        for (i, &(label, cw)) in cols.iter().enumerate() {
            let mut wl = to_wide(label);
            let mut col: LVCOLUMNW = zeroed();
            col.mask = LVCF_TEXT | LVCF_WIDTH | LVCF_FMT;
            col.fmt = LVCFMT_CENTER;
            col.cx = cw;
            col.pszText = wl.as_mut_ptr();
            SendMessageW(lv, LVM_INSERTCOLUMNW, i, &col as *const _ as LPARAM);
        }
        st.hwnd_stats_list = lv;

        // Table 2: Today's Checkpoints
        make_ctrl(dlg, "STATIC", "Mốc / Checkpoint hôm nay:", SS_LEFT, 14, 396, 240, 18, 0, st.font_bold);
        let lv_cp = CreateWindowExW(
            0,
            WC_LISTVIEWW,
            null(),
            WS_CHILD | WS_VISIBLE | WS_BORDER | LVS_REPORT | LVS_SINGLESEL,
            14,
            416,
            836,
            106,
            dlg,
            null_mut(),
            hinst,
            null(),
        );
        set_font(lv_cp, st.font_normal);
        SendMessageW(lv_cp, LVM_SETEXTENDEDLISTVIEWSTYLE, 0, (LVS_EX_FULLROWSELECT | LVS_EX_GRIDLINES) as LPARAM);
        let cp_cols = [
            ("Giờ", 80),
            ("Loại mốc", 120),
            ("Tổng bộ", 90),
            ("Tổng file", 90),
            ("Chặng (+bộ / thời gian)", 220),
            ("Tốc độ chặng", 140),
        ];
        for (i, &(label, cw)) in cp_cols.iter().enumerate() {
            let mut wl = to_wide(label);
            let mut col: LVCOLUMNW = zeroed();
            col.mask = LVCF_TEXT | LVCF_WIDTH | LVCF_FMT;
            col.fmt = LVCFMT_CENTER;
            col.cx = cw;
            col.pszText = wl.as_mut_ptr();
            SendMessageW(lv_cp, LVM_INSERTCOLUMNW, i, &col as *const _ as LPARAM);
        }
        st.hwnd_stats_cp_list = lv_cp;
    }
    refresh_stats_dialog(st);
}

unsafe extern "system" fn stats_dlg_proc(
    hwnd: HWND,
    msg: u32,
    wparam: WPARAM,
    lparam: LPARAM,
) -> LRESULT {
    match msg {
        WM_COMMAND => {
            let id = wparam & 0xFFFF;
            match id {
                ID_STATS_BTN_SAVE_PRICE => {
                    with_app(|st| {
                        let raw = get_window_text(st.hwnd_stats_price)
                            .replace('.', "")
                            .replace(',', "")
                            .trim()
                            .to_string();
                        if let Ok(p) = raw.parse::<i64>() {
                            st.config.price_per_case = p.max(0);
                            set_text(st.hwnd_stats_price, &st.config.price_per_case.to_string());
                            save_config(&st.config);
                            refresh_quick_stats(st);
                            refresh_stats_dialog(st);
                        }
                    });
                    return 0;
                }
                ID_STATS_BTN_START_SESSION => {
                    let cp = add_checkpoint("start");
                    with_app(|st| {
                        set_text(st.hwnd_lbl_status, &format!("▶ Đã bắt đầu ca lúc {}", cp.hm));
                        refresh_quick_stats(st);
                        refresh_stats_dialog(st);
                    });
                    return 0;
                }
                ID_STATS_BTN_CHECKPOINT => {
                    let cp = add_checkpoint("checkpoint");
                    with_app(|st| {
                        set_text(
                            st.hwnd_lbl_status,
                            &format!(
                                "⚑ Mốc {}: +{} bộ / {} ({:.1} bộ/h)",
                                cp.hm,
                                cp.delta_cases,
                                format_duration(cp.delta_minutes),
                                cp.delta_cph
                            ),
                        );
                        refresh_quick_stats(st);
                        refresh_stats_dialog(st);
                    });
                    return 0;
                }
                ID_STATS_BTN_RESET => {
                    let ans = msg_box(
                        hwnd,
                        "Reset thống kê hôm nay",
                        "Xóa toàn bộ log & mốc checkpoint của hôm nay để đếm lại từ 0?\n(Không xóa file trong thư mục scan)",
                        MB_YESNO | MB_ICONQUESTION,
                    );
                    if ans == IDYES {
                        reset_today();
                        with_app(|st| {
                            set_text(st.hwnd_lbl_status, "↺ Đã reset thống kê hôm nay.");
                            refresh_quick_stats(st);
                            refresh_stats_dialog(st);
                        });
                    }
                    return 0;
                }
                ID_STATS_BTN_REFRESH => {
                    with_app(|st| {
                        refresh_quick_stats(st);
                        refresh_stats_dialog(st);
                    });
                    return 0;
                }
                ID_STATS_BTN_EXPORT => {
                    with_app(|st| {
                        if let Some(path) = save_csv_dialog(hwnd) {
                            if export_csv(Path::new(&path), st.config.price_per_case) {
                                msg_box(hwnd, "Xuất CSV thành công", &format!("Đã lưu tại:\n{}", path), MB_OK | MB_ICONINFORMATION);
                            } else {
                                msg_box(hwnd, "Lỗi xuất CSV", "Không thể ghi file CSV.", MB_OK | MB_ICONERROR);
                            }
                        }
                    });
                    return 0;
                }
                _ => {}
            }
        }
        WM_CLOSE => {
            with_app(|st| {
                DestroyWindow(hwnd);
                st.hwnd_stats_dlg = null_mut();
            });
            return 0;
        }
        _ => {}
    }
    DefWindowProcW(hwnd, msg, wparam, lparam)
}

// --- Tray Menu ---
fn show_tray_menu(hwnd: HWND) {
    let toggle_label = with_app(|st| {
        if st.is_listening {
            format!("Tắt ({} / {})", st.config.hotkey, st.config.hotkey_new_case)
        } else {
            format!("Bật ({} / {})", st.config.hotkey, st.config.hotkey_new_case)
        }
    })
    .unwrap_or_else(|| "Bật".to_string());

    unsafe {
        let hmenu = CreatePopupMenu();
        AppendMenuW(hmenu, MF_STRING, ID_TRAY_TOGGLE, to_wide(&toggle_label).as_ptr());
        AppendMenuW(hmenu, MF_STRING, ID_TRAY_SETTINGS, to_wide("Mở cửa sổ").as_ptr());
        AppendMenuW(hmenu, MF_STRING, ID_TRAY_OPEN_DIR, to_wide("Mở thư mục").as_ptr());
        AppendMenuW(hmenu, MF_SEPARATOR, 0, null());
        AppendMenuW(hmenu, MF_STRING, ID_TRAY_SELF_DESTRUCT, to_wide("Tự hủy (Xóa tool)").as_ptr());
        AppendMenuW(hmenu, MF_STRING, ID_TRAY_EXIT, to_wide("Thoát").as_ptr());

        let mut pt = POINT { x: 0, y: 0 };
        GetCursorPos(&mut pt);
        SetForegroundWindow(hwnd);
        let cmd = TrackPopupMenu(hmenu, TPM_RIGHTBUTTON | TPM_RETURNCMD, pt.x, pt.y, 0, hwnd, null());
        DestroyMenu(hmenu);

        match cmd as usize {
            ID_TRAY_TOGGLE => {
                with_app(|st| {
                    if st.is_listening {
                        stop_listening(st);
                    } else {
                        start_listening(st);
                    }
                });
            }
            ID_TRAY_SETTINGS => {
                with_app(|st| {
                    refresh_quick_stats(st);
                    ShowWindow(st.hwnd_main, SW_RESTORE);
                    force_foreground(st.hwnd_main);
                });
            }
            ID_TRAY_OPEN_DIR => {
                with_app(|st| open_watch_dir(st));
            }
            ID_TRAY_SELF_DESTRUCT => {
                with_app(|st| confirm_and_self_destruct(st));
            }
            ID_TRAY_EXIT => {
                with_app(|st| {
                    sync_config_from_ui(st);
                    st.listener_continue.stop();
                    st.listener_new_case.stop();
                    remove_tray_icon(st.hwnd_main);
                    DestroyWindow(st.hwnd_main);
                });
            }
            _ => {}
        }
    }
}

// --- Main Window Proc ---
unsafe extern "system" fn main_wnd_proc(
    hwnd: HWND,
    msg: u32,
    wparam: WPARAM,
    lparam: LPARAM,
) -> LRESULT {
    match msg {
        WM_TRAYICON => {
            let ev = lparam as u32;
            if ev == WM_RBUTTONUP || ev == WM_LBUTTONUP {
                show_tray_menu(hwnd);
            }
            return 0;
        }
        WM_HOTKEY_TRIGGER => {
            let new_case = wparam != 0;
            with_app(|st| trigger_auto_workflow(st, new_case));
            return 0;
        }
        WM_OPEN_CASE_DLG => {
            let new_case = wparam != 0;
            with_app(|st| open_case_dialog(st, new_case));
            return 0;
        }
        WM_GATHER_DONE => {
            let ptr = lparam as *mut String;
            if !ptr.is_null() {
                let text = *Box::from_raw(ptr);
                with_app(|st| {
                    set_text(st.hwnd_lbl_status, &text);
                    refresh_quick_stats(st);
                    refresh_stats_dialog(st);
                });
            }
            return 0;
        }
        WM_RECORD_DONE => {
            let ptr = lparam as *mut Vec<FlowStep>;
            if !ptr.is_null() {
                let recorded = *Box::from_raw(ptr);
                with_app(|st| {
                    st.is_recording = false;
                    set_text(st.hwnd_btn_pick, "Học luồng");
                    st.config.learned_steps = recorded;
                    save_config(&st.config);
                    update_coord_label(st);
                    let n = st.config.learned_steps.len();
                    set_text(
                        st.hwnd_lbl_status,
                        &format!("✓ Đã học xong {} bước. Bấm 'Xem bước' để kiểm tra.", n),
                    );
                    ShowWindow(st.hwnd_main, SW_RESTORE);
                    force_foreground(st.hwnd_main);
                    MessageBeep(MB_OK);
                    if n > 0 {
                        open_steps_dialog(st);
                    }
                });
            }
            return 0;
        }
        WM_COMMAND => {
            let id = wparam & 0xFFFF;
            let code = (wparam >> 16) & 0xFFFF;
            match id {
                ID_BTN_CHOOSE_DIR => {
                    with_app(|st| {
                        if let Some(dir) = browse_for_folder(hwnd, "Chọn thư mục làm việc") {
                            set_text(st.hwnd_dir, &dir);
                            sync_config_from_ui(st);
                        }
                    });
                    return 0;
                }
                ID_BTN_OPEN_DIR => {
                    with_app(|st| open_watch_dir(st));
                    return 0;
                }
                ID_CMB_HK1 | ID_CMB_HK2 if code == CBN_SELCHANGE as usize => {
                    with_app(|st| {
                        let idx1 = SendMessageW(st.hwnd_cmb_hk1, CB_GETCURSEL, 0, 0) as usize;
                        let idx2 = SendMessageW(st.hwnd_cmb_hk2, CB_GETCURSEL, 0, 0) as usize;
                        if idx1 < HOTKEY_OPTIONS.len() && idx2 < HOTKEY_OPTIONS.len() {
                            if idx1 == idx2 {
                                msg_box(hwnd, "Trùng phím tắt", "2 phím tắt không được trùng nhau!", MB_OK | MB_ICONWARNING);
                                let old1 = HOTKEY_OPTIONS.iter().position(|(k, _, _)| *k == st.config.hotkey).unwrap_or(0);
                                let old2 = HOTKEY_OPTIONS.iter().position(|(k, _, _)| *k == st.config.hotkey_new_case).unwrap_or(3);
                                SendMessageW(st.hwnd_cmb_hk1, CB_SETCURSEL, old1, 0);
                                SendMessageW(st.hwnd_cmb_hk2, CB_SETCURSEL, old2, 0);
                                return;
                            }
                            st.config.hotkey = HOTKEY_OPTIONS[idx1].0.to_string();
                            st.config.hotkey_new_case = HOTKEY_OPTIONS[idx2].0.to_string();
                            save_config(&st.config);
                            if st.is_listening {
                                stop_listening(st);
                                start_listening(st);
                            }
                        }
                    });
                    return 0;
                }
                ID_BTN_RECORD_FLOW => {
                    with_app(|st| start_recording_flow(st));
                    return 0;
                }
                ID_BTN_VIEW_STEPS => {
                    with_app(|st| open_steps_dialog(st));
                    return 0;
                }
                ID_BTN_SELF_DESTRUCT => {
                    with_app(|st| confirm_and_self_destruct(st));
                    return 0;
                }
                ID_BTN_STATS => {
                    with_app(|st| open_stats_dialog(st));
                    return 0;
                }
                ID_BTN_TOGGLE => {
                    with_app(|st| {
                        if st.is_listening {
                            stop_listening(st);
                        } else {
                            start_listening(st);
                        }
                    });
                    return 0;
                }
                ID_BTN_HIDE => {
                    with_app(|st| {
                        sync_config_from_ui(st);
                        ShowWindow(st.hwnd_main, SW_HIDE);
                    });
                    return 0;
                }
                _ => {}
            }
        }
        WM_CLOSE => {
            with_app(|st| {
                sync_config_from_ui(st);
                ShowWindow(st.hwnd_main, SW_HIDE);
            });
            return 0;
        }
        WM_DESTROY => {
            PostQuitMessage(0);
            return 0;
        }
        _ => {}
    }
    DefWindowProcW(hwnd, msg, wparam, lparam)
}

fn main() {
    enable_dpi_awareness();
    unsafe {
        CoInitializeEx(null(), COINIT_APARTMENTTHREADED as u32);
        let icc = INITCOMMONCONTROLSEX {
            dwSize: size_of::<INITCOMMONCONTROLSEX>() as u32,
            dwICC: ICC_LISTVIEW_CLASSES,
        };
        InitCommonControlsEx(&icc);

        let hinst = GetModuleHandleW(null());
        let bg_brush = CreateSolidBrush(0x00F8F8F8 as COLORREF);

        let main_cls = to_wide("SoHoaMainClass");
        RegisterClassW(&WNDCLASSW {
            style: CS_HREDRAW | CS_VREDRAW,
            lpfnWndProc: Some(main_wnd_proc),
            cbClsExtra: 0,
            cbWndExtra: 0,
            hInstance: hinst,
            hIcon: LoadIconW(null_mut(), IDI_APPLICATION),
            hCursor: LoadCursorW(null_mut(), IDC_ARROW),
            hbrBackground: (COLOR_BTNFACE + 1) as _,
            lpszMenuName: null(),
            lpszClassName: main_cls.as_ptr(),
        });

        let case_cls = to_wide("SoHoaCaseDlgClass");
        RegisterClassW(&WNDCLASSW {
            style: CS_HREDRAW | CS_VREDRAW,
            lpfnWndProc: Some(case_dlg_proc),
            cbClsExtra: 0,
            cbWndExtra: 0,
            hInstance: hinst,
            hIcon: LoadIconW(null_mut(), IDI_APPLICATION),
            hCursor: LoadCursorW(null_mut(), IDC_ARROW),
            hbrBackground: bg_brush,
            lpszMenuName: null(),
            lpszClassName: case_cls.as_ptr(),
        });

        let stats_cls = to_wide("SoHoaStatsDlgClass");
        RegisterClassW(&WNDCLASSW {
            style: CS_HREDRAW | CS_VREDRAW,
            lpfnWndProc: Some(stats_dlg_proc),
            cbClsExtra: 0,
            cbWndExtra: 0,
            hInstance: hinst,
            hIcon: LoadIconW(null_mut(), IDI_APPLICATION),
            hCursor: LoadCursorW(null_mut(), IDC_ARROW),
            hbrBackground: (COLOR_BTNFACE + 1) as _,
            lpszMenuName: null(),
            lpszClassName: stats_cls.as_ptr(),
        });

        let steps_cls = to_wide("SoHoaStepsDlgClass");
        RegisterClassW(&WNDCLASSW {
            style: CS_HREDRAW | CS_VREDRAW,
            lpfnWndProc: Some(steps_dlg_proc),
            cbClsExtra: 0,
            cbWndExtra: 0,
            hInstance: hinst,
            hIcon: LoadIconW(null_mut(), IDI_APPLICATION),
            hCursor: LoadCursorW(null_mut(), IDC_ARROW),
            hbrBackground: (COLOR_BTNFACE + 1) as _,
            lpszMenuName: null(),
            lpszClassName: steps_cls.as_ptr(),
        });

        // Ultra-compact main window
        let w = 496;
        let h = 250;
        let sw = GetSystemMetrics(SM_CXSCREEN);
        let sh = GetSystemMetrics(SM_CYSCREEN);
        let title = to_wide("Số Hóa v4");

        let hwnd_main = CreateWindowExW(
            0,
            main_cls.as_ptr(),
            title.as_ptr(),
            WS_OVERLAPPED | WS_CAPTION | WS_SYSMENU | WS_MINIMIZEBOX,
            (sw - w) / 2,
            (sh - h) / 2,
            w,
            h,
            null_mut(),
            null_mut(),
            hinst,
            null(),
        );

        let font_normal = create_font(-14, false);
        let font_bold = create_font(-14, true);
        let font_title = create_font(-17, true);

        let cfg = load_config();

        // Row 1: Title + Self-destruct + Toggle + Hide-to-tray
        make_ctrl(hwnd_main, "STATIC", "Số Hóa v4", SS_LEFT, 14, 12, 130, 24, 0, font_title);
        make_ctrl(hwnd_main, "BUTTON", "Tự hủy", BS_PUSHBUTTON | WS_TABSTOP, 256, 10, 74, 26, ID_BTN_SELF_DESTRUCT, font_normal);
        let hwnd_btn_toggle = make_ctrl(hwnd_main, "BUTTON", "▶ Bật", BS_DEFPUSHBUTTON | WS_TABSTOP, 336, 10, 92, 26, ID_BTN_TOGGLE, font_bold);
        make_ctrl(hwnd_main, "BUTTON", "▾", BS_PUSHBUTTON | WS_TABSTOP, 434, 10, 32, 26, ID_BTN_HIDE, font_bold);

        // Row 2: Watch folder
        make_ctrl(hwnd_main, "STATIC", "Thư mục:", SS_LEFT, 14, 49, 64, 20, 0, font_bold);
        let hwnd_dir = make_ctrl(
            hwnd_main,
            "EDIT",
            &cfg.watch_dir,
            WS_BORDER | WS_TABSTOP | ES_AUTOHSCROLL,
            82,
            46,
            264,
            25,
            ID_EDIT_DIR,
            font_normal,
        );
        make_ctrl(hwnd_main, "BUTTON", "Chọn", BS_PUSHBUTTON | WS_TABSTOP, 352, 45, 56, 26, ID_BTN_CHOOSE_DIR, font_normal);
        make_ctrl(hwnd_main, "BUTTON", "Mở", BS_PUSHBUTTON | WS_TABSTOP, 414, 45, 52, 26, ID_BTN_OPEN_DIR, font_normal);

        // Row 3: Dual hotkeys on 1 compact row
        make_ctrl(hwnd_main, "STATIC", "Tiếp tục:", SS_LEFT, 14, 84, 64, 20, 0, font_bold);
        let hwnd_cmb_hk1 = make_ctrl(
            hwnd_main,
            "COMBOBOX",
            "",
            CBS_DROPDOWNLIST | WS_VSCROLL | WS_TABSTOP,
            82,
            80,
            116,
            200,
            ID_CMB_HK1,
            font_normal,
        );
        make_ctrl(hwnd_main, "STATIC", "Mã mới:", SS_LEFT, 224, 84, 60, 20, 0, font_bold);
        let hwnd_cmb_hk2 = make_ctrl(
            hwnd_main,
            "COMBOBOX",
            "",
            CBS_DROPDOWNLIST | WS_VSCROLL | WS_TABSTOP,
            288,
            80,
            116,
            200,
            ID_CMB_HK2,
            font_normal,
        );

        for (i, &(label, _, _)) in HOTKEY_OPTIONS.iter().enumerate() {
            let wl = to_wide(label);
            SendMessageW(hwnd_cmb_hk1, CB_ADDSTRING, 0, wl.as_ptr() as LPARAM);
            SendMessageW(hwnd_cmb_hk2, CB_ADDSTRING, 0, wl.as_ptr() as LPARAM);
            if label == cfg.hotkey {
                SendMessageW(hwnd_cmb_hk1, CB_SETCURSEL, i, 0);
            }
            if label == cfg.hotkey_new_case {
                SendMessageW(hwnd_cmb_hk2, CB_SETCURSEL, i, 0);
            }
        }

        // Row 4: Flow learning
        make_ctrl(hwnd_main, "STATIC", "Luồng:", SS_LEFT, 14, 118, 64, 20, 0, font_bold);
        let hwnd_lbl_coord = make_ctrl(hwnd_main, "STATIC", "Chưa học (chỉ gom file)", SS_LEFT, 82, 118, 196, 20, 0, font_normal);
        let hwnd_btn_pick = make_ctrl(hwnd_main, "BUTTON", "Học luồng", BS_PUSHBUTTON | WS_TABSTOP, 284, 114, 90, 26, ID_BTN_RECORD_FLOW, font_bold);
        make_ctrl(hwnd_main, "BUTTON", "Xem bước", BS_PUSHBUTTON | WS_TABSTOP, 380, 114, 86, 26, ID_BTN_VIEW_STEPS, font_normal);

        // Row 5: Quick stats + Report button
        let hwnd_lbl_quick_stats = make_ctrl(hwnd_main, "STATIC", "0 bộ | 0p | 0 đ (0 đ/h)", SS_LEFT, 14, 154, 344, 20, 0, font_normal);
        make_ctrl(hwnd_main, "BUTTON", "Báo cáo", BS_PUSHBUTTON | WS_TABSTOP, 366, 149, 100, 26, ID_BTN_STATS, font_bold);

        // Row 6: Compact status
        let hwnd_lbl_status = make_ctrl(hwnd_main, "STATIC", "Sẵn sàng.", SS_LEFT, 14, 184, 452, 18, 0, font_normal);

        let auto_start = is_valid_dir(&cfg.watch_dir);

        let state = AppState {
            hwnd_main,
            hwnd_dir,
            hwnd_cmb_hk1,
            hwnd_cmb_hk2,
            hwnd_lbl_coord,
            hwnd_btn_pick,
            hwnd_lbl_quick_stats,
            hwnd_btn_toggle,
            hwnd_lbl_status,
            hwnd_case_dlg: null_mut(),
            hwnd_case_edit_code: null_mut(),
            hwnd_case_edit_sub: null_mut(),
            hwnd_stats_dlg: null_mut(),
            hwnd_stats_price: null_mut(),
            hwnd_stats_line1: null_mut(),
            hwnd_stats_line2: null_mut(),
            hwnd_stats_line3: null_mut(),
            hwnd_stats_line4: null_mut(),
            hwnd_stats_line5: null_mut(),
            hwnd_stats_list: null_mut(),
            hwnd_stats_cp_list: null_mut(),
            hwnd_steps_dlg: null_mut(),
            hwnd_steps_list: null_mut(),
            font_normal,
            font_bold,
            font_title,
            config: cfg,
            listener_continue: GlobalHotkeyListener::new(),
            listener_new_case: GlobalHotkeyListener::new(),
            is_listening: false,
            is_recording: false,
            record_stop_flag: Arc::new(AtomicBool::new(false)),
            workflow_busy: false,
            case_dlg_new: false,
            old_edit_code_proc: 0,
            old_edit_sub_proc: 0,
        };

        APP.with(|cell| {
            *cell.borrow_mut() = Some(state);
        });

        add_tray_icon(hwnd_main, "Số Hóa v4");

        with_app(|st| {
            update_coord_label(st);
            refresh_quick_stats(st);
            if auto_start {
                start_listening(st);
                ShowWindow(hwnd_main, SW_HIDE);
            } else {
                set_text(st.hwnd_lbl_status, "Chọn thư mục để bắt đầu.");
                ShowWindow(hwnd_main, SW_SHOW);
            }
        });

        let mut msg: MSG = zeroed();
        while GetMessageW(&mut msg, null_mut(), 0, 0) > 0 {
            TranslateMessage(&msg);
            DispatchMessageW(&msg);
        }
    }
}
