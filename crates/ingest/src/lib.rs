//! Ingest: probe, transcode to the house mezzanine, validate, and catalog with a
//! frame index. The only way media reaches the engine.

pub mod bwf;
pub mod camera;
pub mod catalog;
pub mod channels;
pub mod locations;
pub mod mov;
pub mod mxf;
pub mod names;
pub mod peaks;
pub mod plan;
pub mod probe;
pub mod proxy;
pub mod raw;
pub mod validate;
pub mod worker;
