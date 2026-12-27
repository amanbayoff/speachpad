//! The microphone through WASAPI: 16 kHz, mono, 16 bits, converted by Windows as in `speechpad/audio.py`.

use crate::session::{LOST, Outbox, SOUND, START, wav};
use std::sync::Arc;
use std::sync::atomic::{AtomicU8, Ordering};
use std::time::{Duration, Instant};
use windows::Win32::Devices::FunctionDiscovery::PKEY_Device_FriendlyName;
use windows::Win32::Foundation::{CloseHandle, HANDLE, WAIT_OBJECT_0};
use windows::Win32::Media::Audio::*;
use windows::Win32::System::Com::{
    CLSCTX_ALL, COINIT_MULTITHREADED, CoCreateInstance, CoInitializeEx, CoTaskMemFree, STGM_READ,
};
use windows::Win32::System::Threading::{CreateEventW, SetEvent, WaitForMultipleObjects};
use windows::core::{Error, Result};

const RATE: u32 = 16_000;
/// A forgotten recording must not fill the memory: the program has the same limit.
const LONGEST: usize = 3600 * RATE as usize * 2;
/// Windows keeps this much for us when the computer is busy. In 100 nanoseconds.
const BUFFER: i64 = 5_000_000;

/// A running recording. The thread owns the device.
pub struct Capture {
    ending: Arc<AtomicU8>,
    wake: Arc<Event>,
}

struct Event(HANDLE);
// An event may be used from every thread.
unsafe impl Send for Event {}
unsafe impl Sync for Event {}
impl Event {
    fn new() -> Result<Self> {
        unsafe { CreateEventW(None, false, false, None) }.map(Self)
    }
}
impl Drop for Event {
    fn drop(&mut self) {
        let _ = unsafe { CloseHandle(self.0) };
    }
}

impl Capture {
    /// Open the microphone in its own thread. `header` describes the recording; `done` is called at the end.
    pub fn start(
        name: String,
        header: impl Fn(&str) -> String + Send + 'static,
        outbox: Arc<Outbox>,
        done: impl FnOnce() + Send + 'static,
    ) -> Result<Self> {
        let capture = Self { ending: Arc::default(), wake: Arc::new(Event::new()?) };
        let (ending, wake) = (capture.ending.clone(), capture.wake.clone());
        std::thread::spawn(move || {
            let begin = || outbox.push(START, header("recording").as_bytes());
            let good = match std::env::var_os("SPEECHPAD_FAKE_MIC") {
                Some(path) => play(&path, &begin, &outbox, &ending, &wake),
                None => record(&name, &begin, &outbox, &ending, &wake),
            };
            match good {
                Ok(kind) => outbox.push(kind, b""),
                // Nothing was recorded: the program tries it itself and says what is wrong.
                Err(_) => outbox.push(START, header("failed").as_bytes()),
            }
            outbox.close();
            done();
        });
        Ok(capture)
    }

    /// End the recording; `kind` is told to the program after the last sound.
    pub fn stop(&self, kind: u8) {
        let _ = self.ending.compare_exchange(0, kind, Ordering::SeqCst, Ordering::SeqCst);
        let _ = unsafe { SetEvent(self.wake.0) };
    }
}

fn play(path: &std::ffi::OsStr, begin: &dyn Fn(), outbox: &Outbox, ending: &AtomicU8, wake: &Event) -> Result<u8> {
    let file = std::fs::read(path).map_err(Error::from)?;
    let samples = wav(&file).unwrap_or_default();
    begin();
    // At once like the test microphone of the program, or at the speed of speech from the moment of the key on.
    let live = std::env::var_os("SPEECHPAD_FAKE_MIC_LIVE").is_some();
    let size = if live { RATE as usize / 100 * 2 } else { samples.len().max(1) };
    let (mut parts, began, mut count) = (samples.chunks(size), Instant::now(), 0u32);
    loop {
        match parts.next() {
            Some(part) => outbox.push(SOUND, part),
            None if live => outbox.push(SOUND, &vec![0; size]),
            None => {}
        }
        count += 1;
        let due = began + Duration::from_millis(10) * count;
        let pause = if live { due.saturating_duration_since(Instant::now()) } else { Duration::from_secs(1) };
        unsafe { WaitForMultipleObjects(&[wake.0], false, pause.as_millis() as u32) };
        match ending.load(Ordering::SeqCst) {
            0 => {}
            kind => return Ok(kind),
        }
    }
}

fn device(name: &str) -> Result<IMMDevice> {
    unsafe {
        let all: IMMDeviceEnumerator = CoCreateInstance(&MMDeviceEnumerator, None, CLSCTX_ALL)?;
        if !name.is_empty() {
            let list = all.EnumAudioEndpoints(eCapture, DEVICE_STATE_ACTIVE)?;
            for index in 0..list.GetCount()? {
                let found = list.Item(index)?;
                if friendly_name(&found).is_ok_and(|text| text == name) {
                    return Ok(found);
                }
            }
        }
        all.GetDefaultAudioEndpoint(eCapture, eMultimedia)
    }
}

fn friendly_name(device: &IMMDevice) -> Result<String> {
    unsafe {
        let value = device.OpenPropertyStore(STGM_READ)?.GetValue(&PKEY_Device_FriendlyName)?;
        let text = windows::Win32::System::Com::StructuredStorage::PropVariantToStringAlloc(&value)?;
        let result = text.to_string().unwrap_or_default();
        CoTaskMemFree(Some(text.0.cast()));
        Ok(result)
    }
}

fn record(name: &str, begin: &dyn Fn(), outbox: &Outbox, ending: &AtomicU8, wake: &Event) -> Result<u8> {
    unsafe {
        CoInitializeEx(None, COINIT_MULTITHREADED).ok()?;
        let client: IAudioClient = device(name)?.Activate(CLSCTX_ALL, None)?;
        let format = WAVEFORMATEX {
            wFormatTag: WAVE_FORMAT_PCM as u16,
            nChannels: 1,
            nSamplesPerSec: RATE,
            nAvgBytesPerSec: RATE * 2,
            nBlockAlign: 2,
            wBitsPerSample: 16,
            cbSize: 0,
        };
        let flags = AUDCLNT_STREAMFLAGS_EVENTCALLBACK
            | AUDCLNT_STREAMFLAGS_AUTOCONVERTPCM
            | AUDCLNT_STREAMFLAGS_SRC_DEFAULT_QUALITY;
        client.Initialize(AUDCLNT_SHAREMODE_SHARED, flags, BUFFER, 0, &format, None)?;
        let ready = Event::new()?;
        client.SetEventHandle(ready.0)?;
        let source: IAudioCaptureClient = client.GetService()?;
        client.Start()?;
        begin();
        let mut total = 0;
        loop {
            let signal = WaitForMultipleObjects(&[wake.0, ready.0], false, 1000);
            let kind = ending.load(Ordering::SeqCst);
            if kind != 0 {
                let _ = client.Stop();
            }
            let read = drain(&source, outbox);
            match (kind, read) {
                (0, Ok(size)) => total += size,
                (0, Err(_)) => return Ok(LOST), // The device was unplugged.
                (kind, _) => return Ok(kind),
            }
            // Without a signal for a second the driver may be gone, and `drain` does not always notice it.
            if signal != WAIT_OBJECT_0 && client.GetCurrentPadding().is_err() {
                return Ok(LOST);
            }
            if total > LONGEST {
                return Ok(crate::session::END);
            }
        }
    }
}

/// Hand over everything that Windows has for us. Returns the number of bytes.
unsafe fn drain(source: &IAudioCaptureClient, outbox: &Outbox) -> Result<usize> {
    let mut total = 0;
    unsafe {
        while source.GetNextPacketSize()? > 0 {
            let (mut data, mut frames, mut flags) = (std::ptr::null_mut(), 0, 0);
            source.GetBuffer(&mut data, &mut frames, &mut flags, None, None)?;
            let size = frames as usize * 2;
            if flags & AUDCLNT_BUFFERFLAGS_SILENT.0 as u32 != 0 || data.is_null() {
                outbox.push(SOUND, &vec![0; size]);
            } else {
                outbox.push(SOUND, std::slice::from_raw_parts(data, size));
            }
            source.ReleaseBuffer(frames)?;
            total += size;
        }
    }
    Ok(total)
}
