//! Keeps the icon near the clock and the hotkeys while SpeechPad itself is closed, so that the computer has its memory
//! back. A hotkey turns the microphone on at once, starts SpeechPad and hands the running recording over to it.
//! After that this process ends; SpeechPad starts it again when nobody has used it for some time.

#![cfg_attr(all(windows, not(test)), windows_subsystem = "windows")]
#![cfg_attr(not(windows), allow(dead_code))]

mod config;
mod session;

#[cfg(windows)]
mod pipe;
#[cfg(windows)]
mod sound;
#[cfg(windows)]
mod window;

#[cfg(windows)]
fn main() {
    window::main();
}

#[cfg(not(windows))]
fn main() {
    eprintln!("This program is for Windows");
}
