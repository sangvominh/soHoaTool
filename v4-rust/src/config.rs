use serde::{Deserialize, Serialize};
use std::fs;
use std::path::{Path, PathBuf};

pub const DEFAULT_PRICE_PER_CASE: i64 = 5500;

pub const MOD_ALT: u32 = 0x0001;
pub const MOD_CONTROL: u32 = 0x0002;
pub const VK_CONTROL: u32 = 0x11;

pub const HOTKEY_OPTIONS: &[(&str, u32, u32)] = &[
    ("Ctrl", 0, 0x11),
    ("F1", 0, 0x70),
    ("F2", 0, 0x71),
    ("F3", 0, 0x72),
    ("F4", 0, 0x73),
    ("F5", 0, 0x74),
    ("F6", 0, 0x75),
    ("F7", 0, 0x76),
    ("F8", 0, 0x77),
    ("F9", 0, 0x78),
    ("F10", 0, 0x79),
    ("F11", 0, 0x7A),
    ("F12", 0, 0x7B),
    ("Ctrl+Space", MOD_CONTROL, 0x20),
    ("Alt+Space", MOD_ALT, 0x20),
];

pub fn lookup_hotkey(name: &str) -> Option<(u32, u32)> {
    HOTKEY_OPTIONS
        .iter()
        .find(|(k, _, _)| *k == name)
        .map(|(_, m, v)| (*m, *v))
}

#[derive(Debug, Clone, Serialize, Deserialize, Default)]
pub struct SaveTarget {
    #[serde(default)]
    pub abs_x: Option<i32>,
    #[serde(default)]
    pub abs_y: Option<i32>,
    #[serde(default)]
    pub rel_x: Option<i32>,
    #[serde(default)]
    pub rel_y: Option<i32>,
    #[serde(default)]
    pub root_title: String,
    #[serde(default)]
    pub root_class: String,
    #[serde(default)]
    pub is_child_control: bool,
    #[serde(default)]
    pub ctrl_text: String,
    #[serde(default)]
    pub ctrl_class: String,
    #[serde(default)]
    pub ctrl_id: i32,
    #[serde(default)]
    pub template_path: Option<String>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(tag = "kind")]
pub enum FlowStep {
    Key {
        vk: u16,
        #[serde(default)]
        ctrl: bool,
        #[serde(default)]
        alt: bool,
        #[serde(default)]
        shift: bool,
        #[serde(default)]
        label: String,
        #[serde(default)]
        win_title: String,
        #[serde(default)]
        win_class: String,
    },
    Click {
        target: SaveTarget,
        #[serde(default)]
        label: String,
    },
}

impl FlowStep {
    pub fn display_text(&self) -> String {
        match self {
            FlowStep::Key {
                label, win_title, ..
            } => {
                if win_title.is_empty() {
                    format!("Phím: {}", label)
                } else {
                    format!("Phím: {}  [{}]", label, win_title)
                }
            }
            FlowStep::Click { target, label } => {
                if !label.is_empty() {
                    label.clone()
                } else if !target.ctrl_text.is_empty() {
                    format!("Click: \"{}\"  [{}]", target.ctrl_text, target.root_title)
                } else if !target.root_title.is_empty() {
                    format!("Click nút  [{}]", target.root_title)
                } else {
                    "Click nút".to_string()
                }
            }
        }
    }
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct AppConfig {
    #[serde(default)]
    pub watch_dir: String,
    #[serde(default)]
    pub current_case_code: String,
    #[serde(default = "default_hotkey")]
    pub hotkey: String,
    #[serde(default = "default_hotkey_new_case")]
    pub hotkey_new_case: String,
    #[serde(default = "default_price")]
    pub price_per_case: i64,
    #[serde(default)]
    pub save_target: Option<SaveTarget>,
    #[serde(default)]
    pub learned_steps: Vec<FlowStep>,
    #[serde(default = "default_delay_right")]
    pub delay_after_right_ms: u64,
    #[serde(default = "default_dialog_wait")]
    pub dialog_wait_seconds: f64,
    #[serde(default = "default_quiet")]
    pub quiet_seconds: f64,
    #[serde(default = "default_timeout")]
    pub timeout_seconds: f64,
}

fn default_hotkey() -> String {
    "Ctrl".to_string()
}
fn default_hotkey_new_case() -> String {
    "F3".to_string()
}
fn default_price() -> i64 {
    DEFAULT_PRICE_PER_CASE
}
fn default_delay_right() -> u64 {
    150
}
fn default_dialog_wait() -> f64 {
    5.0
}
fn default_quiet() -> f64 {
    1.2
}
fn default_timeout() -> f64 {
    20.0
}

impl Default for AppConfig {
    fn default() -> Self {
        Self {
            watch_dir: String::new(),
            current_case_code: String::new(),
            hotkey: default_hotkey(),
            hotkey_new_case: default_hotkey_new_case(),
            price_per_case: default_price(),
            save_target: None,
            learned_steps: Vec::new(),
            delay_after_right_ms: default_delay_right(),
            dialog_wait_seconds: default_dialog_wait(),
            quiet_seconds: default_quiet(),
            timeout_seconds: default_timeout(),
        }
    }
}

pub fn app_base_dir() -> PathBuf {
    std::env::current_exe()
        .ok()
        .and_then(|p| p.parent().map(|d| d.to_path_buf()))
        .unwrap_or_else(|| PathBuf::from("."))
}

pub fn config_path() -> PathBuf {
    app_base_dir().join("config.json")
}

pub fn save_btn_path() -> PathBuf {
    app_base_dir().join("save_btn.png")
}

pub fn step_template_path(idx: usize) -> PathBuf {
    app_base_dir().join(format!("step_{}.png", idx))
}

pub fn load_config() -> AppConfig {
    let path = config_path();
    let mut cfg = if path.is_file() {
        fs::read_to_string(&path)
            .ok()
            .and_then(|s| serde_json::from_str::<AppConfig>(&s).ok())
            .unwrap_or_default()
    } else {
        AppConfig::default()
    };
    if lookup_hotkey(&cfg.hotkey).is_none() {
        cfg.hotkey = "Ctrl".to_string();
    }
    if lookup_hotkey(&cfg.hotkey_new_case).is_none() {
        cfg.hotkey_new_case = "F3".to_string();
    }
    if cfg.hotkey == cfg.hotkey_new_case {
        cfg.hotkey_new_case = if cfg.hotkey != "F3" {
            "F3".to_string()
        } else {
            "F4".to_string()
        };
    }
    cfg
}

pub fn save_config(cfg: &AppConfig) {
    let path = config_path();
    if let Ok(json) = serde_json::to_string_pretty(cfg) {
        let _ = fs::write(path, json);
    }
}

pub fn sanitize_folder_name(name: &str) -> String {
    let mut out = String::with_capacity(name.len());
    let mut prev_bad = false;
    for ch in name.trim().chars() {
        if matches!(ch, '\\' | '/' | ':' | '*' | '?' | '"' | '<' | '>' | '|') {
            if !prev_bad {
                out.push('_');
                prev_bad = true;
            }
        } else {
            out.push(ch);
            prev_bad = false;
        }
    }
    out.trim_end_matches(|c| c == '.' || c == ' ').to_string()
}

pub fn is_valid_dir(p: &str) -> bool {
    let t = p.trim();
    !t.is_empty() && Path::new(t).is_dir()
}
