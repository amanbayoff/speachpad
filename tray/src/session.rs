//! One recording that is handed over to SpeechPad while it goes on. Messages wait here until the program is there.
//!
//! The first byte of a message is its kind, see `speechpad/win/tray.py` for the other side.

use std::collections::VecDeque;
use std::sync::{Condvar, Mutex};
use std::time::Duration;

/// To the program: how the recording began (JSON), sound, and how it ended.
pub const START: u8 = b'S';
pub const SOUND: u8 = b'P';
pub const END: u8 = b'E';
pub const CANCEL: u8 = b'C';
pub const LOST: u8 = b'L';
/// To the program: the hotkeys and the place of the icon are free now.
pub const FREE: u8 = b'K';
/// To the program: the person wants to end everything.
pub const QUIT: u8 = b'Q';
/// From the program: it can take over, and it needs no more sound.
pub const READY: u8 = b'R';
pub const STOP: u8 = b'X';

/// The largest message. Python refuses longer ones.
pub const LARGEST: usize = 32_768;

#[derive(Default)]
struct Inside {
    waiting: VecDeque<Vec<u8>>,
    closed: bool,
}

/// Messages for the program in their order.
#[derive(Default)]
pub struct Outbox {
    inside: Mutex<Inside>,
    news: Condvar,
}

impl Outbox {
    pub fn push(&self, kind: u8, content: &[u8]) {
        let mut inside = self.inside.lock().unwrap();
        if kind == SOUND
            && let Some(last) = inside.waiting.back_mut()
            && last[0] == SOUND
            && last.len() + content.len() <= LARGEST
        {
            last.extend_from_slice(content);
        } else {
            for (number, part) in content.chunks(LARGEST - 2).enumerate() {
                debug_assert!(number == 0 || kind == SOUND);
                inside.waiting.push_back([&[kind], part].concat());
            }
            if content.is_empty() {
                inside.waiting.push_back(vec![kind]);
            }
        }
        drop(inside);
        self.news.notify_all();
    }

    /// Nothing more will come.
    pub fn close(&self) {
        self.inside.lock().unwrap().closed = true;
        self.news.notify_all();
    }

    /// Wait a moment for a message. The second value says that there will never be another one.
    pub fn take(&self, patience: Duration) -> (Option<Vec<u8>>, bool) {
        let inside = self.inside.lock().unwrap();
        let empty = |inside: &mut Inside| inside.waiting.is_empty() && !inside.closed;
        let (mut inside, _) = self.news.wait_timeout_while(inside, patience, empty).unwrap();
        let message = inside.waiting.pop_front();
        let over = message.is_none() && inside.closed;
        (message, over)
    }
}

/// The samples of a WAV file with 16 kHz, mono, 16 bits: it stands for the microphone in the automatic tests.
pub fn wav(file: &[u8]) -> Option<&[u8]> {
    if file.get(..4)? != b"RIFF" || file.get(8..12)? != b"WAVE" {
        return None;
    }
    let mut at = 12;
    loop {
        let size = u32::from_le_bytes(file.get(at + 4..at + 8)?.try_into().ok()?) as usize;
        let begin = at + 8;
        if file.get(at..at + 4)? == b"data" {
            let end = begin.saturating_add(size).min(file.len());
            return Some(&file[begin..end - (end - begin) % 2]);
        }
        at = begin.checked_add(size)?.checked_add(size % 2)?;
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    const NOW: Duration = Duration::ZERO;

    #[test]
    fn sound_is_joined_and_the_order_is_kept() {
        let outbox = Outbox::default();
        outbox.push(START, b"{}");
        for _ in 0..300 {
            outbox.push(SOUND, &[7; 320]);
        }
        outbox.push(FREE, b"");
        outbox.push(SOUND, &[8; 100_000]);
        outbox.push(END, b"");
        outbox.close();
        assert_eq!(outbox.take(NOW), (Some(b"S{}".to_vec()), false));
        let (mut kinds, mut sound) = (vec![], vec![]);
        while let (Some(message), _) = outbox.take(NOW) {
            assert!(message.len() <= LARGEST);
            if kinds.last() != Some(&message[0]) {
                kinds.push(message[0]);
            }
            if message[0] == SOUND {
                assert_eq!(message.len() % 2, 1); // Whole samples after the kind.
                sound.extend_from_slice(&message[1..]);
            }
        }
        assert_eq!(kinds, [SOUND, FREE, SOUND, END]);
        assert_eq!(sound.len(), 300 * 320 + 100_000);
        assert_eq!(outbox.take(NOW), (None, true));
    }

    #[test]
    fn an_empty_box_waits_only_as_long_as_it_may() {
        let outbox = Outbox::default();
        assert_eq!(outbox.take(Duration::from_millis(5)), (None, false));
    }

    #[test]
    fn wav_files() {
        let mut file = b"RIFF....WAVEfmt \x03\0\0\0abc\0data\x05\x00\x00\x00123456".to_vec();
        assert_eq!(wav(&file), Some(&b"1234"[..]));
        file.truncate(file.len() - 3);
        assert_eq!(wav(&file), Some(&b"12"[..]));
        for bad in [&b""[..], b"RIFF", b"RIFF....WAVE", b"RIFF....WAVEfmt \xff\xff\xff\xff", b"OggS....WAVEdata"] {
            assert_eq!(wav(bad), None);
        }
    }
}
