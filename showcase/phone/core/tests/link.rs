//! The request rules (link.rs) against a request made by the laptop's phonelink.mjs (tests/fixtures.json).
use jarvis_phone_core::{link, sealbox};
use serde_json::{json, Value};

fn fixtures() -> Value { serde_json::from_str(include_str!("fixtures.json")).unwrap() }

#[test]
fn opens_the_laptops_request_once_and_on_time() {
    let f = fixtures();
    let key = sealbox::key_from_b64(f["key"].as_str().unwrap()).unwrap();
    let now = f["now"].as_i64().unwrap();
    let mut seen = link::Seen::default();
    let (nonce, body) = link::open_request(&key, "a1b2c3d4e5f6", &f["request"], now + 1000, &mut seen).unwrap();
    assert_eq!(nonce, f["requestNonce"].as_str().unwrap());
    assert_eq!(body, json!({"hello": true}));
    assert_eq!(link::open_request(&key, "a1b2c3d4e5f6", &f["request"], now + 2000, &mut seen), Err("replay"));
    let mut fresh = link::Seen::default();
    assert_eq!(link::open_request(&key, "a1b2c3d4e5f6", &f["request"], now + link::SKEW_MS + 1, &mut fresh), Err("bad time"));
    assert_eq!(link::open_request(&key, "ffffffffffff", &f["request"], now, &mut fresh), Err("not the paired laptop"));
    assert!(link::open_request(&[1u8; 32], "a1b2c3d4e5f6", &f["request"], now, &mut fresh).is_err());
}

#[test]
fn the_reply_is_what_the_laptop_expects() {
    let key = [5u8; 32];
    let r = link::reply(&key, "0a0b0c0d0e0f", "n9", &json!({"ok": 1}), 42);
    assert_eq!(r["phone"], "0a0b0c0d0e0f");
    let m = sealbox::unseal(&key, &r["box"], "phone:0a0b0c0d0e0f").unwrap();
    assert_eq!(m, json!({"v": 1, "re": "n9", "at": 42, "body": {"ok": 1}}));
}

#[test]
fn seen_forgets_the_oldest_past_its_cap() {
    let mut s = link::Seen::default();
    for i in 0..(link::SEEN_CAP + 5) { assert!(s.insert(&format!("n{i}"))); }
    assert!(!s.insert(&format!("n{}", link::SEEN_CAP + 4)), "a recent one is still known");
    assert!(s.insert("n0"), "the oldest was let go");
}
