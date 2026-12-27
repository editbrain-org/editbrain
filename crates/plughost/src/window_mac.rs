//! The window a plugin's own editor goes in, on macOS: not built yet. Its editors embed in
//! an NSView (CLAP's and VST3's Cocoa window types), which the host has no window of its own
//! for, so opening one is refused with that said; CLAP and VST3 plugins are hosted without
//! their editors. The same calls as Linux's window.rs, none of them reachable: no Window is
//! ever made.

use text::tx;
use std::os::fd::RawFd;

use anyhow::{Result, bail};

// Matched by the host's loop (main.rs) as on Linux; nothing here makes either.
#[allow(dead_code)]
pub enum WinEvent {
    /// The person closed it.
    Closed,
    /// The person (or the window manager) gave it a new size.
    Resized(u32, u32),
}

/// No value of it exists: `new` always refuses.
enum Never {}

pub struct Window {
    never: Never,
    pub id: u32,
}

impl Window {
    pub fn new(_title: &str, _w: u32, _h: u32, _transient_for: u32, _resizable: bool) -> Result<Window> {
        bail!(tx!("plugin editor windows are not built on macOS yet"))
    }

    pub fn fd(&self) -> RawFd {
        match self.never {}
    }

    pub fn resize(&mut self, _w: u32, _h: u32, _resizable: bool) {
        match self.never {}
    }

    pub fn raise(&self) {
        match self.never {}
    }

    pub fn events(&mut self) -> Vec<WinEvent> {
        match self.never {}
    }
}
