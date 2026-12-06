# gpu-allocator 0.28.0, with one choice changed

This is the published crate (wgpu-hal's Vulkan memory allocator), used through the
workspace's `[patch.crates-io]`, with one change in `src/vulkan/mod.rs`:

For `MemoryLocation::CpuToGpu` (every buffer the host writes: wgpu's own staging for
`write_buffer` and `write_texture`, and the engine's frame staging buffers), the crate
prefers memory that is both `DEVICE_LOCAL` and `HOST_VISIBLE`, falling back to host
memory only when an allocation fails outright. On a GPU without a resizable BAR that
memory is the BAR1 aperture: 256 MiB on the 2080 Ti, shared by every process on the
machine (the desktop's compositor, Xwayland and the rest hold 40 to 170 MiB of it).
The engine's staging filled the rest, and then the driver's own mappings failed (the
kernel logs `NVRM: dmaAllocMapping_GM107: can't alloc VA space for mapping` and
`NV_ERR_NO_MEMORY`), which the NVIDIA driver reports as the device being lost, in this
process or whichever allocated next. Found Nov 7, 2026, as panel_lifecycle losing the
device every few seconds while BAR1 read 238 of 256 MiB used.

The change: when no `DEVICE_LOCAL | HOST_VISIBLE` heap holds a gibibyte or more
(`small_host_visible_device_memory`), `CpuToGpu` prefers plain host memory
(`HOST_VISIBLE | HOST_COHERENT`). The copy engine reads it over PCIe just as it would
read BAR1 writes; nothing in the engine reads a host-written buffer from a shader. With
a resizable BAR (most of the GPU host-visible) the crate behaves as published.

To take a new version of the crate: copy it here again, apply the same change, and
keep this note.
