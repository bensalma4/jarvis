//! The store: one memory for the page, the sync server and the background, kept in a file.
use jarvis_phone_core::store::{now_ms, Store, NOTIFY_FILE, STATE_FILE};
use serde_json::{json, Value};

fn tmp(name: &str) -> std::path::PathBuf {
    let d = std::env::temp_dir().join(format!("jarvis-store-{name}-{}", std::process::id()));
    let _ = std::fs::remove_dir_all(&d); d
}
fn read(d: &std::path::Path, f: &str) -> Value { serde_json::from_str(&std::fs::read_to_string(d.join(f)).unwrap()).unwrap() }

#[test]
fn ops_persist_and_notifications_follow() {
    let d = tmp("ops");
    let s = Store::open(&d);
    let dev = s.op("get", json!({})).unwrap()["state"]["device"].as_str().unwrap().to_string();
    assert_eq!(read(&d, STATE_FILE)["device"], dev.as_str(), "a new phone's id is saved at once");
    assert_eq!(read(&d, NOTIFY_FILE), json!([]));

    let due = now_ms() + 3_600_000;
    let c = s.op("addReminder", json!({ "text": "Drink water", "due": due })).unwrap()["result"].clone();
    let n = read(&d, NOTIFY_FILE);
    assert_eq!(n.as_array().unwrap().len(), 1, "a reminder with a time becomes a notification");
    assert_eq!(n[0]["body"], "Drink water"); assert_eq!(n[0]["at"], due); assert_eq!(n[0]["title"], "JARVIS");
    s.op("setDone", json!({ "id": c["id"] })).unwrap();
    assert_eq!(read(&d, NOTIFY_FILE), json!([]), "done: its notification goes");

    s.op("addNote", json!({ "text": "Idea for the ICT checklist" })).unwrap();
    drop(s);
    let s2 = Store::open(&d);
    let st = s2.op("get", json!({})).unwrap()["state"].clone();
    assert_eq!(st["device"], dev.as_str(), "same phone after a restart");
    assert_eq!(st["events"][0]["text"], "Idea for the ICT checklist");
    assert!(s2.op("nope", json!({})).is_err());
}

#[test]
fn the_pages_old_memory_is_taken_once() {
    let d = tmp("import");
    let s = Store::open(&d);
    s.op("get", json!({})).unwrap();
    let old = json!({ "device": "a1b2c3d4e5f6", "name": "Phone", "memory": { "commitments": [], "facts": [{ "id": "f1", "text": "Likes espresso", "createdAt": 1 }] },
                      "events": [], "seq": 3, "learned": [], "laptop": { "id": "0f0f0f0f0f0f", "name": "DESKTOP" }, "lastSync": 5 });
    assert_eq!(s.import(old.clone()).unwrap(), true);
    let st = s.op("get", json!({})).unwrap()["state"].clone();
    assert_eq!(st["device"], "a1b2c3d4e5f6", "the phone keeps the id the laptop knows");
    assert_eq!(st["memory"]["facts"][0]["text"], "Likes espresso");
    assert_eq!(s.import(json!({ "device": "ffffffffffff" })).unwrap(), false, "only once");
    assert_eq!(read(&d, STATE_FILE)["device"], "a1b2c3d4e5f6");
}

#[test]
fn a_store_in_use_is_never_replaced() {
    let d = tmp("inuse");
    let s = Store::open(&d);
    s.op("addNote", json!({ "text": "x" })).unwrap();
    assert_eq!(s.import(json!({ "device": "a1b2c3d4e5f6" })).unwrap(), false);
}

#[test]
fn stays_become_named_places_without_coordinates_for_the_laptop() {
    let d = tmp("stays");
    let s = Store::open(&d);
    let e = s.op("addStay", json!({ "start": 1_800_000_000_000u64, "end": 1_800_002_400_000u64, "lat": 32.0853, "lon": 34.7818 })).unwrap()["result"].clone();
    assert_eq!(e["kind"], "stay"); assert_eq!(e["place"], "Place 1");
    assert!(!e.to_string().contains("32.08"), "no coordinates in the event: {e}");
    s.op("renamePlace", json!({ "id": "p1", "name": "Home" })).unwrap();
    let e2 = s.op("addStay", json!({ "start": 1_800_010_000_000u64, "end": 1_800_012_000_000u64, "lat": 32.0855, "lon": 34.7819 })).unwrap()["result"].clone();
    assert_eq!(e2["place"], "Home");
}

#[test]
fn a_panic_is_caught_logged_and_the_memory_keeps_working() {
    let d = tmp("panic");
    let s = Store::open(&d);
    s.op("addNote", json!({ "text": "before" })).unwrap();
    let e = s.op("__panic_for_test", json!({})).unwrap_err();
    assert!(e.contains("a test panic"), "{e}");
    assert!(std::fs::read_to_string(d.join(jarvis_phone_core::store::ERROR_LOG)).unwrap().contains("a test panic"), "written down");
    let st = s.op("addNote", json!({ "text": "after" })).unwrap()["state"].clone();
    assert_eq!(st["events"].as_array().unwrap().len(), 2, "the store is still alive, nothing lost");
}
