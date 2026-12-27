//! Gives a recording to SpeechPad through a pipe that only this user's SpeechPad can open.

use crate::session::{Outbox, READY, STOP};
use std::path::{Path, PathBuf};
use std::process::Child;
use std::sync::Arc;
use std::time::{Duration, Instant};
use windows::Win32::Foundation::{CloseHandle, ERROR_NO_DATA, ERROR_PIPE_CONNECTED, HANDLE};
use windows::Win32::Security::Cryptography::{BCRYPT_USE_SYSTEM_PREFERRED_RNG, BCryptGenRandom};
use windows::Win32::Storage::FileSystem::{
    FILE_FLAG_FIRST_PIPE_INSTANCE, FlushFileBuffers, PIPE_ACCESS_DUPLEX, ReadFile, WriteFile,
};
use windows::Win32::System::Pipes::*;
use windows::Win32::System::Threading::{
    OpenProcess, PROCESS_NAME_WIN32, PROCESS_QUERY_LIMITED_INFORMATION, QueryFullProcessImageNameW,
};
use windows::core::{Error, HSTRING, PWSTR, Result};

/// The program may take this long to connect after its process has ended: another one was already running.
const PATIENCE: Duration = Duration::from_secs(20);
/// Nothing that starts takes longer, not even from a slow disk.
const LONGEST_START: Duration = Duration::from_secs(180);

/// What the window must know.
pub enum News {
    /// The program is there and wants the hotkeys.
    Ready,
    /// It needs no more sound.
    Stop,
    /// Everything was handed over.
    Done,
    /// The program did not come or went away; its exit code, if there is one.
    Gone(Option<i32>),
}

pub struct Pipe {
    handle: HANDLE,
    pub token: String,
}
// The handle is used by one thread at a time.
unsafe impl Send for Pipe {}

impl Drop for Pipe {
    fn drop(&mut self) {
        unsafe {
            let _ = DisconnectNamedPipe(self.handle);
            let _ = CloseHandle(self.handle);
        }
    }
}

impl Pipe {
    /// Make a pipe with a name nobody can guess.
    pub fn new() -> Result<Self> {
        let mut random = [0u8; 16];
        unsafe { BCryptGenRandom(None, &mut random, BCRYPT_USE_SYSTEM_PREFERRED_RNG) }.ok()?;
        let token: String = random.iter().map(|byte| format!("{byte:02x}")).collect();
        let handle = unsafe {
            CreateNamedPipeW(
                &HSTRING::from(format!(r"\\.\pipe\SpeechPad-handoff-{token}")),
                PIPE_ACCESS_DUPLEX | FILE_FLAG_FIRST_PIPE_INSTANCE,
                PIPE_TYPE_MESSAGE | PIPE_READMODE_MESSAGE | PIPE_NOWAIT | PIPE_REJECT_REMOTE_CLIENTS,
                1,
                1 << 18,
                1 << 12,
                0,
                None,
            )
        };
        if handle.is_invalid() {
            return Err(Error::from_thread());
        }
        Ok(Self { handle, token })
    }

    /// Wait for the program and hand everything over. Runs in its own thread.
    pub fn serve(self, mut child: Child, outbox: Arc<Outbox>, tell: impl Fn(News)) {
        // Windows knows both processes by their real paths, also when we were started through a link or a short name.
        let program = image(std::process::id()).map(PathBuf::from).unwrap_or_default().with_file_name("SpeechPad.exe");
        let began = Instant::now();
        let mut ended: Option<(Instant, i32)> = None;
        loop {
            let answer = unsafe { ConnectNamedPipe(self.handle, None) };
            // Without waiting the answer is always an error; this one means that somebody is there.
            let code = answer.err().map(|error| error.code());
            let connected = code == Some(ERROR_PIPE_CONNECTED.to_hresult());
            if connected && self.is_client(&program) {
                break;
            }
            if connected || code == Some(ERROR_NO_DATA.to_hresult()) {
                let _ = unsafe { DisconnectNamedPipe(self.handle) }; // A stranger, or somebody who left at once.
            }
            if ended.is_none()
                && let Ok(Some(status)) = child.try_wait()
            {
                ended = Some((Instant::now(), status.code().unwrap_or(-1)));
            }
            match ended {
                Some((_, code)) if code != 0 => return tell(News::Gone(Some(code))),
                Some((when, _)) if when.elapsed() > PATIENCE => return tell(News::Gone(None)),
                _ if began.elapsed() > LONGEST_START => {
                    let _ = child.kill();
                    return tell(News::Gone(None));
                }
                _ => std::thread::sleep(Duration::from_millis(15)),
            }
        }
        let mode = PIPE_READMODE_MESSAGE | PIPE_WAIT;
        if unsafe { SetNamedPipeHandleState(self.handle, Some(&mode), None, None) }.is_err() {
            return tell(News::Gone(None));
        }
        let mut stopped = false;
        loop {
            let (message, over) = outbox.take(Duration::from_millis(20));
            if let Some(message) = message
                && unsafe { WriteFile(self.handle, Some(&message), None, None) }.is_err()
            {
                break;
            }
            match self.answer() {
                Ok(Some(READY)) => tell(News::Ready),
                Ok(Some(STOP)) => {
                    stopped = true;
                    tell(News::Stop);
                }
                Ok(_) => {}
                Err(_) => break, // The program closed its end.
            }
            if over && stopped {
                let _ = unsafe { FlushFileBuffers(self.handle) }; // Until everything was read.
                return tell(News::Done);
            }
            if over {
                std::thread::sleep(Duration::from_millis(20)); // Only an answer can come now.
            }
        }
        tell(if stopped { News::Done } else { News::Gone(None) });
    }

    /// Whether the process at the other end is our program.
    fn is_client(&self, program: &Path) -> bool {
        let mut id = 0;
        let known = unsafe { GetNamedPipeClientProcessId(self.handle, &mut id) }.is_ok();
        known && image(id).is_some_and(|path| path.to_lowercase() == program.to_string_lossy().to_lowercase())
    }

    fn answer(&self) -> Result<Option<u8>> {
        let mut size = 0;
        unsafe { PeekNamedPipe(self.handle, None, 0, None, Some(&mut size), None) }?;
        if size == 0 {
            return Ok(None);
        }
        let mut buffer = [0u8; 64];
        let mut count = 0;
        unsafe { ReadFile(self.handle, Some(&mut buffer), Some(&mut count), None) }?;
        Ok((count == 1).then_some(buffer[0]))
    }
}

/// The path of the program that runs as a process.
fn image(id: u32) -> Option<String> {
    unsafe {
        let process = OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, false, id).ok()?;
        let (mut path, mut size) = ([0u16; 1024], 1024);
        let done = QueryFullProcessImageNameW(process, PROCESS_NAME_WIN32, PWSTR(path.as_mut_ptr()), &mut size);
        let _ = CloseHandle(process);
        done.ok()?;
        Some(String::from_utf16_lossy(&path[..size as usize]))
    }
}
