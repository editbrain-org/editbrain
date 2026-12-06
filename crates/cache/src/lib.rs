//! Frame reader, decode thread pool and RAM cache.
//!
//! Compressed frames are left to the OS page cache: with tens of GB of RAM it already
//! keeps recently read media, and `pread` from it costs microseconds. The engine's own
//! cache holds decoded frames, budgeted in bytes.

pub mod clip;
pub mod frames;
pub mod pool;
