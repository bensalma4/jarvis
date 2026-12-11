//! The pairing the laptop's panel shows as a QR (phonelink.mjs `pairingText`): `jarvis-pair:` + base64url JSON
//! `{v:1, laptop, name, key}`.
use base64::{engine::general_purpose::URL_SAFE_NO_PAD as B64URL, Engine};
use serde_json::Value;

#[derive(Debug, Clone, PartialEq)]
pub struct Pairing {
    pub laptop: String,
    pub name: String,
    pub key: [u8; 32],
}

const PREFIX: &str = "jarvis-pair:";

impl Pairing {
    /// The scanned text, or None if it isn't a JARVIS pairing.
    pub fn read(text: &str) -> Option<Pairing> {
        let raw = B64URL.decode(text.strip_prefix(PREFIX)?.trim_end_matches('=')).ok()?;
        let v: Value = serde_json::from_slice(&raw).ok()?;
        if v.get("v")?.as_u64()? != 1 { return None; }
        let laptop = v.get("laptop")?.as_str()?;
        if laptop.is_empty() || laptop.len() > 16 || !laptop.chars().all(|c| c.is_ascii_hexdigit()) { return None; }
        let key = crate::sealbox::key_from_b64(v.get("key")?.as_str()?)?;
        let name: String = v.get("name").and_then(Value::as_str).unwrap_or("").chars().take(60).collect();
        Some(Pairing { laptop: laptop.to_string(), name, key })
    }
}
