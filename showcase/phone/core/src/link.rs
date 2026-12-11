//! One request from the laptop and the phone's answer, as phonelink.mjs `request`/`openRequest`/`reply`: the box is
//! bound to the laptop's id, stamped within SKEW_MS of now, and its nonce is accepted once.
use crate::sealbox::{seal, unseal};
use serde_json::{json, Value};
use std::collections::{HashSet, VecDeque};

pub const SKEW_MS: i64 = 120_000;
pub const SEEN_CAP: usize = 2000;

/// Nonces already answered (the most recent SEEN_CAP; older ones are past SKEW_MS anyway).
#[derive(Default)]
pub struct Seen { set: HashSet<String>, order: VecDeque<String> }

impl Seen {
    /// false if it was seen before.
    pub fn insert(&mut self, nonce: &str) -> bool {
        if self.set.contains(nonce) { return false; }
        self.set.insert(nonce.to_string());
        self.order.push_back(nonce.to_string());
        while self.order.len() > SEEN_CAP { if let Some(old) = self.order.pop_front() { self.set.remove(&old); } }
        true
    }
}

/// The request's (nonce, body), or why it was refused.
pub fn open_request(key: &[u8; 32], laptop: &str, msg: &Value, now_ms: i64, seen: &mut Seen) -> Result<(String, Value), &'static str> {
    if msg.get("laptop").and_then(Value::as_str) != Some(laptop) { return Err("not the paired laptop"); }
    let m = unseal(key, msg.get("box").ok_or("not sealed")?, &format!("laptop:{laptop}"))?;
    let at = m.get("at").and_then(Value::as_f64).ok_or("bad time")? as i64;
    if (now_ms - at).abs() > SKEW_MS { return Err("bad time"); }
    let nonce = m.get("nonce").and_then(Value::as_str).filter(|n| !n.is_empty() && n.len() <= 64).ok_or("no nonce")?;
    if !seen.insert(nonce) { return Err("replay"); }
    Ok((nonce.to_string(), m.get("body").cloned().unwrap_or(Value::Null)))
}

/// The phone's answer to one request (its nonce), with the phone's id bound in.
pub fn reply(key: &[u8; 32], phone: &str, nonce: &str, body: &Value, now_ms: i64) -> Value {
    json!({ "phone": phone, "box": seal(key, &json!({ "v": 1, "re": nonce, "at": now_ms, "body": body }), &format!("phone:{phone}")) })
}
