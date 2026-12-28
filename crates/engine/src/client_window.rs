//! A window a client owns and gives the engine to present into, by its id: an X11 window
//! id on Linux, an HWND on Windows (Qt's `winId()` on either). A `Display` is the
//! connection the window is reached through (the X server's; nothing on Windows).

use text::tx;
use anyhow::Result;
use wgpu::rwh::{RawDisplayHandle, RawWindowHandle};

#[cfg(unix)]
pub(crate) struct Display(x11rb::xcb_ffi::XCBConnection);

#[cfg(windows)]
pub(crate) struct Display;

#[cfg(unix)]
fn xid(window: u64) -> Result<u32> {
    u32::try_from(window).map_err(|_| anyhow::anyhow!(tx!("window {window:#x} is not an X11 window id")))
}

impl Display {
    pub(crate) fn connect() -> Result<Display> {
        #[cfg(unix)]
        return Ok(Display(x11rb::xcb_ffi::XCBConnection::connect(None)?.0));
        #[cfg(windows)]
        return Ok(Display);
    }

    /// The window's size, or why it cannot be had (the window is gone).
    pub(crate) fn size(&self, window: u64) -> Result<(u32, u32)> {
        #[cfg(unix)]
        {
            use x11rb::protocol::xproto::ConnectionExt;
            let g = self.0.get_geometry(xid(window)?)?.reply().map_err(|e| match e {
                x11rb::errors::ReplyError::X11Error(x) => anyhow::anyhow!(tx!("it is gone ({kind:?})", kind = x.error_kind)),
                e => anyhow::anyhow!(tx!("the display did not answer: {e}")),
            })?;
            Ok((g.width as u32, g.height as u32))
        }
        #[cfg(windows)]
        return platform::window::client_size(window).map_err(|e| anyhow::anyhow!(tx!("it is gone ({e})")));
    }

    /// The handles wgpu makes a surface on the window from.
    pub(crate) fn handles(&self, window: u64) -> Result<(Option<RawDisplayHandle>, RawWindowHandle)> {
        #[cfg(unix)]
        {
            use wgpu::rwh::{XcbDisplayHandle, XcbWindowHandle};
            let display = XcbDisplayHandle::new(std::ptr::NonNull::new(self.0.get_raw_xcb_connection()), 0);
            let w = XcbWindowHandle::new(std::num::NonZeroU32::new(xid(window)?).ok_or_else(|| anyhow::anyhow!(tx!("window id 0")))?);
            Ok((Some(RawDisplayHandle::Xcb(display)), RawWindowHandle::Xcb(w)))
        }
        #[cfg(windows)]
        {
            use wgpu::rwh::{Win32WindowHandle, WindowsDisplayHandle};
            let hwnd = std::num::NonZeroIsize::new(window as isize).ok_or_else(|| anyhow::anyhow!(tx!("window id 0")))?;
            let mut w = Win32WindowHandle::new(hwnd);
            w.hinstance = Some(platform::window::this_module());
            Ok((Some(RawDisplayHandle::Windows(WindowsDisplayHandle::new())), RawWindowHandle::Win32(w)))
        }
    }
}
