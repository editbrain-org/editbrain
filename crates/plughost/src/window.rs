//! The window a plugin's own editor goes in: an X11 top-level window of the host
//! process's (x11rb, MIT OR Apache-2.0), floating, kept above editbrain's main window
//! (WM_TRANSIENT_FOR) and named for the plugin; the plugin's editor is put in it as a
//! child (the editors on Linux embed in a window they are given). Closing it is said
//! back; the plugin asking for a new size gets it.

use text::tx;
use std::os::fd::{AsRawFd, RawFd};

use anyhow::{Context, Result};
use x11rb::connection::Connection;
use x11rb::protocol::Event;
use x11rb::protocol::xproto::{AtomEnum, ChangeWindowAttributesAux, ConfigureWindowAux, ConnectionExt, CreateWindowAux, EventMask, PropMode, WindowClass};
use x11rb::rust_connection::RustConnection;
use x11rb::wrapper::ConnectionExt as _;

pub enum WinEvent {
    /// The person closed it.
    Closed,
    /// The person (or the window manager) gave it a new size.
    Resized(u32, u32),
}

pub struct Window {
    conn: RustConnection,
    pub id: u32,
    delete: u32,
    size: (u32, u32),
}

impl Window {
    pub fn new(title: &str, w: u32, h: u32, transient_for: u32, resizable: bool) -> Result<Window> {
        let (conn, screen) = x11rb::connect(None).context(tx!("no X display for the plugin's window (DISPLAY)"))?;
        let root = conn.setup().roots[screen].root;
        let id = conn.generate_id()?;
        let (w, h) = (w.max(64), h.max(48));
        conn.create_window(
            x11rb::COPY_DEPTH_FROM_PARENT,
            id,
            root,
            0,
            0,
            w as u16,
            h as u16,
            0,
            WindowClass::INPUT_OUTPUT,
            x11rb::COPY_FROM_PARENT,
            &CreateWindowAux::new().background_pixel(conn.setup().roots[screen].black_pixel).event_mask(EventMask::STRUCTURE_NOTIFY),
        )?;
        let atom = |name: &str| -> Result<u32> { Ok(conn.intern_atom(false, name.as_bytes())?.reply()?.atom) };
        let (protocols, delete, utf8, net_name) = (atom("WM_PROTOCOLS")?, atom("WM_DELETE_WINDOW")?, atom("UTF8_STRING")?, atom("_NET_WM_NAME")?);
        conn.change_property32(PropMode::REPLACE, id, protocols, AtomEnum::ATOM, &[delete])?;
        conn.change_property8(PropMode::REPLACE, id, AtomEnum::WM_NAME, AtomEnum::STRING, title.as_bytes())?;
        conn.change_property8(PropMode::REPLACE, id, net_name, utf8, title.as_bytes())?;
        // Its class the shell's (RESOURCE_NAME, as the checks set it, so a window manager
        // rule for the checks' windows takes it too), else editbrain-plugin.
        let class = std::env::var("RESOURCE_NAME").ok().filter(|r| !r.is_empty()).unwrap_or_else(|| "editbrain-plugin".into());
        conn.change_property8(PropMode::REPLACE, id, AtomEnum::WM_CLASS, AtomEnum::STRING, format!("{class}\0{class}\0").as_bytes())?;
        if transient_for != 0 {
            conn.change_property32(PropMode::REPLACE, id, AtomEnum::WM_TRANSIENT_FOR, AtomEnum::WINDOW, &[transient_for])?;
        }
        // A dialog: window managers float it.
        let (wtype, dialog) = (atom("_NET_WM_WINDOW_TYPE")?, atom("_NET_WM_WINDOW_TYPE_DIALOG")?);
        conn.change_property32(PropMode::REPLACE, id, wtype, AtomEnum::ATOM, &[dialog])?;
        let win = Window { conn, id, delete, size: (w, h) };
        win.hints(w, h, resizable)?;
        win.conn.map_window(id)?;
        win.conn.flush()?;
        Ok(win)
    }

    /// WM_NORMAL_HINTS: its size fixed unless the editor can be resized.
    fn hints(&self, w: u32, h: u32, resizable: bool) -> Result<()> {
        // flags: PSize (8) | PMinSize (16) | PMaxSize (32 when fixed)
        let mut v = [0u32; 18];
        v[0] = 8 | 16 | if resizable { 0 } else { 32 };
        v[3] = w;
        v[4] = h;
        v[5] = if resizable { 64 } else { w };
        v[6] = if resizable { 48 } else { h };
        v[7] = w;
        v[8] = h;
        self.conn.change_property32(PropMode::REPLACE, self.id, AtomEnum::WM_NORMAL_HINTS, AtomEnum::WM_SIZE_HINTS, &v)?;
        Ok(())
    }

    pub fn fd(&self) -> RawFd {
        self.conn.stream().as_raw_fd()
    }

    /// The editor asked for a new size.
    pub fn resize(&mut self, w: u32, h: u32, resizable: bool) {
        self.size = (w, h);
        let _ = self.hints(w, h, resizable);
        let _ = self.conn.configure_window(self.id, &ConfigureWindowAux::new().width(w).height(h));
        let _ = self.conn.flush();
    }

    pub fn raise(&self) {
        let _ = self.conn.change_window_attributes(self.id, &ChangeWindowAttributesAux::new());
        let _ = self.conn.configure_window(self.id, &ConfigureWindowAux::new().stack_mode(x11rb::protocol::xproto::StackMode::ABOVE));
        let _ = self.conn.flush();
    }

    /// What happened to it since last asked.
    pub fn events(&mut self) -> Vec<WinEvent> {
        let mut out = Vec::new();
        while let Ok(Some(ev)) = self.conn.poll_for_event() {
            match ev {
                Event::ClientMessage(m) if m.data.as_data32()[0] == self.delete => out.push(WinEvent::Closed),
                Event::ConfigureNotify(c) if c.window == self.id && (c.width as u32, c.height as u32) != self.size => {
                    self.size = (c.width as u32, c.height as u32);
                    out.push(WinEvent::Resized(self.size.0, self.size.1));
                }
                _ => {}
            }
        }
        out
    }
}

impl Drop for Window {
    fn drop(&mut self) {
        let _ = self.conn.destroy_window(self.id);
        let _ = self.conn.flush();
    }
}
