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
    /// The hotkeys that can be used.
    pub keys: Vec<Binding>,
    pub hold: bool,
    pub escape: bool,
    pub sound: bool,
    pub microphone: String,
    /// The program itself must run: it loads the model at the start, listens for a phrase or was never set up.
    pub program_needed: bool,
}

/// The settings that hold one key each, their numbers as in `speechpad/win/hotkey.py`, and what the program is asked
/// to do instead of recording: paste the last text, change the selected one or open the menu.
pub const SLOTS: [(&str, i32, Option<&str>); 8] = [
    ("hotkey", 1, None),
    ("hotkey2", 4, None),
    ("hotkey_paste", 5, Some("paste")),
    ("smart_hotkey", 6, None),
    ("smart_selected_hotkey", 7, Some("selected")),
    ("hotkey_alphabet", 8, Some("selected")),
    ("hotkey_case", 9, Some("selected")),
    ("hotkey_menu", 10, Some("menu")),
];

/// The hotkeys for single actions of the menu: rows of the setting `hotkey_actions`.
const FIRST_ACTION: i32 = 20;
const MOST_ACTIONS: usize = 24;

/// One hotkey.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Binding {
    /// The number for `RegisterHotKey`.
    pub id: i32,
    /// The setting, or `action:<name>`.
    pub slot: String,
    /// The combination as the person sees it.
    pub name: String,
    pub key: Key,
    /// `None` for a recording.
    pub errand: Option<&'static str>,
}

/// Whether the name of an action is safe to be a part of a message.
fn is_name(text: &str) -> bool {
    (1..=40).contains(&text.len())
        && text.bytes().all(|sign| matches!(sign, b'a'..=b'z' | b'0'..=b'9' | b'_' | b'.' | b'-'))
}

/// Read the rows of `hotkey_actions`.
fn actions(rows: &Value, data: &Value) -> Vec<Binding> {
    let recording = |name: &str| data["recording_actions"].as_array().is_some_and(|all| all.iter().any(|a| a == name));
    let rows = rows.as_array().map(Vec::as_slice).unwrap_or_default();
    let mut found: Vec<Binding> = Vec::new();
    for row in rows.iter().take(MOST_ACTIONS) {
        let (Some(action), Some(name)) = (row["action"].as_str(), row["key"].as_str()) else { continue };
        let slot = format!("action:{action}");
        let Some(key) = parse(name, data) else { continue };
        if !is_name(action) || found.iter().any(|other| other.slot == slot) {
            continue;
        }
        let errand = (!recording(action)).then_some("action");
        found.push(Binding { id: FIRST_ACTION + found.len() as i32, slot, name: name.to_owned(), key, errand });
    }
    found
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
            keys: SLOTS
                .iter()
                .filter_map(|(slot, id, errand)| {
                    let name = text(slot);
                    let key = parse(&name, &data)?;
                    Some(Binding { id: *id, slot: (*slot).to_owned(), name, key, errand: *errand })
                })
                .chain(actions(&value("hotkey_actions"), &data))
                .collect(),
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
            assert_eq!(settings.keys[0].name, "Ctrl+Alt+Space");
            assert_eq!(settings.keys.len(), 1);
            assert!(!settings.hold && settings.escape && settings.sound && settings.program_needed);
            assert_eq!(settings.texts.quit, "Выход");
        }
    }

    #[test]
    fn the_choices_of_the_person_count() {
        let text = r#"{"ui_language": "uz", "hotkey": "F8", "hotkey2": "Ctrl+Alt+R", "smart_hotkey": "Shift+F9", "hotkey_mode": "hold",
            "escape_cancels": false, "sound": false, "microphone": "Микрофон (USB)", "wizard_done": true}"#;
        let settings = Settings::new(Some(text));
        assert_eq!((settings.keys[0].id, settings.keys[0].key), (1, Key { modifiers: 0, code: 0x77 }));
        assert_eq!((settings.keys[1].id, settings.keys[1].name.as_str()), (4, "Ctrl+Alt+R"));
        assert_eq!((settings.keys[2].id, settings.keys[2].key), (6, Key { modifiers: 4, code: 0x78 }));
        assert_eq!(settings.keys.len(), 3);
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
        for (name, _, errand) in SLOTS {
            let wanted = match name {
                "hotkey_paste" => Some("paste"),
                "smart_selected_hotkey" | "hotkey_alphabet" | "hotkey_case" => Some("selected"),
                "hotkey_menu" => Some("menu"),
                _ => None,
            };
            assert_eq!(errand, wanted, "{name}");
        }
    }

    #[test]
    fn actions_of_the_menu_have_their_own_hotkeys() {
        let text = r#"{"hotkey_menu": "Ctrl+Alt+M", "hotkey_actions": [
            {"action": "ai.fix", "key": "Ctrl+Alt+F"}, {"action": "ai.fix", "key": "Ctrl+Alt+G"},
            {"action": "bad\" x", "key": "Ctrl+Alt+H"}, {"action": "ai.ask", "key": "A"}, 7, {"action": "x"},
            {"action": "ai.speak", "key": "F7"}, {"action": "own.a1", "key": "F6"}]}"#;
        let settings = Settings::new(Some(text));
        let found: Vec<_> = settings.keys.iter().map(|key| (key.id, key.slot.as_str(), key.errand)).collect();
        let wanted = [
            (1, "hotkey", None),
            (10, "hotkey_menu", Some("menu")),
            (20, "action:ai.fix", Some("action")),
            (21, "action:ai.speak", None),
            (22, "action:own.a1", Some("action")),
        ];
        assert_eq!(found, wanted);
        let row = r#"{"action": "own.NUMBER", "key": "Ctrl+Alt+F"}"#;
        let many: Vec<String> = (0..90).map(|number| row.replace("NUMBER", &number.to_string())).collect();
        let text = format!(r#"{{"hotkey_actions": [{}]}}"#, many.join(","));
        assert_eq!(Settings::new(Some(&text)).keys.len(), 1 + MOST_ACTIONS);
        assert_eq!(Settings::new(Some(r#"{"hotkey_actions": {"action": 1}}"#)).keys.len(), 1);
    }

    #[test]
    fn the_name_of_the_server_is_the_one_of_the_program() {
        let name = server_name(Path::new(r"C:\Users\me\AppData\Local\SpeechPad"));
        assert_eq!(name, r"\\.\pipe\SpeechPad-C-Users-me-AppData-Local-SpeechPad");
    }
}
