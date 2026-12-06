//! Windows other processes own, by the id a client gives (Qt's `winId()`): on Windows an
//! HWND. (On X11 a window is reached through the X server, which the engine does itself.)

/// The size of window `window`'s client area, or why it can't be had (it is gone).
#[cfg(windows)]
pub fn client_size(window: u64) -> std::io::Result<(u32, u32)> {
    use windows_sys::Win32::Foundation::RECT;
    use windows_sys::Win32::UI::WindowsAndMessaging::{GetClientRect, IsWindow};
    let hwnd = window as usize as *mut core::ffi::c_void;
    let mut r = RECT { left: 0, top: 0, right: 0, bottom: 0 };
    // SAFETY: both take any value as a window handle and fail for one that isn't.
    unsafe {
        if IsWindow(hwnd) == 0 {
            return Err(std::io::Error::new(std::io::ErrorKind::NotFound, "no such window"));
        }
        if GetClientRect(hwnd, &mut r) == 0 {
            return Err(std::io::Error::last_os_error());
        }
    }
    Ok(((r.right - r.left).max(0) as u32, (r.bottom - r.top).max(0) as u32))
}

/// This process's module handle (HINSTANCE), which a Vulkan surface on a window is made
/// with besides the window's handle; any process's window can be presented into with it.
#[cfg(windows)]
pub fn this_module() -> std::num::NonZeroIsize {
    use windows_sys::Win32::System::LibraryLoader::GetModuleHandleW;
    // SAFETY: a null name asks for the executable's own module, which is always loaded.
    let h = unsafe { GetModuleHandleW(std::ptr::null()) };
    std::num::NonZeroIsize::new(h as isize).expect("the executable's own module handle")
}

/// `bgra` (B, G, R, A bytes, rows top to bottom, `size` pixels) drawn into window
/// `window`'s client area at its top left, by GDI: no GPU, nothing of the caller's left
/// in the window, which may be hidden, shown or destroyed meanwhile at no cost.
#[cfg(windows)]
pub fn blit(window: u64, size: (u32, u32), bgra: &[u8]) -> std::io::Result<()> {
    use windows_sys::Win32::Graphics::Gdi::{BI_RGB, BITMAPINFO, BITMAPINFOHEADER, DIB_RGB_COLORS, GetDC, ReleaseDC, SetDIBitsToDevice};
    let (w, h) = size;
    if w == 0 || h == 0 || bgra.len() < (w * h * 4) as usize {
        return Err(std::io::Error::new(std::io::ErrorKind::InvalidInput, "a picture smaller than its size"));
    }
    let hwnd = window as usize as *mut core::ffi::c_void;
    let mut info: BITMAPINFO = unsafe { std::mem::zeroed() };
    info.bmiHeader = BITMAPINFOHEADER {
        biSize: std::mem::size_of::<BITMAPINFOHEADER>() as u32,
        biWidth: w as i32,
        biHeight: -(h as i32), // top-down rows
        biPlanes: 1,
        biBitCount: 32,
        biCompression: BI_RGB,
        ..unsafe { std::mem::zeroed() }
    };
    // SAFETY: the DC is the window's, released after; the bits are as many as described.
    unsafe {
        let dc = GetDC(hwnd);
        if dc.is_null() {
            return Err(std::io::Error::new(std::io::ErrorKind::NotFound, "no such window"));
        }
        let lines = SetDIBitsToDevice(dc, 0, 0, w, h, 0, 0, 0, h, bgra.as_ptr().cast(), &info, DIB_RGB_COLORS);
        ReleaseDC(hwnd, dc);
        if lines == 0 {
            return Err(std::io::Error::last_os_error());
        }
    }
    Ok(())
}
