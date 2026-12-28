//! What the settings of SpeechPad say, read the same way as in `speechpad/config.py` and `speechpad/win/hotkey.py`.

use serde_json::Value;
use std::path::{Path, PathBuf};

/// Texts, keys and defaults written by `scripts/tray_data.py`.
fn data() -> Value {
    serde_json::from_str(include_str!("../data.json")).expect("data.json is made by a script")
}

const MAX_FILE: u64 = 5 << 20;

/// A combination of keys as `RegisterHotKey` wants it.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Key {
    pub modifiers: u32,
    pub code: u32,
}

/// The texts of the icon in the language of the interface.
#[derive(Clone, Debug)]
pub struct Texts {
    pub open: String,
    pub start: String,
    pub stop: String,
    pub quit: String,
    pub busy: String,
    pub failed: String,
    pub old_processor: String,
}

#[derive(Clone, Debug)]
pub struct Settings {
    pub texts: Texts,
    /// Name and combination of the hotkey for each of `SLOTS`.
    pub keys: [Option<(String, Key)>; SLOTS.len()],
    pub hold: bool,
    pub escape: bool,
    pub sound: bool,
    pub microphone: String,
    /// The program itself must run: it loads the model at the start, listens for a phrase or was never set up.
    pub program_needed: bool,
}

/// The settings that hold the keys, in the order of `Settings::keys`.
pub const SLOTS: [&str; 7] =
    ["hotkey", "hotkey2", "hotkey_paste", "smart_hotkey", "smart_selected_hotkey", "hotkey_alphabet", "hotkey_case"];

/// What the program is asked to do instead of recording: paste the last text or change the selected one.
pub fn errand(slot: usize) -> Option<&'static str> {
    match slot {
        2 => Some("paste"),
        4..=6 => Some("selected"),
        _ => None,
    }
}

/// Return the combination, or `None` when it is not usable.
pub fn parse(text: &str, data: &Value) -> Option<Key> {
    let mut parts: Vec<&str> = text.split('+').collect();
    let name = parts.pop()?;
    let code = data["keys"].get(name)?.as_u64()? as u32;
    let mut modifiers = 0;
    for part in &parts {
        modifiers |= data["modifiers"].get(part)?.as_u64()? as u32;
    }
    let alone = data["alone"].as_array()?.iter().any(|key| key == name);
    let strong = parts.iter().any(|part| *part != "Shift");
    (alone || strong).then_some(Key { modifiers, code })
}

impl Settings {
    /// Take the valid values of the file and the defaults for all others.
    pub fn new(file: Option<&str>) -> Self {
        let data = data();
        let saved: Value = file.and_then(|text| serde_json::from_str(text).ok()).unwrap_or(Value::Null);
        let value = |name: &str| {
            let default = &data["defaults"][name];
            match saved.get(name) {
                Some(found) if std::mem::discriminant(found) == std::mem::discriminant(default) => found.clone(),
                _ => default.clone(),
            }
        };
        let text = |name: &str| value(name).as_str().unwrap_or_default().to_owned();
        let on = |name: &str| value(name).as_bool().unwrap_or_default();
        let language = text("ui_language");
        let words = data["texts"].get(&language).unwrap_or(&data["texts"]["ru"]);
        let word = |name: &str| words[name].as_str().unwrap_or_default().to_owned();
        Self {
            texts: Texts {
                open: word("open"),
                start: word("start"),
                stop: word("stop"),
                quit: word("quit"),
                busy: word("busy"),
                failed: word("failed"),
                old_processor: word("old_processor"),
            },
            keys: SLOTS.map(|slot| {
                let name = text(slot);
                parse(&name, &data).map(|key| (name, key))
            }),
            hold: text("hotkey_mode") == "hold",
            escape: on("escape_cancels"),
            sound: on("sound"),
            microphone: text("microphone"),
            program_needed: !on("wizard_done") || on("wake_enabled") || text("load") == "start",
        }
    }

    pub fn load(folder: &Path) -> Self {
        let path = folder.join("settings.json");
        let small = std::fs::metadata(&path).is_ok_and(|file| file.len() <= MAX_FILE);
        let text = small.then(|| std::fs::read_to_string(&path).ok()).flatten();
        Self::new(text.as_deref())
    }
}

/// The folder of the settings, as `speechpad/paths.py` finds it.
pub fn data_folder() -> PathBuf {
    match std::env::var_os("SPEECHPAD_DATA").filter(|value| !value.is_empty()) {
        Some(folder) => folder.into(),
        None => PathBuf::from(std::env::var_os("LOCALAPPDATA").unwrap_or_default()).join("SpeechPad"),
    }
}

/// The pipe on which a running SpeechPad waits for its second start, as in `speechpad/__main__.py`.
pub fn server_name(folder: &Path) -> String {
    let folder = folder.to_string_lossy().replace(['\\', '/'], "-").replace(':', "");
    format!(r"\\.\pipe\SpeechPad-{folder}")
}

#[cfg(test)]
mod tests {
    use super::*;

    fn key(text: &str) -> Option<(u32, u32)> {
        parse(text, &data()).map(|key| (key.modifiers, key.code))
    }

    #[test]
    fn keys_are_read_as_in_the_program() {
        assert_eq!(key("Ctrl+Alt+Space"), Some((3, 0x20)));
        assert_eq!(key("Ctrl+Win+Alt+Shift+A"), Some((15, 0x41)));
        assert_eq!(key("F9"), Some((0, 0x78)));
        assert_eq!(key("Shift+F9"), Some((4, 0x78)));
        for bad in ["", "A", "Shift+A", "Ctrl+", "Ctrl+Nothing", "Strg+A", "Space", "+", "ctrl+a"] {
            assert_eq!(key(bad), None, "{bad}");
        }
    }

    #[test]
    fn broken_settings_become_the_defaults() {
        for text in [None, Some("{broken"), Some("[]"), Some("7"), Some(r#"{"hotkey": 5, "sound": "yes"}"#)] {
            let settings = Settings::new(text);
            assert_eq!(settings.keys[0].as_ref().unwrap().0, "Ctrl+Alt+Space");
            assert!(settings.keys[1..].iter().all(Option::is_none));
            assert!(!settings.hold && settings.escape && settings.sound && settings.program_needed);
            assert_eq!(settings.texts.quit, "Выход");
        }
    }

    #[test]
    fn the_choices_of_the_person_count() {
        let text = r#"{"ui_language": "uz", "hotkey": "F8", "hotkey2": "Ctrl+Alt+R", "smart_hotkey": "Shift+F9", "hotkey_mode": "hold",
            "escape_cancels": false, "sound": false, "microphone": "Микрофон (USB)", "wizard_done": true}"#;
        let settings = Settings::new(Some(text));
        assert_eq!(settings.keys[0].as_ref().unwrap().1, Key { modifiers: 0, code: 0x77 });
        assert_eq!(settings.keys[1].as_ref().unwrap().0, "Ctrl+Alt+R");
        assert_eq!(settings.keys[3].as_ref().unwrap().1, Key { modifiers: 4, code: 0x78 });
        assert!(settings.hold && !settings.escape && !settings.sound && !settings.program_needed);
        assert_eq!(settings.microphone, "Микрофон (USB)");
        assert_eq!(settings.texts.quit, "Chiqish");
        for needed in [r#""wake_enabled": true"#, r#""load": "start""#] {
            let text = format!(r#"{{"wizard_done": true, {needed}}}"#);
            assert!(Settings::new(Some(&text)).program_needed);
        }
    }

    #[test]
    fn only_dictation_needs_the_microphone() {
        for (slot, name) in SLOTS.iter().enumerate() {
            let wanted = match *name {
                "hotkey_paste" => Some("paste"),
                "smart_selected_hotkey" | "hotkey_alphabet" | "hotkey_case" => Some("selected"),
                _ => None,
            };
            assert_eq!(errand(slot), wanted, "{name}");
        }
    }

    #[test]
    fn the_name_of_the_server_is_the_one_of_the_program() {
        let name = server_name(Path::new(r"C:\Users\me\AppData\Local\SpeechPad"));
        assert_eq!(name, r"\\.\pipe\SpeechPad-C-Users-me-AppData-Local-SpeechPad");
    }
}
