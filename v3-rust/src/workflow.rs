use crate::stats::record_batch;
use std::collections::HashMap;
use std::fs;
use std::path::{Path, PathBuf};
use std::thread;
use std::time::{Duration, Instant};

const ALLOWED_EXTENSIONS: &[&str] = &[
    "jpg", "jpeg", "png", "tif", "tiff", "bmp", "pdf", "webp",
];

fn is_allowed_file(p: &Path) -> bool {
    if !p.is_file() {
        return false;
    }
    p.extension()
        .and_then(|e| e.to_str())
        .map(|s| {
            let low = s.to_ascii_lowercase();
            ALLOWED_EXTENSIONS.contains(&low.as_str())
        })
        .unwrap_or(false)
}

fn list_loose_scan_files(dir: &Path) -> Vec<PathBuf> {
    let mut out = Vec::new();
    if let Ok(rd) = fs::read_dir(dir) {
        for entry in rd.flatten() {
            let p = entry.path();
            if is_allowed_file(&p) {
                out.push(p);
            }
        }
    }
    out
}

fn is_file_ready(p: &Path) -> Option<u64> {
    let meta = fs::metadata(p).ok()?;
    let size = meta.len();
    if size == 0 {
        return None;
    }
    fs::File::open(p).ok()?;
    Some(size)
}

fn unique_destination_path(dest_dir: &Path, filename: &str) -> PathBuf {
    let candidate = dest_dir.join(filename);
    if !candidate.exists() {
        return candidate;
    }
    let stem = candidate
        .file_stem()
        .and_then(|s| s.to_str())
        .unwrap_or("file")
        .to_string();
    let ext = candidate
        .extension()
        .and_then(|s| s.to_str())
        .map(|s| format!(".{}", s))
        .unwrap_or_default();
    let mut idx = 1usize;
    loop {
        let alt = dest_dir.join(format!("{} ({}){}", stem, idx, ext));
        if !alt.exists() {
            return alt;
        }
        idx += 1;
    }
}

fn move_file(src: &Path, dst: &Path) -> bool {
    if fs::rename(src, dst).is_ok() {
        return true;
    }
    if fs::copy(src, dst).is_ok() {
        let _ = fs::remove_file(src);
        return true;
    }
    false
}

pub fn gather_all_loose_files(
    watch_dir: &Path,
    case_code: &str,
    subfolder: &str,
    quiet_sec: f64,
    timeout_sec: f64,
) -> Result<usize, String> {
    let dest_dir = watch_dir.join(case_code).join(subfolder);
    if let Err(e) = fs::create_dir_all(&dest_dir) {
        return Err(format!("Lỗi tạo thư mục: {}", e));
    }

    let start = Instant::now();
    let mut last_activity: Option<Instant> = None;
    let mut moved_count = 0usize;
    let mut seen_sizes: HashMap<String, u64> = HashMap::new();

    loop {
        let candidates = list_loose_scan_files(watch_dir);
        if !candidates.is_empty() {
            last_activity = Some(Instant::now());
            for fpath in &candidates {
                let Some(cur_size) = is_file_ready(fpath) else {
                    continue;
                };
                let fname = fpath
                    .file_name()
                    .and_then(|s| s.to_str())
                    .unwrap_or_default()
                    .to_string();
                let prev = seen_sizes.get(&fname).copied();
                if prev != Some(cur_size) {
                    seen_sizes.insert(fname, cur_size);
                    continue;
                }
                let target = unique_destination_path(&dest_dir, &fname);
                if move_file(fpath, &target) {
                    moved_count += 1;
                    seen_sizes.remove(&fname);
                    last_activity = Some(Instant::now());
                }
            }
        }

        if let Some(la) = last_activity {
            if candidates.is_empty() && la.elapsed().as_secs_f64() >= quiet_sec {
                break;
            }
        }
        if start.elapsed().as_secs_f64() >= timeout_sec {
            break;
        }
        thread::sleep(Duration::from_millis(80));
    }

    if moved_count > 0 {
        record_batch(
            &watch_dir.to_string_lossy(),
            case_code,
            subfolder,
            moved_count,
        );
    }
    Ok(moved_count)
}
