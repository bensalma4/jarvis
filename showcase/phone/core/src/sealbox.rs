//! Sealed boxes, the same as sync.mjs `seal`/`unseal`: AES-256-GCM, a fresh 12-byte IV, the JSON value as UTF-8,
//! the AAD bound in, and `{iv, tag, data}` in standard base64.
use aes_gcm::aead::{Aead, KeyInit, Payload};
use aes_gcm::{Aes256Gcm, Nonce};
use base64::{engine::general_purpose::STANDARD as B64, Engine};
use serde_json::{json, Value};

pub fn key_from_b64(s: &str) -> Option<[u8; 32]> {
    B64.decode(s).ok()?.try_into().ok()
}

pub fn seal(key: &[u8; 32], value: &Value, aad: &str) -> Value {
    let mut iv = [0u8; 12];
    getrandom::getrandom(&mut iv).expect("random bytes");
    let plain = serde_json::to_vec(value).expect("json");
    let mut out = Aes256Gcm::new(key.into())
        .encrypt(Nonce::from_slice(&iv), Payload { msg: &plain, aad: aad.as_bytes() })
        .expect("encrypt");
    let tag = out.split_off(out.len() - 16); // the crate appends the tag; the laptop keeps it apart
    json!({ "iv": B64.encode(iv), "tag": B64.encode(tag), "data": B64.encode(out) })
}

/// What seal made; Err if the key or AAD is wrong, anything was changed, or it isn't a box.
pub fn unseal(key: &[u8; 32], sealed: &Value, aad: &str) -> Result<Value, &'static str> {
    let part = |k: &str| sealed.get(k).and_then(Value::as_str).ok_or("not sealed").and_then(|s| B64.decode(s).map_err(|_| "not sealed"));
    let (iv, tag, mut data) = (part("iv")?, part("tag")?, part("data")?);
    if iv.len() != 12 || tag.len() != 16 { return Err("not sealed"); }
    data.extend_from_slice(&tag);
    let plain = Aes256Gcm::new(key.into())
        .decrypt(Nonce::from_slice(&iv), Payload { msg: &data, aad: aad.as_bytes() })
        .map_err(|_| "does not open")?;
    serde_json::from_slice(&plain).map_err(|_| "not json")
}
