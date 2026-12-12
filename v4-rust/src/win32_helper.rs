use crate::config::{app_base_dir, step_template_path, FlowStep, SaveTarget, VK_CONTROL};
use std::fs::File;
use std::io::BufWriter;
use std::mem::{size_of, zeroed};
use std::path::Path;
use std::ptr::null_mut;
use std::sync::atomic::{AtomicBool, AtomicU32, Ordering};
use std::sync::{Arc, Mutex, OnceLock};
use std::thread::{self, JoinHandle};
use std::time::{Duration, Instant};

use windows_sys::Win32::Foundation::{BOOL, HWND, LPARAM, POINT, RECT};
use windows_sys::Win32::Graphics::Gdi::{
    BitBlt, CreateCompatibleBitmap, CreateCompatibleDC, DeleteDC, DeleteObject, GetDC, GetDIBits,
    ReleaseDC, SelectObject, BITMAPINFO, BITMAPINFOHEADER, BI_RGB, DIB_RGB_COLORS, SRCCOPY,
};
use windows_sys::Win32::Graphics::GdiPlus::{
    BitmapData, GdipBitmapLockBits, GdipBitmapUnlockBits, GdipCreateBitmapFromFile,
    GdipDisposeImage, GdipGetImageHeight, GdipGetImageWidth, GdiplusStartup, GdiplusStartupInput,
    Rect as GpRect, ImageLockModeRead,
};
use windows_sys::Win32::System::Threading::{AttachThreadInput, GetCurrentThreadId};
use windows_sys::Win32::UI::HiDpi::{
    SetProcessDpiAwarenessContext, DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2,
};
use windows_sys::Win32::UI::Input::KeyboardAndMouse::{
    GetAsyncKeyState, MapVirtualKeyW, RegisterHotKey, SendInput, UnregisterHotKey, INPUT, INPUT_0,
    INPUT_KEYBOARD, INPUT_MOUSE, KEYBDINPUT, KEYEVENTF_KEYUP, MOD_NOREPEAT, MOUSEEVENTF_LEFTDOWN,
    MOUSEEVENTF_LEFTUP, MOUSEINPUT,
};
use windows_sys::Win32::UI::WindowsAndMessaging::{
    BringWindowToTop, EnumChildWindows, EnumWindows, GetAncestor, GetClassNameW, GetCursorPos,
    GetDlgCtrlID, GetDlgItem, GetForegroundWindow, GetMessageW, GetSystemMetrics,
    GetWindowRect, GetWindowTextLengthW, GetWindowTextW, GetWindowThreadProcessId,
    IsWindowVisible, PostThreadMessageW, SendMessageW, SetCursorPos, SetForegroundWindow,
    WindowFromPoint, BM_CLICK, GA_ROOT, MSG, SM_CXSCREEN, SM_CXVIRTUALSCREEN, SM_CYSCREEN,
    SM_CYVIRTUALSCREEN, SM_XVIRTUALSCREEN, SM_YVIRTUALSCREEN, WM_HOTKEY, WM_QUIT,
};

pub const VK_RETURN: u16 = 0x0D;
pub const VK_RIGHT: u16 = 0x27;

pub fn to_wide(s: &str) -> Vec<u16> {
    s.encode_utf16().chain(std::iter::once(0)).collect()
}

pub fn enable_dpi_awareness() {
    unsafe {
        let _ = SetProcessDpiAwarenessContext(DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2);
    }
}

pub fn send_key(vk: u16) {
    unsafe {
        let scan = MapVirtualKeyW(vk as u32, 0) as u16;
        let down = INPUT {
            r#type: INPUT_KEYBOARD,
            Anonymous: INPUT_0 {
                ki: KEYBDINPUT {
                    wVk: vk,
                    wScan: scan,
                    dwFlags: 0,
                    time: 0,
                    dwExtraInfo: 0,
                },
            },
        };
        let up = INPUT {
            r#type: INPUT_KEYBOARD,
            Anonymous: INPUT_0 {
                ki: KEYBDINPUT {
                    wVk: vk,
                    wScan: scan,
                    dwFlags: KEYEVENTF_KEYUP,
                    time: 0,
                    dwExtraInfo: 0,
                },
            },
        };
        SendInput(1, &down, size_of::<INPUT>() as i32);
        thread::sleep(Duration::from_millis(15));
        SendInput(1, &up, size_of::<INPUT>() as i32);
    }
}

pub fn get_cursor_pos() -> (i32, i32) {
    unsafe {
        let mut pt = POINT { x: 0, y: 0 };
        GetCursorPos(&mut pt);
        (pt.x, pt.y)
    }
}

pub fn click_at(x: i32, y: i32, restore_cursor: bool) {
    let (old_x, old_y) = get_cursor_pos();
    unsafe {
        SetCursorPos(x, y);
        thread::sleep(Duration::from_millis(15));
        let down = INPUT {
            r#type: INPUT_MOUSE,
            Anonymous: INPUT_0 {
                mi: MOUSEINPUT {
                    dx: 0,
                    dy: 0,
                    mouseData: 0,
                    dwFlags: MOUSEEVENTF_LEFTDOWN,
                    time: 0,
                    dwExtraInfo: 0,
                },
            },
        };
        let up = INPUT {
            r#type: INPUT_MOUSE,
            Anonymous: INPUT_0 {
                mi: MOUSEINPUT {
                    dx: 0,
                    dy: 0,
                    mouseData: 0,
                    dwFlags: MOUSEEVENTF_LEFTUP,
                    time: 0,
                    dwExtraInfo: 0,
                },
            },
        };
        SendInput(1, &down, size_of::<INPUT>() as i32);
        thread::sleep(Duration::from_millis(15));
        SendInput(1, &up, size_of::<INPUT>() as i32);
        if restore_cursor {
            thread::sleep(Duration::from_millis(15));
            SetCursorPos(old_x, old_y);
        }
    }
}

pub fn capture_screen_region(x: i32, y: i32, w: i32, h: i32) -> Option<(usize, usize, Vec<u8>)> {
    let w = w.max(1);
    let h = h.max(1);
    unsafe {
        let hdc_screen = GetDC(null_mut());
        if hdc_screen.is_null() {
            return None;
        }
        let hdc_mem = CreateCompatibleDC(hdc_screen);
        if hdc_mem.is_null() {
            ReleaseDC(null_mut(), hdc_screen);
            return None;
        }
        let hbmp = CreateCompatibleBitmap(hdc_screen, w, h);
        if hbmp.is_null() {
            DeleteDC(hdc_mem);
            ReleaseDC(null_mut(), hdc_screen);
            return None;
        }
        let old = SelectObject(hdc_mem, hbmp);
        let ok = BitBlt(hdc_mem, 0, 0, w, h, hdc_screen, x, y, SRCCOPY);
        let mut out = None;
        if ok != 0 {
            let mut bmi: BITMAPINFO = zeroed();
            bmi.bmiHeader.biSize = size_of::<BITMAPINFOHEADER>() as u32;
            bmi.bmiHeader.biWidth = w;
            bmi.bmiHeader.biHeight = -h; // top-down
            bmi.bmiHeader.biPlanes = 1;
            bmi.bmiHeader.biBitCount = 32;
            bmi.bmiHeader.biCompression = BI_RGB;
            let mut buf = vec![0u8; (w as usize) * (h as usize) * 4];
            let lines = GetDIBits(
                hdc_mem,
                hbmp,
                0,
                h as u32,
                buf.as_mut_ptr() as *mut _,
                &mut bmi,
                DIB_RGB_COLORS,
            );
            if lines > 0 {
                out = Some((w as usize, h as usize, buf));
            }
        }
        SelectObject(hdc_mem, old);
        DeleteObject(hbmp);
        DeleteDC(hdc_mem);
        ReleaseDC(null_mut(), hdc_screen);
        out
    }
}

pub fn save_bgra_as_png(path: &Path, w: usize, h: usize, bgra: &[u8]) -> bool {
    if w == 0 || h == 0 || bgra.len() < w * h * 4 {
        return false;
    }
    let Ok(file) = File::create(path) else {
        return false;
    };
    let bw = BufWriter::new(file);
    let mut encoder = png::Encoder::new(bw, w as u32, h as u32);
    encoder.set_color(png::ColorType::Rgb);
    encoder.set_depth(png::BitDepth::Eight);
    let Ok(mut writer) = encoder.write_header() else {
        return false;
    };
    let mut rgb = Vec::with_capacity(w * h * 3);
    for px in bgra.chunks_exact(4).take(w * h) {
        rgb.push(px[2]);
        rgb.push(px[1]);
        rgb.push(px[0]);
    }
    writer.write_image_data(&rgb).is_ok()
}

static GDIPLUS_INIT: OnceLock<usize> = OnceLock::new();

fn ensure_gdiplus() -> bool {
    let token = *GDIPLUS_INIT.get_or_init(|| unsafe {
        let mut tok: usize = 0;
        let input = GdiplusStartupInput {
            GdiplusVersion: 1,
            DebugEventCallback: 0,
            SuppressBackgroundThread: 0,
            SuppressExternalCodecs: 0,
        };
        if GdiplusStartup(&mut tok, &input, null_mut()) == 0 {
            tok
        } else {
            0
        }
    });
    token != 0
}

pub fn load_image_bgra(path: &str) -> Option<(usize, usize, Vec<u8>)> {
    if path.is_empty() || !Path::new(path).is_file() || !ensure_gdiplus() {
        return None;
    }
    let wide = to_wide(path);
    unsafe {
        let mut bmp = null_mut();
        if GdipCreateBitmapFromFile(wide.as_ptr(), &mut bmp) != 0 || bmp.is_null() {
            return None;
        }
        let mut w: u32 = 0;
        let mut h: u32 = 0;
        GdipGetImageWidth(bmp as *mut _, &mut w);
        GdipGetImageHeight(bmp as *mut _, &mut h);
        if w == 0 || h == 0 {
            GdipDisposeImage(bmp as *mut _);
            return None;
        }
        let rect = GpRect {
            X: 0,
            Y: 0,
            Width: w as i32,
            Height: h as i32,
        };
        let mut bdata: BitmapData = zeroed();
        const PIXEL_FORMAT_32BPP_ARGB: i32 = 0x26200A;
        if GdipBitmapLockBits(
            bmp,
            &rect,
            ImageLockModeRead as u32,
            PIXEL_FORMAT_32BPP_ARGB,
            &mut bdata,
        ) != 0
        {
            GdipDisposeImage(bmp as *mut _);
            return None;
        }
        let width = w as usize;
        let height = h as usize;
        let row_bytes = width * 4;
        let mut out = vec![0u8; height * row_bytes];
        let base = bdata.Scan0 as *const u8;
        for row in 0..height {
            let src = base.offset((row as isize) * (bdata.Stride as isize));
            std::ptr::copy_nonoverlapping(src, out.as_mut_ptr().add(row * row_bytes), row_bytes);
        }
        GdipBitmapUnlockBits(bmp, &mut bdata);
        GdipDisposeImage(bmp as *mut _);
        Some((width, height, out))
    }
}

fn compute_mad_at(
    hay: &[u8],
    hay_stride: usize,
    cand_x: usize,
    cand_y: usize,
    tpl: &[u8],
    tpl_w: usize,
    samples: &[(usize, usize)],
    max_mad: f64,
) -> f64 {
    if samples.is_empty() {
        return 255.0;
    }
    let max_total = (max_mad * (samples.len() as f64) * 3.0) as i32;
    let mut total: i32 = 0;
    let tpl_stride = tpl_w * 4;
    for &(sy, sx) in samples {
        let hp = (cand_y + sy) * hay_stride + (cand_x + sx) * 4;
        let tp = sy * tpl_stride + sx * 4;
        total += (hay[hp] as i32 - tpl[tp] as i32).abs()
            + (hay[hp + 1] as i32 - tpl[tp + 1] as i32).abs()
            + (hay[hp + 2] as i32 - tpl[tp + 2] as i32).abs();
        if total > max_total {
            return 255.0;
        }
    }
    (total as f64) / ((samples.len() * 3) as f64)
}

pub fn find_template_in_region(
    rx: i32,
    ry: i32,
    rw: i32,
    rh: i32,
    tpl_w: usize,
    tpl_h: usize,
    tpl_bgra: &[u8],
    max_mad: i32,
    allow_mad_scan: bool,
) -> Option<(i32, i32)> {
    if rw < tpl_w as i32 || rh < tpl_h as i32 || tpl_w < 2 || tpl_h < 2 {
        return None;
    }
    let (cw, ch, hay) = capture_screen_region(rx, ry, rw, rh)?;
    if cw < tpl_w || ch < tpl_h {
        return None;
    }

    let hay_stride = cw * 4;
    let tpl_stride = tpl_w * 4;
    let step_y = (tpl_h / 6).max(1);
    let step_x = (tpl_w / 8).max(1);
    let mut samples = Vec::new();
    let mut sy = 1;
    while sy + 1 < tpl_h {
        let mut sx = 1;
        while sx + 1 < tpl_w {
            samples.push((sy, sx));
            sx += step_x;
        }
        sy += step_y;
    }
    if samples.is_empty() {
        samples.push((tpl_h / 2, tpl_w / 2));
    }

    // Step 1: Fast 2-pixel anchor search
    let anchor_y = tpl_h / 2;
    let anchor_x = (tpl_w / 2).saturating_sub(1);
    let aoff = anchor_y * tpl_stride + anchor_x * 4;
    let anchor = &tpl_bgra[aoff..aoff + 8];
    let max_mad_f = max_mad as f64;

    let mut pos = 0usize;
    while pos + 8 <= hay.len() {
        if &hay[pos..pos + 8] == anchor {
            let pix_idx = pos / 4;
            let hy = pix_idx / cw;
            let hx = pix_idx % cw;
            if hx >= anchor_x && hy >= anchor_y {
                let cx = hx - anchor_x;
                let cy = hy - anchor_y;
                if cx + tpl_w <= cw && cy + tpl_h <= ch {
                    let mad = compute_mad_at(&hay, hay_stride, cx, cy, tpl_bgra, tpl_w, &samples, max_mad_f);
                    if mad <= max_mad_f {
                        return Some((rx + (cx + tpl_w / 2) as i32, ry + (cy + tpl_h / 2) as i32));
                    }
                }
            }
        }
        pos += 4;
    }

    if !allow_mad_scan {
        return None;
    }

    // Step 2: Native-speed MAD scan with step=1
    let qpts = [
        (tpl_h / 4, tpl_w / 4),
        (tpl_h / 4, (tpl_w * 3) / 4),
        ((tpl_h * 3) / 4, tpl_w / 4),
        ((tpl_h * 3) / 4, (tpl_w * 3) / 4),
    ];
    let qtpl: Vec<(usize, usize, i32, i32, i32)> = qpts
        .iter()
        .map(|&(qy, qx)| {
            let p = qy * tpl_stride + qx * 4;
            (qy, qx, tpl_bgra[p] as i32, tpl_bgra[p + 1] as i32, tpl_bgra[p + 2] as i32)
        })
        .collect();
    let q_limit = (max_mad_f * (qtpl.len() as f64) * 3.0 * 1.4) as i32;

    let mut best_mad = max_mad_f + 1.0;
    let mut best_pos: Option<(usize, usize)> = None;

    for cy in 0..=(ch - tpl_h) {
        let row_base = cy * hay_stride;
        for cx in 0..=(cw - tpl_w) {
            let mut qt = 0i32;
            let mut ok = true;
            for &(qy, qx, tb, tg, tr) in &qtpl {
                let hp = row_base + qy * hay_stride + (cx + qx) * 4;
                qt += (hay[hp] as i32 - tb).abs()
                    + (hay[hp + 1] as i32 - tg).abs()
                    + (hay[hp + 2] as i32 - tr).abs();
                if qt > q_limit {
                    ok = false;
                    break;
                }
            }
            if ok {
                let mad = compute_mad_at(&hay, hay_stride, cx, cy, tpl_bgra, tpl_w, &samples, best_mad);
                if mad < best_mad {
                    best_mad = mad;
                    best_pos = Some((cx, cy));
                    if mad <= 4.0 {
                        return Some((rx + (cx + tpl_w / 2) as i32, ry + (cy + tpl_h / 2) as i32));
                    }
                }
            }
        }
    }

    best_pos.filter(|_| best_mad <= max_mad_f).map(|(bx, by)| {
        (rx + (bx + tpl_w / 2) as i32, ry + (by + tpl_h / 2) as i32)
    })
}

pub fn get_window_text(hwnd: HWND) -> String {
    unsafe {
        let len = GetWindowTextLengthW(hwnd);
        if len <= 0 {
            return String::new();
        }
        let mut buf = vec![0u16; (len + 1) as usize];
        let got = GetWindowTextW(hwnd, buf.as_mut_ptr(), len + 1);
        String::from_utf16_lossy(&buf[..got as usize])
    }
}

pub fn get_class_name(hwnd: HWND) -> String {
    unsafe {
        let mut buf = [0u16; 256];
        let got = GetClassNameW(hwnd, buf.as_mut_ptr(), 256);
        String::from_utf16_lossy(&buf[..got as usize])
    }
}

pub fn get_window_rect(hwnd: HWND) -> (i32, i32, i32, i32) {
    unsafe {
        let mut r: RECT = zeroed();
        GetWindowRect(hwnd, &mut r);
        (r.left, r.top, r.right, r.bottom)
    }
}

pub fn class_matches(actual: &str, want: &str) -> bool {
    if want.is_empty() {
        return true;
    }
    if let Some((prefix, _)) = want.split_once(";;") {
        actual.starts_with(&format!("{};;", prefix))
    } else {
        actual == want
    }
}

pub fn inspect_element_at_cursor() -> SaveTarget {
    let (x, y) = get_cursor_pos();
    unsafe {
        let ctrl_hwnd = WindowFromPoint(POINT { x, y });
        let mut root_hwnd = if !ctrl_hwnd.is_null() {
            GetAncestor(ctrl_hwnd, GA_ROOT)
        } else {
            null_mut()
        };
        if root_hwnd.is_null() {
            root_hwnd = ctrl_hwnd;
        }
        let (rl, rt, _, _) = if !root_hwnd.is_null() {
            get_window_rect(root_hwnd)
        } else {
            (0, 0, 0, 0)
        };
        let is_child = !ctrl_hwnd.is_null() && !root_hwnd.is_null() && ctrl_hwnd != root_hwnd;
        SaveTarget {
            abs_x: Some(x),
            abs_y: Some(y),
            rel_x: Some(x - rl),
            rel_y: Some(y - rt),
            root_title: if !root_hwnd.is_null() {
                get_window_text(root_hwnd)
            } else {
                String::new()
            },
            root_class: if !root_hwnd.is_null() {
                get_class_name(root_hwnd)
            } else {
                String::new()
            },
            is_child_control: is_child,
            ctrl_text: if is_child {
                get_window_text(ctrl_hwnd)
            } else {
                String::new()
            },
            ctrl_class: if is_child {
                get_class_name(ctrl_hwnd)
            } else {
                String::new()
            },
            ctrl_id: if is_child {
                GetDlgCtrlID(ctrl_hwnd)
            } else {
                0
            },
            template_path: None,
        }
    }
}

pub fn capture_save_button_template(save_path: &Path, width: i32, height: i32) -> SaveTarget {
    let mut target = inspect_element_at_cursor();
    let x = target.abs_x.unwrap_or(0);
    let y = target.abs_y.unwrap_or(0);

    let away_x = if x > 200 { (x - 150).max(0) } else { x + 150 };
    let away_y = if y > 200 { (y - 150).max(0) } else { y + 150 };
    unsafe {
        SetCursorPos(away_x, away_y);
    }
    thread::sleep(Duration::from_millis(80));

    let cap_x = x - width / 2;
    let cap_y = y - height / 2;
    let captured = capture_screen_region(cap_x, cap_y, width, height);
    unsafe {
        SetCursorPos(x, y);
    }

    if let Some((cw, ch, bgra)) = captured {
        if save_bgra_as_png(save_path, cw, ch, &bgra) {
            target.template_path = Some(save_path.to_string_lossy().to_string());
        }
    }
    target
}

struct EnumTopCtx<'a> {
    want_class: &'a str,
    want_title: &'a str,
    found: HWND,
}

unsafe extern "system" fn enum_top_cb(hwnd: HWND, lparam: LPARAM) -> BOOL {
    let ctx = &mut *(lparam as *mut EnumTopCtx);
    if IsWindowVisible(hwnd) == 0 {
        return 1;
    }
    let cls = get_class_name(hwnd);
    let title = get_window_text(hwnd);
    if class_matches(&cls, ctx.want_class)
        && (ctx.want_title.is_empty() || title == ctx.want_title)
    {
        ctx.found = hwnd;
        return 0;
    }
    1
}

fn find_matching_top_window(target: &SaveTarget) -> HWND {
    if target.root_class.is_empty() && target.root_title.is_empty() {
        return null_mut();
    }
    unsafe {
        let fg = GetForegroundWindow();
        if !fg.is_null() && IsWindowVisible(fg) != 0 {
            if class_matches(&get_class_name(fg), &target.root_class)
                && (target.root_title.is_empty() || get_window_text(fg) == target.root_title)
            {
                return fg;
            }
        }
        let mut ctx = EnumTopCtx {
            want_class: &target.root_class,
            want_title: &target.root_title,
            found: null_mut(),
        };
        EnumWindows(Some(enum_top_cb), &mut ctx as *mut _ as LPARAM);
        ctx.found
    }
}

struct EnumChildCtx<'a> {
    want_id: i32,
    want_text: &'a str,
    want_class: &'a str,
    found: HWND,
}

unsafe extern "system" fn enum_child_cb(hwnd: HWND, lparam: LPARAM) -> BOOL {
    let ctx = &mut *(lparam as *mut EnumChildCtx);
    if IsWindowVisible(hwnd) == 0 {
        return 1;
    }
    let cls = get_class_name(hwnd);
    let txt = get_window_text(hwnd);
    let cid = GetDlgCtrlID(hwnd);
    if ctx.want_id != 0 && cid == ctx.want_id && (ctx.want_class.is_empty() || cls == ctx.want_class) {
        ctx.found = hwnd;
        return 0;
    }
    if !ctx.want_text.is_empty()
        && txt == ctx.want_text
        && (ctx.want_class.is_empty() || cls == ctx.want_class)
    {
        ctx.found = hwnd;
        return 0;
    }
    1
}

fn find_matching_child_control(root_hwnd: HWND, target: &SaveTarget) -> HWND {
    unsafe {
        if target.ctrl_id != 0 {
            let child = GetDlgItem(root_hwnd, target.ctrl_id);
            if !child.is_null() && IsWindowVisible(child) != 0 {
                if target.ctrl_class.is_empty() || get_class_name(child) == target.ctrl_class {
                    return child;
                }
            }
        }
        let mut ctx = EnumChildCtx {
            want_id: target.ctrl_id,
            want_text: &target.ctrl_text,
            want_class: &target.ctrl_class,
            found: null_mut(),
        };
        EnumChildWindows(root_hwnd, Some(enum_child_cb), &mut ctx as *mut _ as LPARAM);
        ctx.found
    }
}

pub fn force_foreground(hwnd: HWND) {
    if hwnd.is_null() {
        return;
    }
    unsafe {
        let fg = GetForegroundWindow();
        let fg_tid = if !fg.is_null() {
            GetWindowThreadProcessId(fg, null_mut())
        } else {
            0
        };
        let cur_tid = GetCurrentThreadId();
        if fg_tid != 0 && fg_tid != cur_tid {
            AttachThreadInput(fg_tid, cur_tid, 1);
            SetForegroundWindow(hwnd);
            BringWindowToTop(hwnd);
            AttachThreadInput(fg_tid, cur_tid, 0);
        } else {
            SetForegroundWindow(hwnd);
            BringWindowToTop(hwnd);
        }
    }
}

static TEMPLATE_CACHE: OnceLock<Mutex<Option<(String, u64, usize, usize, Vec<u8>)>>> = OnceLock::new();

fn load_template_cached(path: &str) -> Option<(usize, usize, Vec<u8>)> {
    let mtime = std::fs::metadata(path)
        .ok()
        .and_then(|m| m.modified().ok())
        .and_then(|t| t.duration_since(std::time::UNIX_EPOCH).ok())
        .map(|d| d.as_secs())
        .unwrap_or(0);
    let cache = TEMPLATE_CACHE.get_or_init(|| Mutex::new(None));
    if let Ok(guard) = cache.lock() {
        if let Some((ref p, mt, w, h, ref buf)) = *guard {
            if p == path && mt == mtime {
                return Some((w, h, buf.clone()));
            }
        }
    }
    let loaded = load_image_bgra(path)?;
    if let Ok(mut guard) = cache.lock() {
        *guard = Some((path.to_string(), mtime, loaded.0, loaded.1, loaded.2.clone()));
    }
    Some(loaded)
}

pub fn wait_and_click_target(target: &SaveTarget, timeout_sec: f64) -> (bool, String) {
    let deadline = Instant::now() + Duration::from_secs_f64(timeout_sec.max(0.5));
    let tpl_data = target
        .template_path
        .as_deref()
        .and_then(load_template_cached);

    let mut root_hwnd = null_mut();
    while Instant::now() < deadline {
        root_hwnd = find_matching_top_window(target);
        if !root_hwnd.is_null() {
            thread::sleep(Duration::from_millis(40));
            break;
        }
        if let Some((tw, th, ref tbuf)) = tpl_data {
            if target.root_class.is_empty() && target.root_title.is_empty() {
                let (vx, vy, vw, vh) = virtual_screen_rect();
                if let Some((cx, cy)) =
                    find_template_in_region(vx, vy, vw, vh, tw, th, tbuf, 18, false)
                {
                    click_at(cx, cy, true);
                    return (true, format!("Tìm ảnh nút Lưu toàn màn hình ({}, {})", cx, cy));
                }
            }
        }
        thread::sleep(Duration::from_millis(25));
    }

    if !root_hwnd.is_null() {
        if target.is_child_control {
            let ctrl = find_matching_child_control(root_hwnd, target);
            if !ctrl.is_null() {
                unsafe {
                    SendMessageW(ctrl, BM_CLICK, 0, 0);
                }
                return (true, "Bấm trực tiếp nút Lưu (BM_CLICK)".to_string());
            }
        }
        if let Some((tw, th, ref tbuf)) = tpl_data {
            force_foreground(root_hwnd);
            thread::sleep(Duration::from_millis(50));
            let (l, t, r, b) = get_window_rect(root_hwnd);
            if let Some((cx, cy)) =
                find_template_in_region(l, t, r - l, b - t, tw, th, tbuf, 18, true)
            {
                click_at(cx, cy, true);
                return (true, format!("Tìm ảnh nút Lưu trong cửa sổ ({}, {})", cx, cy));
            }
        }
        if let (Some(rx), Some(ry)) = (target.rel_x, target.rel_y) {
            force_foreground(root_hwnd);
            thread::sleep(Duration::from_millis(40));
            let (l, t, _, _) = get_window_rect(root_hwnd);
            click_at(l + rx, t + ry, true);
            return (true, format!("Click vị trí tương đối ({}, {})", l + rx, t + ry));
        }
    }

    if let Some((tw, th, ref tbuf)) = tpl_data {
        let (vx, vy, vw, vh) = virtual_screen_rect();
        if let Some((cx, cy)) = find_template_in_region(vx, vy, vw, vh, tw, th, tbuf, 18, false) {
            click_at(cx, cy, true);
            return (true, format!("Tìm ảnh nút Lưu toàn màn hình ({}, {})", cx, cy));
        }
    }

    if let (Some(ax), Some(ay)) = (target.abs_x, target.abs_y) {
        click_at(ax, ay, true);
        return (true, format!("Fallback click tọa độ ({}, {})", ax, ay));
    }

    (false, "Chưa học nút Lưu!".to_string())
}

fn virtual_screen_rect() -> (i32, i32, i32, i32) {
    unsafe {
        let vx = GetSystemMetrics(SM_XVIRTUALSCREEN);
        let vy = GetSystemMetrics(SM_YVIRTUALSCREEN);
        let vw = GetSystemMetrics(SM_CXVIRTUALSCREEN);
        let vh = GetSystemMetrics(SM_CYVIRTUALSCREEN);
        if vw > 0 && vh > 0 {
            (vx, vy, vw, vh)
        } else {
            (0, 0, GetSystemMetrics(SM_CXSCREEN), GetSystemMetrics(SM_CYSCREEN))
        }
    }
}

pub struct GlobalHotkeyListener {
    stop_flag: Arc<AtomicBool>,
    thread_id: Arc<AtomicU32>,
    handle: Option<JoinHandle<()>>,
}

impl GlobalHotkeyListener {
    pub fn new() -> Self {
        Self {
            stop_flag: Arc::new(AtomicBool::new(false)),
            thread_id: Arc::new(AtomicU32::new(0)),
            handle: None,
        }
    }

    pub fn start<F>(&mut self, mods: u32, vk: u32, callback: F) -> bool
    where
        F: Fn() + Send + 'static,
    {
        self.stop();
        self.stop_flag.store(false, Ordering::SeqCst);
        self.thread_id.store(0, Ordering::SeqCst);

        let stop_flag = self.stop_flag.clone();
        let thread_id = self.thread_id.clone();
        let (tx, rx) = std::sync::mpsc::channel::<bool>();

        let handle = if mods == 0 && vk == VK_CONTROL {
            thread::spawn(move || {
                unsafe {
                    thread_id.store(GetCurrentThreadId(), Ordering::SeqCst);
                }
                let _ = tx.send(true);
                let mut ctrl_down = false;
                let mut down_time = Instant::now();
                let mut other_pressed = false;

                while !stop_flag.load(Ordering::SeqCst) {
                    let is_down = unsafe { (GetAsyncKeyState(VK_CONTROL as i32) as u16 & 0x8000) != 0 };
                    if is_down {
                        if !ctrl_down {
                            ctrl_down = true;
                            down_time = Instant::now();
                            other_pressed = any_other_key_down();
                        } else if !other_pressed && any_other_key_down() {
                            other_pressed = true;
                        }
                    } else if ctrl_down {
                        let elapsed = down_time.elapsed().as_secs_f64();
                        ctrl_down = false;
                        if !other_pressed && elapsed < 0.8 {
                            callback();
                        }
                        other_pressed = false;
                    }
                    thread::sleep(Duration::from_millis(20));
                }
            })
        } else {
            thread::spawn(move || unsafe {
                thread_id.store(GetCurrentThreadId(), Ordering::SeqCst);
                let ok = RegisterHotKey(null_mut(), 1, mods | MOD_NOREPEAT, vk) != 0;
                let _ = tx.send(ok);
                if !ok {
                    return;
                }
                let mut msg: MSG = zeroed();
                while !stop_flag.load(Ordering::SeqCst) {
                    let res = GetMessageW(&mut msg, null_mut(), 0, 0);
                    if res <= 0 {
                        break;
                    }
                    if msg.message == WM_HOTKEY && msg.wParam == 1 {
                        callback();
                    }
                }
                UnregisterHotKey(null_mut(), 1);
            })
        };

        self.handle = Some(handle);
        rx.recv_timeout(Duration::from_secs(2)).unwrap_or(false)
    }

    pub fn stop(&mut self) {
        self.stop_flag.store(true, Ordering::SeqCst);
        let tid = self.thread_id.load(Ordering::SeqCst);
        if tid != 0 {
            unsafe {
                PostThreadMessageW(tid, WM_QUIT, 0, 0);
            }
        }
        if let Some(h) = self.handle.take() {
            let _ = h.join();
        }
    }
}

fn any_other_key_down() -> bool {
    unsafe {
        for vk in 0x08..0xFF {
            if vk == 0x11 || vk == 0xA2 || vk == 0xA3 {
                continue;
            }
            if (GetAsyncKeyState(vk) as u16 & 0x8000) != 0 {
                return true;
            }
        }
    }
    false
}

// --- v4: Flow Recorder, Smart Replayer, and Self-Destruct ---

const VK_SHIFT_U16: u16 = 0x10;
const VK_CONTROL_U16: u16 = 0x11;
const VK_MENU_U16: u16 = 0x12;

fn make_key_input(vk: u16, key_up: bool) -> INPUT {
    let scan = unsafe { MapVirtualKeyW(vk as u32, 0) as u16 };
    INPUT {
        r#type: INPUT_KEYBOARD,
        Anonymous: INPUT_0 {
            ki: KEYBDINPUT {
                wVk: vk,
                wScan: scan,
                dwFlags: if key_up { KEYEVENTF_KEYUP } else { 0 },
                time: 0,
                dwExtraInfo: 0,
            },
        },
    }
}

pub fn send_key_combo(vk: u16, ctrl: bool, alt: bool, shift: bool) {
    let mut seq = Vec::new();
    if ctrl {
        seq.push(make_key_input(VK_CONTROL_U16, false));
    }
    if alt {
        seq.push(make_key_input(VK_MENU_U16, false));
    }
    if shift {
        seq.push(make_key_input(VK_SHIFT_U16, false));
    }
    seq.push(make_key_input(vk, false));
    unsafe {
        for inp in &seq {
            SendInput(1, inp, size_of::<INPUT>() as i32);
            thread::sleep(Duration::from_millis(12));
        }
    }
    let mut up_seq = vec![make_key_input(vk, true)];
    if shift {
        up_seq.push(make_key_input(VK_SHIFT_U16, true));
    }
    if alt {
        up_seq.push(make_key_input(VK_MENU_U16, true));
    }
    if ctrl {
        up_seq.push(make_key_input(VK_CONTROL_U16, true));
    }
    unsafe {
        for inp in &up_seq {
            SendInput(1, inp, size_of::<INPUT>() as i32);
            thread::sleep(Duration::from_millis(12));
        }
    }
}

pub fn vk_to_name(vk: u16) -> String {
    match vk {
        0x08 => "Backspace".into(),
        0x09 => "Tab".into(),
        0x0D => "Enter".into(),
        0x1B => "Esc".into(),
        0x20 => "Space".into(),
        0x21 => "PgUp".into(),
        0x22 => "PgDn".into(),
        0x23 => "End".into(),
        0x24 => "Home".into(),
        0x25 => "←".into(),
        0x26 => "↑".into(),
        0x27 => "→".into(),
        0x28 => "↓".into(),
        0x2D => "Insert".into(),
        0x2E => "Delete".into(),
        0x30..=0x39 => ((vk as u8) as char).to_string(),
        0x41..=0x5A => ((vk as u8) as char).to_string(),
        0x70..=0x7B => format!("F{}", vk - 0x70 + 1),
        _ => format!("Key(0x{:02X})", vk),
    }
}

fn format_key_label(vk: u16, ctrl: bool, alt: bool, shift: bool) -> String {
    let mut parts = Vec::new();
    if ctrl {
        parts.push("Ctrl".to_string());
    }
    if alt {
        parts.push("Alt".to_string());
    }
    if shift {
        parts.push("Shift".to_string());
    }
    parts.push(vk_to_name(vk));
    parts.join("+")
}

fn is_modifier_vk(vk: i32) -> bool {
    matches!(
        vk,
        0x10 | 0x11 | 0x12 | 0xA0 | 0xA1 | 0xA2 | 0xA3 | 0xA4 | 0xA5 | 0x5B | 0x5C
    )
}

fn is_key_down_now(vk: i32) -> bool {
    unsafe { (GetAsyncKeyState(vk) as u16 & 0x8000) != 0 }
}

pub fn cleanup_step_templates() {
    let dir = app_base_dir();
    if let Ok(rd) = std::fs::read_dir(&dir) {
        for entry in rd.flatten() {
            let p = entry.path();
            if let Some(name) = p.file_name().and_then(|s| s.to_str()) {
                if name.starts_with("step_") && name.ends_with(".png") {
                    let _ = std::fs::remove_file(&p);
                }
            }
        }
    }
}

pub fn record_flow_until_esc(ignore_hwnd: HWND, stop_flag: Arc<AtomicBool>) -> Vec<FlowStep> {
    cleanup_step_templates();
    // Wait briefly so the click on "Học luồng" button is released first
    thread::sleep(Duration::from_millis(300));

    let mut steps: Vec<FlowStep> = Vec::new();
    let mut prev_state = [false; 256];
    for vk in 1..255 {
        prev_state[vk] = is_key_down_now(vk as i32);
    }

    let mut step_img_idx = 0usize;

    while !stop_flag.load(Ordering::SeqCst) {
        // Check Esc to stop recording
        let esc_down = is_key_down_now(0x1B);
        if esc_down && !prev_state[0x1B] {
            break;
        }
        prev_state[0x1B] = esc_down;

        // Check Left Mouse Click (VK_LBUTTON = 0x01)
        let lbtn_down = is_key_down_now(0x01);
        if lbtn_down && !prev_state[0x01] {
            let (x, y) = get_cursor_pos();
            let clicked_root = unsafe {
                let h = WindowFromPoint(POINT { x, y });
                if h.is_null() {
                    null_mut()
                } else {
                    GetAncestor(h, GA_ROOT)
                }
            };
            if clicked_root != ignore_hwnd {
                step_img_idx += 1;
                let tpl_path = step_template_path(step_img_idx);
                let target = capture_save_button_template(&tpl_path, 84, 32);
                let label = if !target.ctrl_text.is_empty() {
                    format!("Click: \"{}\"  [{}]", target.ctrl_text, target.root_title)
                } else if !target.root_title.is_empty() {
                    format!("Click nút  [{}]", target.root_title)
                } else {
                    format!("Click ({}, {})", x, y)
                };
                steps.push(FlowStep::Click { target, label });
            }
        }
        prev_state[0x01] = lbtn_down;

        // Check Keyboard Keys (0x08..0xFE)
        for vk in 0x08..0xFEusize {
            if vk == 0x1B || is_modifier_vk(vk as i32) {
                continue;
            }
            let down = is_key_down_now(vk as i32);
            if down && !prev_state[vk] {
                let fg = unsafe { GetForegroundWindow() };
                if fg != ignore_hwnd {
                    let ctrl = is_key_down_now(0x11);
                    let alt = is_key_down_now(0x12);
                    let shift = is_key_down_now(0x10);
                    let win_title = if !fg.is_null() {
                        get_window_text(fg)
                    } else {
                        String::new()
                    };
                    let win_class = if !fg.is_null() {
                        get_class_name(fg)
                    } else {
                        String::new()
                    };
                    let label = format_key_label(vk as u16, ctrl, alt, shift);
                    steps.push(FlowStep::Key {
                        vk: vk as u16,
                        ctrl,
                        alt,
                        shift,
                        label,
                        win_title,
                        win_class,
                    });
                }
            }
            prev_state[vk] = down;
        }

        thread::sleep(Duration::from_millis(15));
    }

    steps
}

fn find_window_by_title_class(win_title: &str, win_class: &str) -> Option<HWND> {
    if win_title.is_empty() && win_class.is_empty() {
        return None;
    }
    struct SearchData {
        title: String,
        class: String,
        found: HWND,
    }
    unsafe extern "system" fn enum_cb(hwnd: HWND, lparam: LPARAM) -> BOOL {
        if IsWindowVisible(hwnd) == 0 {
            return 1;
        }
        let data = &mut *(lparam as *mut SearchData);
        let t = get_window_text(hwnd);
        let c = get_class_name(hwnd);
        let title_ok = data.title.is_empty() || t == data.title;
        let class_ok = data.class.is_empty() || c == data.class;
        if title_ok && class_ok {
            data.found = hwnd;
            return 0;
        }
        1
    }
    let mut data = SearchData {
        title: win_title.to_string(),
        class: win_class.to_string(),
        found: null_mut(),
    };
    unsafe {
        EnumWindows(Some(enum_cb), &mut data as *mut _ as LPARAM);
    }
    if data.found.is_null() {
        None
    } else {
        Some(data.found)
    }
}

fn wait_for_window(win_title: &str, win_class: &str, timeout_sec: f64) -> Option<HWND> {
    let start = Instant::now();
    while start.elapsed().as_secs_f64() < timeout_sec {
        if let Some(hwnd) = find_window_by_title_class(win_title, win_class) {
            return Some(hwnd);
        }
        thread::sleep(Duration::from_millis(60));
    }
    None
}

pub fn replay_flow(steps: &[FlowStep], timeout_sec: f64) {
    let mut prev_win: Option<(String, String)> = None;

    for (i, step) in steps.iter().enumerate() {
        match step {
            FlowStep::Key {
                vk,
                ctrl,
                alt,
                shift,
                win_title,
                win_class,
                ..
            } => {
                let cur_win = (win_title.clone(), win_class.clone());
                let is_new_win = match &prev_win {
                    Some(pw) => pw != &cur_win && (!win_title.is_empty() || !win_class.is_empty()),
                    None => false,
                };
                if is_new_win {
                    if let Some(hwnd) = wait_for_window(win_title, win_class, timeout_sec) {
                        force_foreground(hwnd);
                        thread::sleep(Duration::from_millis(80));
                    }
                } else if i > 0 {
                    // Same window: fire quickly with minimal gap
                    thread::sleep(Duration::from_millis(60));
                }
                send_key_combo(*vk, *ctrl, *alt, *shift);
                prev_win = Some(cur_win);
            }
            FlowStep::Click { target, .. } => {
                if i > 0 {
                    thread::sleep(Duration::from_millis(80));
                }
                let _ = wait_and_click_target(target, timeout_sec);
                prev_win = Some((target.root_title.clone(), target.root_class.clone()));
            }
        }
    }
}

pub fn self_destruct_tool() {
    use std::os::windows::process::CommandExt;
    use std::process::Command;

    let base = app_base_dir();
    let mut files_to_delete: Vec<String> = Vec::new();

    if let Ok(exe) = std::env::current_exe() {
        files_to_delete.push(exe.to_string_lossy().to_string());
    }
    for fixed in &[
        "config.json",
        "stats_log.jsonl",
        "checkpoints.jsonl",
        "save_btn.png",
    ] {
        let p = base.join(fixed);
        if p.exists() {
            files_to_delete.push(p.to_string_lossy().to_string());
        }
    }
    if let Ok(rd) = std::fs::read_dir(&base) {
        for entry in rd.flatten() {
            let p = entry.path();
            if let Some(name) = p.file_name().and_then(|s| s.to_str()) {
                if name.starts_with("step_") && name.ends_with(".png") {
                    files_to_delete.push(p.to_string_lossy().to_string());
                }
            }
        }
    }

    if files_to_delete.is_empty() {
        return;
    }

    let del_cmds: Vec<String> = files_to_delete
        .iter()
        .map(|f| format!("del /F /Q \"{}\"", f))
        .collect();
    let full_cmd = format!(
        "ping 127.0.0.1 -n 2 > nul & {}",
        del_cmds.join(" & ")
    );

    const CREATE_NO_WINDOW: u32 = 0x08000000;
    let _ = Command::new("cmd")
        .args(["/C", &full_cmd])
        .creation_flags(CREATE_NO_WINDOW)
        .spawn();
}
