//! The hidden window: icon, menu, hotkeys. It sleeps in `MsgWaitForMultipleObjects` until something happens.

use crate::config::{Binding, Settings, data_folder, server_name};
use crate::pipe::{News, Pipe};
use crate::session::{CANCEL, END, FREE, Outbox, QUIT};
use crate::sound::Capture;
use std::cell::RefCell;
use std::io::{BufRead, Write};
use std::path::{Path, PathBuf};
use std::process::{Child, Command};
use std::sync::Arc;
use windows::Win32::Foundation::*;
use windows::Win32::Graphics::Gdi::HBRUSH;
use windows::Win32::Media::Audio::{PlaySoundW, SND_ASYNC, SND_FILENAME, SND_NODEFAULT};
use windows::Win32::Storage::FileSystem::{
    FILE_NOTIFY_CHANGE_FILE_NAME, FindFirstChangeNotificationW, FindNextChangeNotification,
};
use windows::Win32::System::LibraryLoader::GetModuleHandleW;
use windows::Win32::System::Pipes::WaitNamedPipeW;
use windows::Win32::System::Threading::{CreateMutexW, WaitForSingleObject};
use windows::Win32::UI::HiDpi::{GetDpiForSystem, GetSystemMetricsForDpi};
use windows::Win32::UI::Input::KeyboardAndMouse::*;
use windows::Win32::UI::Shell::*;
use windows::Win32::UI::WindowsAndMessaging::*;
use windows::core::{HSTRING, PCWSTR, w};

const CLASS: PCWSTR = w!("SpeechPadTray");
const ICON_EVENT: u32 = WM_APP + 1;
/// SpeechPad was started by hand and takes over. The answer 1 means "gone", 2 "a recording is still running".
const LEAVE: u32 = WM_APP + 2;
/// A message of a thread: a boxed `Event`.
const NEWS: u32 = WM_APP + 3;

const OPEN_ITEM: usize = 1;
const START_ITEM: usize = 2;
const STOP_ITEM: usize = 3;
const QUIT_ITEM: usize = 4;

/// The numbers of Esc, as in `speechpad/win/hotkey.py`.
const ESCAPES: [i32; 2] = [2, 3];

const HELD_TIMER: usize = 1;
const ICON_TIMER: usize = 2;
const KEYS_TIMER: usize = 3;
const REMOVED_TIMER: usize = 4;
const QUIT_TIMER: usize = 5;

/// The icon was chosen with the keyboard.
const NIN_KEYSELECT: u32 = NIN_SELECT | NINF_KEY;
const ILLEGAL_INSTRUCTION: i32 = 0xC000_001D_u32 as i32;

enum Event {
    Pipe(News),
    /// The microphone ended or never worked.
    Sound,
    /// A process that was only started ended with a code.
    Child(i32),
}

struct Session {
    outbox: Arc<Outbox>,
    capture: Option<Capture>,
    /// SpeechPad has the hotkeys and shows its own icon.
    released: bool,
    leaving: bool,
}

struct State {
    window: HWND,
    program: PathBuf,
    settings: Settings,
    session: Option<Session>,
    icon_shown: bool,
    icon_tries: u32,
    key_tries: u32,
    taskbar: u32,
    held: Option<u32>,
}

thread_local! {
    static STATE: RefCell<Option<State>> = const { RefCell::new(None) };
}

fn with<T>(work: impl FnOnce(&mut State) -> T) -> Option<T> {
    // Windows may call the window again while it is working, for example inside of a menu.
    STATE.with(|state| state.try_borrow_mut().ok().and_then(|mut state| state.as_mut().map(work)))
}

fn wide(text: &str, target: &mut [u16]) {
    let end = target.len() - 1;
    for (place, unit) in target[..end].iter_mut().zip(text.encode_utf16()) {
        *place = unit;
    }
}

pub fn main() {
    let program = std::env::current_exe().unwrap_or_default().with_file_name("SpeechPad.exe");
    let folder = data_folder();
    let standby = std::env::args().any(|argument| argument == "--standby");
    // The folder of the program must stay free to be deleted.
    let _ = std::env::set_current_dir(std::env::var_os("SystemRoot").unwrap_or_default());
    let Ok(mutex) = (unsafe { CreateMutexW(None, true, w!("Local\\SpeechPad-tray")) }) else { return };
    let other = unsafe { GetLastError() } == ERROR_ALREADY_EXISTS;
    if other && (!standby || unsafe { WaitForSingleObject(mutex, 5000) } == WAIT_TIMEOUT) {
        return;
    }
    let settings = Settings::load(&folder);
    if !standby {
        // Windows has just started us. An interrupted update is repaired by the program.
        if settings.program_needed || program.with_file_name("update.journal").exists() {
            let _ = command(&program).arg("--tray").spawn();
            return;
        }
        let server = HSTRING::from(server_name(&folder));
        let running =
            unsafe { WaitNamedPipeW(&server, 1) }.as_bool() || unsafe { GetLastError() } != ERROR_FILE_NOT_FOUND;
        if running {
            return;
        }
    }
    let Some(window) = make_window() else { return };
    let taskbar = unsafe { RegisterWindowMessageW(w!("TaskbarCreated")) };
    let state = State {
        window,
        program: program.clone(),
        settings,
        session: None,
        icon_shown: false,
        icon_tries: 0,
        key_tries: 0,
        taskbar,
        held: None,
    };
    STATE.with(|place| *place.borrow_mut() = Some(state));
    if standby && !allowed() {
        return;
    }
    with(State::take_over);
    run(&program);
    with(State::give_back);
}

/// Tell the program that we are there, and wait until it has released the keys and the icon.
fn allowed() -> bool {
    println!("ready");
    let _ = std::io::stdout().flush();
    let mut answer = String::new();
    std::io::stdin().lock().read_line(&mut answer).is_ok() && answer.trim() == "go"
}

/// A clean start of the program: the variables of PyInstaller belong to the process that has ended.
fn command(program: &Path) -> Command {
    let mut command = Command::new(program);
    for (name, _) in std::env::vars_os() {
        if name.to_string_lossy().starts_with("_PYI") || name.to_string_lossy().starts_with("_MEI") {
            command.env_remove(name);
        }
    }
    command.env("PYINSTALLER_RESET_ENVIRONMENT", "1");
    if let Some(folder) = program.parent() {
        command.current_dir(folder);
    }
    let _ = unsafe { AllowSetForegroundWindow(ASFW_ANY) }; // Its window may come to the front.
    command
}

fn make_window() -> Option<HWND> {
    unsafe {
        let instance = GetModuleHandleW(None).ok()?;
        let class = WNDCLASSW {
            lpfnWndProc: Some(procedure),
            hInstance: instance.into(),
            lpszClassName: CLASS,
            hbrBackground: HBRUSH::default(),
            ..Default::default()
        };
        RegisterClassW(&class);
        // A usual window that is never shown: only such a window hears that the taskbar was made anew.
        let style = WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE;
        let instance = Some(instance.into());
        CreateWindowExW(style, CLASS, w!("SpeechPad"), WS_POPUP, 0, 0, 0, 0, None, None, instance, None).ok()
    }
}

/// Serve messages, and notice when the program was deleted: the uninstaller of an older version does not know us.
fn run(program: &Path) {
    let folder = HSTRING::from(program.parent().map(|path| path.as_os_str().to_owned()).unwrap_or_default());
    let watch = unsafe { FindFirstChangeNotificationW(&folder, false, FILE_NOTIFY_CHANGE_FILE_NAME) }.ok();
    let handles: Vec<HANDLE> = watch.into_iter().collect();
    loop {
        let signal = unsafe { MsgWaitForMultipleObjectsEx(Some(&handles), INFINITE, QS_ALLINPUT, MWMO_INPUTAVAILABLE) };
        if signal == WAIT_OBJECT_0 && !handles.is_empty() {
            if !program.exists() {
                with(|state| unsafe { SetTimer(Some(state.window), REMOVED_TIMER, 3000, None) });
            }
            if unsafe { FindNextChangeNotification(handles[0]) }.is_err() {
                return; // The folder itself is gone.
            }
        }
        let mut message = MSG::default();
        while unsafe { PeekMessageW(&mut message, None, 0, 0, PM_REMOVE) }.as_bool() {
            if message.message == WM_QUIT {
                return;
            }
            unsafe {
                let _ = TranslateMessage(&message);
                DispatchMessageW(&message);
            }
        }
    }
}

const INFINITE: u32 = u32::MAX;

fn tell(window: isize, event: Event) {
    let event = Box::into_raw(Box::new(event));
    let window = HWND(window as *mut _);
    if unsafe { PostMessageW(Some(window), NEWS, WPARAM(0), LPARAM(event as isize)) }.is_err() {
        drop(unsafe { Box::from_raw(event) });
    }
}

impl State {
    // Icon and hotkeys --------------------------------------------------------------------------

    fn take_over(&mut self) {
        self.icon_tries = 0;
        self.show_icon();
        self.key_tries = 0;
        self.take_keys();
    }

    fn give_back(&mut self) {
        self.release_keys();
        self.hide_icon();
    }

    fn icon_data(&self) -> NOTIFYICONDATAW {
        NOTIFYICONDATAW { cbSize: size_of::<NOTIFYICONDATAW>() as u32, hWnd: self.window, uID: 1, ..Default::default() }
    }

    fn show_icon(&mut self) {
        let mut data = self.icon_data();
        data.uFlags = NIF_MESSAGE | NIF_ICON | NIF_TIP | NIF_SHOWTIP;
        data.uCallbackMessage = ICON_EVENT;
        let recording = self.session.as_ref().is_some_and(|session| session.capture.is_some());
        let picture = PCWSTR(if recording { 2 } else { 1 } as *const u16);
        unsafe {
            if let Ok(module) = GetModuleHandleW(None) {
                let size = GetSystemMetricsForDpi(SM_CXSMICON, GetDpiForSystem());
                let icon = LoadImageW(Some(module.into()), picture, IMAGE_ICON, size, size, LR_DEFAULTCOLOR);
                data.hIcon = HICON(icon.unwrap_or_default().0);
            }
            wide("SpeechPad", &mut data.szTip);
            self.icon_shown = if self.icon_shown {
                Shell_NotifyIconW(NIM_MODIFY, &data).as_bool()
            } else {
                Shell_NotifyIconW(NIM_ADD, &data).as_bool()
            };
            data.Anonymous.uVersion = NOTIFYICON_VERSION_4;
            let _ = Shell_NotifyIconW(NIM_SETVERSION, &data);
            let _ = DestroyIcon(data.hIcon); // The shell has its own copy.
            // Right after the login the taskbar may not be there yet.
            if self.icon_shown || self.icon_tries >= 30 {
                let _ = KillTimer(Some(self.window), ICON_TIMER);
            } else {
                self.icon_tries += 1;
                SetTimer(Some(self.window), ICON_TIMER, 2000, None);
            }
        }
    }

    fn hide_icon(&mut self) {
        if self.icon_shown {
            let _ = unsafe { Shell_NotifyIconW(NIM_DELETE, &self.icon_data()) };
            self.icon_shown = false;
        }
        let _ = unsafe { KillTimer(Some(self.window), ICON_TIMER) };
    }

    fn balloon(&self, text: &str) {
        let mut data = self.icon_data();
        data.uFlags = NIF_INFO;
        data.dwInfoFlags = NIIF_WARNING;
        wide("SpeechPad", &mut data.szInfoTitle);
        wide(text, &mut data.szInfo);
        let _ = unsafe { Shell_NotifyIconW(NIM_MODIFY, &data) };
    }

    fn take_keys(&mut self) {
        let mut busy = None;
        for Binding { id, name, key, .. } in &self.settings.keys {
            let _ = unsafe { UnregisterHotKey(Some(self.window), *id) };
            let flags = HOT_KEY_MODIFIERS(key.modifiers) | MOD_NOREPEAT;
            if unsafe { RegisterHotKey(Some(self.window), *id, flags, key.code) }.is_err() {
                busy.get_or_insert(name.clone());
            }
        }
        match busy {
            // The program that has just ended may still hold it.
            Some(_) if self.key_tries < 20 => {
                self.key_tries += 1;
                unsafe { SetTimer(Some(self.window), KEYS_TIMER, 150, None) };
            }
            Some(name) => {
                let _ = unsafe { KillTimer(Some(self.window), KEYS_TIMER) };
                self.balloon(&self.settings.texts.busy.replace("{key}", &name));
            }
            None => {
                let _ = unsafe { KillTimer(Some(self.window), KEYS_TIMER) };
            }
        }
    }

    /// Esc stays here until the end of the recording: between two owners a press would get lost.
    fn release_keys(&mut self) {
        self.held = None;
        for Binding { id, .. } in &self.settings.keys {
            let _ = unsafe { UnregisterHotKey(Some(self.window), *id) };
        }
        for timer in [HELD_TIMER, KEYS_TIMER] {
            let _ = unsafe { KillTimer(Some(self.window), timer) };
        }
    }

    fn release_escape(&self) {
        for id in ESCAPES {
            let _ = unsafe { UnregisterHotKey(Some(self.window), id) };
        }
    }

    // Recording ---------------------------------------------------------------------------------

    fn hotkey(&mut self, id: i32) {
        if ESCAPES.contains(&id) {
            return self.stop(CANCEL);
        }
        let Some(binding) = self.settings.keys.iter().find(|known| known.id == id).cloned() else { return };
        match &self.session {
            None => self.begin(Some(binding)),
            Some(session) if session.capture.is_some() && binding.errand.is_none() => self.stop(END),
            Some(_) => {} // The program is on its way.
        }
    }

    /// Turn the microphone on and start the program at the same time.
    /// Start SpeechPad because of a hotkey, or for a recording from the menu of the icon.
    fn begin(&mut self, binding: Option<Binding>) {
        let by_key = binding.is_some();
        // Of our own windows only the menu can be in front.
        let front = unsafe { GetForegroundWindow() };
        let front = if by_key && front != self.window { front.0 as isize } else { 0 };
        let (slot, key, errand) =
            binding.map_or(("hotkey".to_owned(), None, None), |b| (b.slot, Some(b.key), b.errand));
        let held = by_key && self.settings.hold && errand.is_none();
        let header = move |state: &str| {
            format!(r#"{{"slot": "{slot}", "window": {front}, "held": {held}, "state": "{state}"}}"#)
        };
        let Ok(pipe) = Pipe::new() else { return };
        let outbox = Arc::new(Outbox::default());
        let window = self.window.0 as isize;
        let capture = if let Some(errand) = errand {
            outbox.push(crate::session::START, header(errand).as_bytes());
            outbox.close();
            None
        } else {
            let done = move || tell(window, Event::Sound);
            Capture::start(self.settings.microphone.clone(), header, outbox.clone(), done).ok()
        };
        let child = command(&self.program).args(["--handoff", &pipe.token]).spawn();
        let recording = capture.is_some();
        self.session = Some(Session { outbox: outbox.clone(), capture, released: false, leaving: false });
        let Ok(child) = child else { return self.failed(None) };
        std::thread::spawn(move || {
            pipe.serve(child, outbox, |news| tell(window, Event::Pipe(news)));
        });
        if !recording {
            return;
        }
        self.show_icon();
        if self.settings.sound {
            let file = data_folder().join("start.wav"); // The program has drawn it at its first recording.
            if file.exists() {
                let flags = SND_FILENAME | SND_ASYNC | SND_NODEFAULT;
                let _ = unsafe { PlaySoundW(&HSTRING::from(file.as_os_str()), None, flags) };
            }
        }
        if self.settings.escape {
            let held_with = key.map_or(0, |key| key.modifiers);
            for (id, modifiers) in ESCAPES.into_iter().zip([0, held_with]) {
                if id == ESCAPES[0] || modifiers != 0 {
                    let flags = HOT_KEY_MODIFIERS(modifiers) | MOD_NOREPEAT;
                    let _ = unsafe { RegisterHotKey(Some(self.window), id, flags, VK_ESCAPE.0.into()) };
                }
            }
        }
        if let (true, Some(key)) = (held, key) {
            self.held = Some(key.code);
            unsafe { SetTimer(Some(self.window), HELD_TIMER, 15, None) };
        }
    }

    fn stop(&mut self, kind: u8) {
        self.held = None;
        let _ = unsafe { KillTimer(Some(self.window), HELD_TIMER) };
        self.release_escape();
        if let Some(capture) = self.session.as_mut().and_then(|session| session.capture.take()) {
            capture.stop(kind);
            if self.icon_shown {
                self.show_icon();
            }
        }
    }

    /// Give the keys and the place of the icon to the program.
    fn release(&mut self) {
        self.give_back();
        if let Some(session) = &mut self.session {
            session.released = true;
            // After the end of the sound nothing can be added any more, and nothing has to: see `Outbox::close`.
            session.outbox.push(FREE, b"");
        }
    }

    fn failed(&mut self, code: Option<i32>) {
        self.stop(CANCEL);
        let leaving = self.session.take().is_some_and(|session| session.leaving);
        if leaving {
            return unsafe { PostQuitMessage(0) };
        }
        self.take_over();
        let reason = match code {
            Some(ILLEGAL_INSTRUCTION) => self.settings.texts.old_processor.clone(),
            Some(code) if code != 0 => format!("0x{code:X}"),
            _ => String::new(),
        };
        self.balloon(self.settings.texts.failed.replace("{reason}", &reason).trim_end());
    }

    fn news(&mut self, event: Event) {
        match event {
            Event::Child(code) => {
                if self.session.is_none() {
                    self.failed(Some(code));
                }
            }
            Event::Sound => self.stop(END), // A lost device or the longest recording: the red icon goes too.
            Event::Pipe(News::Ready) => self.release(),
            Event::Pipe(News::Stop) => self.stop(END),
            Event::Pipe(News::Done) => unsafe { PostQuitMessage(0) },
            Event::Pipe(News::Gone(code)) => {
                // It closed the pipe: either it runs on without us, or it crashed and we are needed again.
                let released = self.session.as_ref().is_some_and(|session| session.released);
                if released && self.program_runs() {
                    unsafe { PostQuitMessage(0) }
                } else {
                    self.failed(code);
                }
            }
        }
    }

    fn program_runs(&self) -> bool {
        let server = HSTRING::from(server_name(&data_folder()));
        unsafe { WaitNamedPipeW(&server, 1) }.as_bool() || unsafe { GetLastError() } != ERROR_FILE_NOT_FOUND
    }

    // Menu --------------------------------------------------------------------------------------

    fn open(&mut self) {
        if self.session.is_some() {
            return; // It is on its way.
        }
        match command(&self.program).spawn() {
            Ok(child) => self.watch(child),
            Err(_) => self.failed(None),
        }
    }

    fn watch(&self, mut child: Child) {
        let window = self.window.0 as isize;
        std::thread::spawn(move || {
            if let Ok(status) = child.wait()
                && !status.success()
            {
                tell(window, Event::Child(status.code().unwrap_or(-1)));
            }
        });
    }

    /// End everything, also a program that is just starting.
    fn quit(&mut self) {
        self.stop(CANCEL);
        self.give_back();
        match &mut self.session {
            None => unsafe { PostQuitMessage(0) },
            Some(session) => {
                session.leaving = true;
                session.outbox.push(QUIT, b"");
                unsafe { SetTimer(Some(self.window), QUIT_TIMER, 20_000, None) };
            }
        }
    }

    fn timer(&mut self, number: usize) {
        match number {
            HELD_TIMER => {
                let down = self.held.is_some_and(|key| unsafe { GetAsyncKeyState(key as i32) } < 0);
                if !down {
                    self.stop(END);
                }
            }
            ICON_TIMER => self.show_icon(),
            KEYS_TIMER => self.take_keys(),
            REMOVED_TIMER => {
                let _ = unsafe { KillTimer(Some(self.window), REMOVED_TIMER) };
                if !self.program.exists() {
                    unsafe { PostQuitMessage(0) };
                }
            }
            QUIT_TIMER => unsafe { PostQuitMessage(0) },
            _ => {}
        }
    }
}

/// Show the menu. It has its own message loop, so the state must not be borrowed meanwhile.
fn show_menu() {
    let Some((window, texts, recording)) = with(|state| {
        let recording = state.session.as_ref().map(|session| session.capture.is_some());
        (state.window, state.settings.texts.clone(), recording)
    }) else {
        return;
    };
    let choice = unsafe {
        let Ok(menu) = CreatePopupMenu() else { return };
        let grey = |on: bool| if on { MF_STRING } else { MF_STRING | MF_GRAYED };
        let _ = AppendMenuW(menu, MF_STRING, OPEN_ITEM, &HSTRING::from(&texts.open));
        let _ = AppendMenuW(menu, grey(recording.is_none()), START_ITEM, &HSTRING::from(&texts.start));
        let _ = AppendMenuW(menu, grey(recording == Some(true)), STOP_ITEM, &HSTRING::from(&texts.stop));
        let _ = AppendMenuW(menu, MF_SEPARATOR, 0, None);
        let _ = AppendMenuW(menu, MF_STRING, QUIT_ITEM, &HSTRING::from(&texts.quit));
        let mut place = POINT::default();
        let _ = GetCursorPos(&mut place);
        let _ = SetForegroundWindow(window); // Else a click elsewhere does not close the menu.
        let flags = TPM_RETURNCMD | TPM_NONOTIFY | TPM_RIGHTBUTTON;
        let choice = TrackPopupMenuEx(menu, flags.0, place.x, place.y, window, None);
        let _ = DestroyMenu(menu);
        choice.0 as usize
    };
    with(|state| match choice {
        OPEN_ITEM => state.open(),
        START_ITEM if state.session.is_none() => state.begin(None),
        STOP_ITEM => state.stop(END),
        QUIT_ITEM => state.quit(),
        _ => {}
    });
}

extern "system" fn procedure(window: HWND, message: u32, first: WPARAM, second: LPARAM) -> LRESULT {
    match message {
        WM_HOTKEY => {
            with(|state| state.hotkey(first.0 as i32));
        }
        WM_TIMER => {
            with(|state| state.timer(first.0));
        }
        ICON_EVENT => match second.0 as u32 & 0xFFFF {
            WM_CONTEXTMENU => show_menu(),
            NIN_SELECT | NIN_KEYSELECT => {
                with(State::open);
            }
            _ => {}
        },
        NEWS => {
            let event = unsafe { Box::from_raw(second.0 as *mut Event) };
            // A menu that is open does not hold the state, so this always works.
            with(|state| state.news(*event));
        }
        LEAVE => {
            let answer = with(|state| {
                state.give_back();
                if state.session.is_some() {
                    return 2; // The recording goes on; the program asks for it through the pipe.
                }
                unsafe { PostQuitMessage(0) };
                1
            });
            return LRESULT(answer.unwrap_or(0));
        }
        WM_CLOSE | WM_ENDSESSION if message == WM_CLOSE || first.0 != 0 => {
            with(State::give_back);
            unsafe { PostQuitMessage(0) };
        }
        WM_QUERYENDSESSION => return LRESULT(1),
        _ => {
            let shell = with(|state| message == state.taskbar && message != 0);
            if shell == Some(true) {
                with(|state| {
                    // The new taskbar knows nothing of the old icon.
                    if state.icon_shown || state.session.is_none() {
                        state.icon_shown = false;
                        state.icon_tries = 0;
                        state.show_icon();
                    }
                });
            }
            return unsafe { DefWindowProcW(window, message, first, second) };
        }
    }
    LRESULT(0)
}
