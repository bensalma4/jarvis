//! JARVIS on the phone: the parts that must match the laptop byte for byte (the laptop side is
//! showcase/tauri/sidecar/sync.mjs and phonelink.mjs). No Tauri here, so it builds and tests anywhere.
pub mod link;
pub mod pairing;
pub mod sealbox;
pub mod server;
