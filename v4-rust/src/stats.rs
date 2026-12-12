use crate::config::{app_base_dir, DEFAULT_PRICE_PER_CASE};
use serde::{Deserialize, Serialize};
use std::collections::{BTreeMap, HashSet};
use std::fs::{self, OpenOptions};
use std::io::{BufRead, BufReader, Write};
use std::path::{Path, PathBuf};
use std::time::{SystemTime, UNIX_EPOCH};
use windows_sys::Win32::Foundation::SYSTEMTIME;
use windows_sys::Win32::System::SystemInformation::GetLocalTime;

pub const BREAK_THRESHOLD_SEC: f64 = 20.0 * 60.0;

pub fn local_date_string() -> String {
    unsafe {
        let mut st: SYSTEMTIME = std::mem::zeroed();
        GetLocalTime(&mut st);
        format!("{:04}-{:02}-{:02}", st.wYear, st.wMonth, st.wDay)
    }
}

pub fn local_hm_string() -> String {
    unsafe {
        let mut st: SYSTEMTIME = std::mem::zeroed();
        GetLocalTime(&mut st);
        format!("{:02}:{:02}", st.wHour, st.wMinute)
    }
}

pub fn now_unix() -> f64 {
    SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map(|d| d.as_secs_f64())
        .unwrap_or(0.0)
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct StatsEntry {
    pub ts: f64,
    pub date: String,
    #[serde(default)]
    pub hm: String,
    pub watch_dir: String,
    pub case_code: String,
    pub subfolder: String,
    pub files: usize,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct CheckpointEntry {
    pub ts: f64,
    pub date: String,
    pub hm: String,
    pub kind: String, // "start" | "checkpoint"
    pub cases: usize,
    pub files: usize,
    pub delta_cases: usize,
    pub delta_minutes: f64,
    pub delta_cph: f64,
}

#[derive(Debug, Clone, Default)]
pub struct DaySummary {
    pub date: String,
    pub cases: usize,
    pub subfolders: usize,
    pub batches: usize,
    pub files: usize,
    pub earnings: i64,
    pub active_minutes: f64,
    pub cases_per_hour: f64,
    pub files_per_hour: f64,
    pub minutes_per_case: f64,
    pub files_per_case: f64,
    pub subs_per_case: f64,
    pub sec_per_batch: f64,
    pub vnd_per_hour: f64,
    pub est_8h_earnings: f64,
    pub first_hm: String,
    pub last_hm: String,
}

#[derive(Debug, Clone, Default)]
pub struct DiskCounts {
    pub case_folders: usize,
    pub subfolders: usize,
    pub files: usize,
}

pub fn log_path() -> PathBuf {
    app_base_dir().join("stats_log.jsonl")
}

pub fn checkpoints_path() -> PathBuf {
    app_base_dir().join("checkpoints.jsonl")
}

pub fn record_batch(watch_dir: &str, case_code: &str, subfolder: &str, files: usize) {
    if files == 0 {
        return;
    }
    let now_ts = now_unix();
    let entry = StatsEntry {
        ts: (now_ts * 1000.0).round() / 1000.0,
        date: local_date_string(),
        hm: local_hm_string(),
        watch_dir: watch_dir.to_string(),
        case_code: case_code.to_string(),
        subfolder: subfolder.to_string(),
        files,
    };
    if let Ok(line) = serde_json::to_string(&entry) {
        if let Ok(mut f) = OpenOptions::new().create(true).append(true).open(log_path()) {
            let _ = writeln!(f, "{}", line);
        }
    }
}

pub fn load_entries(date_filter: Option<&str>) -> Vec<StatsEntry> {
    let path = log_path();
    let Ok(file) = fs::File::open(path) else {
        return Vec::new();
    };
    let reader = BufReader::new(file);
    let mut out = Vec::new();
    for line in reader.lines().map_while(Result::ok) {
        let trimmed = line.trim();
        if trimmed.is_empty() {
            continue;
        }
        if let Ok(e) = serde_json::from_str::<StatsEntry>(trimmed) {
            if let Some(df) = date_filter {
                if e.date != df {
                    continue;
                }
            }
            out.push(e);
        }
    }
    out
}

pub fn load_checkpoints(date_filter: Option<&str>) -> Vec<CheckpointEntry> {
    let path = checkpoints_path();
    let Ok(file) = fs::File::open(path) else {
        return Vec::new();
    };
    let reader = BufReader::new(file);
    let mut out = Vec::new();
    for line in reader.lines().map_while(Result::ok) {
        let trimmed = line.trim();
        if trimmed.is_empty() {
            continue;
        }
        if let Ok(c) = serde_json::from_str::<CheckpointEntry>(trimmed) {
            if let Some(df) = date_filter {
                if c.date != df {
                    continue;
                }
            }
            out.push(c);
        }
    }
    out
}

pub fn add_checkpoint(kind: &str) -> CheckpointEntry {
    let today = local_date_string();
    let hm = local_hm_string();
    let now = now_unix();
    let today_entries = load_entries(Some(&today));
    let today_sum = summarize_entries(&today_entries, DEFAULT_PRICE_PER_CASE, today.clone(), None);
    let prev_cps = load_checkpoints(Some(&today));

    let (delta_cases, delta_minutes, delta_cph) = if kind == "checkpoint" {
        if let Some(last) = prev_cps.last() {
            let dc = today_sum.cases.saturating_sub(last.cases);
            let dm = ((now - last.ts).max(0.0)) / 60.0;
            let cph = if dm > 0.1 { dc as f64 / (dm / 60.0) } else { 0.0 };
            (dc, dm, cph)
        } else {
            let dm = today_sum.active_minutes;
            let cph = if dm > 0.1 { today_sum.cases as f64 / (dm / 60.0) } else { 0.0 };
            (today_sum.cases, dm, cph)
        }
    } else {
        (0, 0.0, 0.0)
    };

    let cp = CheckpointEntry {
        ts: (now * 1000.0).round() / 1000.0,
        date: today,
        hm,
        kind: kind.to_string(),
        cases: today_sum.cases,
        files: today_sum.files,
        delta_cases,
        delta_minutes,
        delta_cph,
    };
    if let Ok(line) = serde_json::to_string(&cp) {
        if let Ok(mut f) = OpenOptions::new().create(true).append(true).open(checkpoints_path()) {
            let _ = writeln!(f, "{}", line);
        }
    }
    cp
}

pub fn reset_today() {
    let today = local_date_string();
    // Filter out today's entries from stats_log.jsonl
    let kept_entries: Vec<StatsEntry> = load_entries(None)
        .into_iter()
        .filter(|e| e.date != today)
        .collect();
    if let Ok(mut f) = fs::File::create(log_path()) {
        for e in kept_entries {
            if let Ok(line) = serde_json::to_string(&e) {
                let _ = writeln!(f, "{}", line);
            }
        }
    }
    // Filter out today's checkpoints
    let kept_cps: Vec<CheckpointEntry> = load_checkpoints(None)
        .into_iter()
        .filter(|c| c.date != today)
        .collect();
    if let Ok(mut f) = fs::File::create(checkpoints_path()) {
        for c in kept_cps {
            if let Ok(line) = serde_json::to_string(&c) {
                let _ = writeln!(f, "{}", line);
            }
        }
    }
}

fn compute_active_seconds(ts: &mut [f64]) -> f64 {
    if ts.len() < 2 {
        return 0.0;
    }
    ts.sort_by(|a, b| a.partial_cmp(b).unwrap_or(std::cmp::Ordering::Equal));
    let mut active = 0.0;
    for w in ts.windows(2) {
        let delta = w[1] - w[0];
        if delta > 0.0 && delta <= BREAK_THRESHOLD_SEC {
            active += delta;
        }
    }
    active
}

pub fn summarize_entries(
    entries: &[StatsEntry],
    price_per_case: i64,
    date: String,
    session_start_ts: Option<f64>,
) -> DaySummary {
    let mut unique_cases = HashSet::new();
    let mut unique_subs = HashSet::new();
    let mut total_files = 0usize;
    let mut timestamps = Vec::with_capacity(entries.len() + 1);
    if let Some(st) = session_start_ts {
        timestamps.push(st);
    }

    let mut first_hm = "";
    let mut last_hm = "";
    for e in entries {
        let code = e.case_code.trim();
        let sub = e.subfolder.trim();
        if !code.is_empty() {
            unique_cases.insert(code);
        }
        if !sub.is_empty() {
            unique_subs.insert((code, sub));
        }
        total_files += e.files;
        timestamps.push(e.ts);
        if !e.hm.is_empty() {
            if first_hm.is_empty() {
                first_hm = &e.hm;
            }
            last_hm = &e.hm;
        }
    }

    let cases = unique_cases.len();
    let batches = entries.len();
    let subfolders = if unique_subs.is_empty() {
        batches
    } else {
        unique_subs.len()
    };
    let earnings = (cases as i64) * price_per_case;
    let active_sec = compute_active_seconds(&mut timestamps);
    let active_minutes = active_sec / 60.0;
    let active_hours = active_sec / 3600.0;

    let (cases_per_hour, files_per_hour, minutes_per_case, vnd_per_hour) =
        if active_hours > 0.0 && cases > 0 {
            (
                cases as f64 / active_hours,
                total_files as f64 / active_hours,
                active_minutes / cases as f64,
                earnings as f64 / active_hours,
            )
        } else {
            (0.0, 0.0, 0.0, 0.0)
        };

    let files_per_case = if cases > 0 { total_files as f64 / cases as f64 } else { 0.0 };
    let subs_per_case = if cases > 0 { subfolders as f64 / cases as f64 } else { 0.0 };
    let sec_per_batch = if batches > 0 && active_sec > 0.0 {
        active_sec / batches as f64
    } else {
        0.0
    };

    DaySummary {
        date,
        cases,
        subfolders,
        batches,
        files: total_files,
        earnings,
        active_minutes,
        cases_per_hour,
        files_per_hour,
        minutes_per_case,
        files_per_case,
        subs_per_case,
        sec_per_batch,
        vnd_per_hour,
        est_8h_earnings: vnd_per_hour * 8.0,
        first_hm: first_hm.to_owned(),
        last_hm: last_hm.to_owned(),
    }
}

pub fn get_today_summary(price_per_case: i64) -> DaySummary {
    let today = local_date_string();
    let entries = load_entries(Some(&today));
    let cps = load_checkpoints(Some(&today));
    let session_start = cps.iter().find(|c| c.kind == "start").map(|c| c.ts);
    summarize_entries(&entries, price_per_case, today, session_start)
}

pub fn get_daily_history(price_per_case: i64) -> Vec<DaySummary> {
    let entries = load_entries(None);
    let mut by_date: BTreeMap<String, Vec<StatsEntry>> = BTreeMap::new();
    for mut e in entries {
        let date = std::mem::take(&mut e.date);
        by_date.entry(date).or_default().push(e);
    }
    by_date
        .into_iter()
        .rev()
        .map(|(d, list)| summarize_entries(&list, price_per_case, d, None))
        .collect()
}

pub fn count_folders_in_watch_dir(watch_dir: &str) -> DiskCounts {
    let mut out = DiskCounts::default();
    let root = Path::new(watch_dir.trim());
    if !root.is_dir() {
        return out;
    }
    if let Ok(rd) = fs::read_dir(root) {
        for entry in rd.flatten() {
            let p = entry.path();
            if !p.is_dir() {
                continue;
            }
            out.case_folders += 1;
            if let Ok(sub_rd) = fs::read_dir(&p) {
                for sub in sub_rd.flatten() {
                    let sp = sub.path();
                    if sp.is_dir() {
                        out.subfolders += 1;
                        if let Ok(f_rd) = fs::read_dir(&sp) {
                            out.files += f_rd.flatten().filter(|f| f.path().is_file()).count();
                        }
                    } else if sp.is_file() {
                        out.files += 1;
                    }
                }
            }
        }
    }
    out
}

pub fn export_csv(csv_path: &Path, price_per_case: i64) -> bool {
    let history = get_daily_history(price_per_case);
    let Ok(mut f) = fs::File::create(csv_path) else {
        return false;
    };
    if f.write_all(&[0xEF, 0xBB, 0xBF]).is_err() {
        return false;
    }
    let _ = writeln!(
        f,
        "Ngày,Số bộ,Mục con,Tổng file,File/bộ,Đã làm (phút),Phút/bộ,Bộ/giờ,File/giờ,Thu nhập (VNĐ),VNĐ/giờ"
    );
    for r in history {
        let _ = writeln!(
            f,
            "{},{},{},{},{:.1},{:.1},{:.1},{:.1},{:.0},{},{:.0}",
            r.date,
            r.cases,
            r.subfolders,
            r.files,
            r.files_per_case,
            r.active_minutes,
            r.minutes_per_case,
            r.cases_per_hour,
            r.files_per_hour,
            r.earnings,
            r.vnd_per_hour
        );
    }
    true
}

pub fn format_vnd(amount: f64) -> String {
    let n = amount.round() as i64;
    let neg = n < 0;
    let s = n.abs().to_string();
    let bytes = s.as_bytes();
    let mut out = String::with_capacity(s.len() + s.len() / 3 + 4);
    if neg {
        out.push('-');
    }
    for (i, &b) in bytes.iter().enumerate() {
        if i > 0 && (bytes.len() - i) % 3 == 0 {
            out.push('.');
        }
        out.push(b as char);
    }
    out.push_str(" đ");
    out
}

pub fn format_duration(minutes: f64) -> String {
    let total_min = minutes.max(0.0).round() as i64;
    if total_min == 0 {
        return "0p".to_string();
    }
    let hours = total_min / 60;
    let mins = total_min % 60;
    if hours > 0 {
        if mins > 0 {
            format!("{}g {}p", hours, mins)
        } else {
            format!("{}g", hours)
        }
    } else {
        format!("{}p", mins)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn entry(ts: f64, hm: &str, code: &str, sub: &str) -> StatsEntry {
        StatsEntry {
            ts,
            date: "2026-12-12".into(),
            hm: hm.into(),
            watch_dir: String::new(),
            case_code: code.into(),
            subfolder: sub.into(),
            files: 2,
        }
    }

    #[test]
    fn counts_unique_pairs_and_keeps_display_order() {
        let rows = [
            entry(1260.0, "08:21", " A ", " x "),
            entry(60.0, "08:01", "A", "x"),
            entry(2461.0, "", "B", "x"),
        ];
        let s = summarize_entries(&rows, 500, rows[0].date.clone(), Some(0.0));
        assert_eq!((s.cases, s.subfolders, s.files, s.earnings), (2, 2, 6, 1000));
        assert_eq!(s.active_minutes, 21.0);
        assert_eq!(s.first_hm, "08:21");
        assert_eq!(s.last_hm, "08:01");
    }

    #[test]
    fn missing_subfolders_use_batch_count() {
        let rows = [entry(0.0, "", " ", ""), entry(0.0, "", "A", " ")];
        let s = summarize_entries(&rows, 500, rows[0].date.clone(), None);
        assert_eq!((s.cases, s.subfolders, s.batches), (1, 2, 2));
        assert_eq!(s.active_minutes, 0.0);
        assert!(s.first_hm.is_empty() && s.last_hm.is_empty());
    }
}
