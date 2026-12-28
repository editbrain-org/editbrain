//! The window a plugin's own editor goes in, on Windows (docs/windows.md, "Audio plugins on
//! Windows"): a top-level window of the host process's, named for the plugin, shown without
//! taking the focus (not owned by editbrain's window, as it is on Linux: see `Window::new`); the editor is put in it as a
//! child (CLAP_WINDOW_API_WIN32, VST3's HWND). Closing it is said back, not done (the host
//! closes the editor first, then the window); a new size is said back as Linux's are.
//! Its messages, and the editor's, run when the host pumps them (`pump`).

use text::tx;
use std::cell::RefCell;

use anyhow::{Result, bail};
use windows_sys::Win32::Foundation::{HWND, LPARAM, LRESULT, RECT, WPARAM};
use windows_sys::Win32::System::LibraryLoader::GetModuleHandleW;
use windows_sys::Win32::UI::WindowsAndMessaging::{
    AdjustWindowRectEx, CS_HREDRAW, CS_VREDRAW, CreateWindowExW, DefWindowProcW, DestroyWindow, DispatchMessageW, GWL_STYLE, GetWindowLongPtrW, IDC_ARROW, LoadCursorW, MSG, PM_REMOVE,
    PeekMessageW, RegisterClassW, HWND_TOP, SW_SHOWNOACTIVATE, SWP_NOACTIVATE, SWP_NOMOVE, SWP_NOSIZE, SWP_NOZORDER, SetWindowLongPtrW, SetWindowPos, ShowWindow, TranslateMessage, WM_CLOSE, WM_SIZE, WNDCLASSW,
    WS_CAPTION, WS_MAXIMIZEBOX, WS_MINIMIZEBOX, WS_OVERLAPPEDWINDOW, WS_SYSMENU, WS_THICKFRAME,
};

pub enum WinEvent {
    /// The person closed it.
    Closed,
    /// The person gave it a new size (its inside).
    Resized(u32, u32),
}

thread_local! {
    /// What each window's messages said, by window, until its owner asks (`events`).
    static SAID: RefCell<Vec<(HWND, WinEvent)>> = const { RefCell::new(Vec::new()) };
}

fn wide(s: &str) -> Vec<u16> {
    s.encode_utf16().chain(Some(0)).collect()
}

const CLASS: &str = "editbrain-plugin";

unsafe extern "system" fn proc_(h: HWND, m: u32, w: WPARAM, l: LPARAM) -> LRESULT {
    match m {
        // Said back; the host closes the editor, then the window.
        WM_CLOSE => {
            SAID.with(|s| s.borrow_mut().push((h, WinEvent::Closed)));
            0
        }
        WM_SIZE => {
            let (cw, ch) = ((l & 0xffff) as u32, ((l >> 16) & 0xffff) as u32);
            if cw > 0 && ch > 0 {
                SAID.with(|s| s.borrow_mut().push((h, WinEvent::Resized(cw, ch))));
            }
            // SAFETY: the default handling of the message.
            unsafe { DefWindowProcW(h, m, w, l) }
        }
        // SAFETY: the default handling of any other message.
        _ => unsafe { DefWindowProcW(h, m, w, l) },
    }
}

/// The window messages waiting on this thread run: the editor's and its window's.
pub fn pump() {
    // SAFETY: this thread's own message queue; the message is written by PeekMessageW.
    unsafe {
        let mut msg: MSG = std::mem::zeroed();
        while PeekMessageW(&mut msg, std::ptr::null_mut(), 0, 0, PM_REMOVE) != 0 {
            TranslateMessage(&msg);
            DispatchMessageW(&msg);
        }
    }
}

pub struct Window {
    hwnd: HWND,
    /// Its handle as the engine and the editor are told it.
    pub id: u32,
    size: (u32, u32),
}

fn style(resizable: bool) -> u32 {
    if resizable { WS_OVERLAPPEDWINDOW & !WS_MAXIMIZEBOX & !WS_MINIMIZEBOX } else { WS_CAPTION | WS_SYSMENU }
}

/// The outer size for an inside of `w` by `h` with `style`.
fn outer(w: u32, h: u32, style: u32) -> (i32, i32) {
    let mut r = RECT { left: 0, top: 0, right: w as i32, bottom: h as i32 };
    // SAFETY: r is written.
    unsafe { AdjustWindowRectEx(&mut r, style, 0, 0) };
    (r.right - r.left, r.bottom - r.top)
}

impl Window {
    /// Its inside `w` by `h`, owned by window `transient_for` (editbrain's main window, 0
    /// for none).
    pub fn new(title: &str, w: u32, h: u32, transient_for: u32, resizable: bool) -> Result<Window> {
        let (w, h) = (w.max(64), h.max(48));
        let class = wide(CLASS);
        // SAFETY: the class is registered once a process (a second time fails, harmlessly);
        // the window is made on this thread, which pumps its messages.
        unsafe {
            let module = GetModuleHandleW(std::ptr::null());
            let wc = WNDCLASSW {
                style: CS_HREDRAW | CS_VREDRAW,
                lpfnWndProc: Some(proc_),
                hInstance: module,
                hCursor: LoadCursorW(std::ptr::null_mut(), IDC_ARROW),
                lpszClassName: class.as_ptr(),
                ..std::mem::zeroed()
            };
            RegisterClassW(&wc);
            let st = style(resizable);
            let (ow, oh) = outer(w, h, st);
            // No owner: a window owned by one of another process ties the two processes'
            // input together, so the shell, waiting on the engine while this opens (or busy
            // later), would hold this window up and this it (found: opening it waited the
            // engine's 20 s for an answer). `transient_for` only says which window it belongs
            // with; it is shown without taking the focus from it, as a menu opens.
            let _ = transient_for;
            let hwnd = CreateWindowExW(0, class.as_ptr(), wide(title).as_ptr(), st, 100, 100, ow, oh, std::ptr::null_mut(), std::ptr::null_mut(), module, std::ptr::null());
            if hwnd.is_null() {
                bail!(tx!("no window for the plugin's editor: {why}", why = std::io::Error::last_os_error()));
            }
            ShowWindow(hwnd, SW_SHOWNOACTIVATE);
            Ok(Window { hwnd, id: hwnd as usize as u32, size: (w, h) })
        }
    }

    /// The editor asked for a new size (its inside).
    pub fn resize(&mut self, w: u32, h: u32, resizable: bool) {
        self.size = (w, h);
        let st = style(resizable);
        // SAFETY: our own window.
        unsafe {
            let had = GetWindowLongPtrW(self.hwnd, GWL_STYLE) as u32;
            let keep = had & !(WS_OVERLAPPEDWINDOW | WS_THICKFRAME);
            SetWindowLongPtrW(self.hwnd, GWL_STYLE, (keep | st) as isize);
            let (ow, oh) = outer(w, h, st);
            SetWindowPos(self.hwnd, std::ptr::null_mut(), 0, 0, ow, oh, SWP_NOMOVE | SWP_NOZORDER);
        }
    }

    /// Brought to the top, not activated (activating it would wait on the shell, see `new`).
    pub fn raise(&self) {
        // SAFETY: our own window.
        unsafe { SetWindowPos(self.hwnd, HWND_TOP, 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE) };
    }

    /// What happened to it since last asked.
    pub fn events(&mut self) -> Vec<WinEvent> {
        let mine = SAID.with(|s| {
            let mut s = s.borrow_mut();
            let (mine, rest): (Vec<_>, Vec<_>) = s.drain(..).partition(|(h, _)| *h == self.hwnd);
            *s = rest;
            mine
        });
        let mut out = Vec::new();
        for (_, ev) in mine {
            match ev {
                WinEvent::Resized(w, h) if (w, h) == self.size => {}
                WinEvent::Resized(w, h) => {
                    self.size = (w, h);
                    out.push(WinEvent::Resized(w, h));
                }
                e => out.push(e),
            }
        }
        out
    }
}

impl Drop for Window {
    fn drop(&mut self) {
        // SAFETY: our own window, destroyed once.
        unsafe { DestroyWindow(self.hwnd) };
    }
}
