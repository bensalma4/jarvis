//! The phone's boxes and pairing against what the laptop's own code made (tests/fixtures.json, from tests/fixtures.mjs).
use jarvis_phone_core::{pairing::Pairing, sealbox};
use serde_json::{json, Value};

fn fixtures() -> Value {
    serde_json::from_str(include_str!("fixtures.json")).unwrap()
}
fn key(f: &Value) -> [u8; 32] {
    sealbox::key_from_b64(f["key"].as_str().unwrap()).unwrap()
}

#[test]
fn opens_the_laptops_boxes() {
    let f = fixtures();
    for b in f["boxes"].as_array().unwrap() {
        let v = sealbox::unseal(&key(&f), &b["box"], b["aad"].as_str().unwrap()).unwrap();
        assert_eq!(v, b["value"]);
    }
}

#[test]
fn refuses_a_changed_box_or_the_wrong_aad_or_key() {
    let f = fixtures();
    let b = &f["boxes"][0];
    assert!(sealbox::unseal(&key(&f), &b["box"], "laptop:000000000000").is_err());
    assert!(sealbox::unseal(&[9u8; 32], &b["box"], b["aad"].as_str().unwrap()).is_err());
    let mut changed = b["box"].clone();
    let mut data = changed["data"].as_str().unwrap().to_string();
    data.replace_range(0..1, if data.starts_with('A') { "B" } else { "A" });
    changed["data"] = json!(data);
    assert!(sealbox::unseal(&key(&f), &changed, b["aad"].as_str().unwrap()).is_err());
    assert!(sealbox::unseal(&key(&f), &json!({"iv": 1}), "x").is_err());
}

#[test]
fn seals_what_opens_again_with_fresh_ivs() {
    let k = [3u8; 32];
    let v = json!({"text": "שלום", "n": 1});
    let a = sealbox::seal(&k, &v, "phone:0a0b0c0d0e0f");
    let b = sealbox::seal(&k, &v, "phone:0a0b0c0d0e0f");
    assert_ne!(a["iv"], b["iv"]);
    assert_eq!(sealbox::unseal(&k, &a, "phone:0a0b0c0d0e0f").unwrap(), v);
}

#[test]
fn reads_the_panels_pairing_text() {
    let f = fixtures();
    let p = Pairing::read(f["pairing"].as_str().unwrap()).unwrap();
    assert_eq!(p.laptop, "a1b2c3d4e5f6");
    assert_eq!(p.name, "Ben-Laptop");
    assert_eq!(p.key, key(&f));
    assert!(Pairing::read("jarvis-pair:!!").is_none());
    assert!(Pairing::read("https://example.com").is_none());
    assert!(Pairing::read("").is_none());
}
