//! Ben writes in Hebrew: the memory must take Hebrew, emoji and mixed text everywhere.
use jarvis_phone_core::store::{now_ms, Store};
use serde_json::json;

#[test]
fn hebrew_and_emoji_everywhere() {
    let d = std::env::temp_dir().join(format!("jarvis-he-{}", std::process::id()));
    let _ = std::fs::remove_dir_all(&d);
    let s = Store::open(&d);
    s.op("addNote", json!({ "text": "תזכיר לי לקנות חלב 🥛 and eggs" })).unwrap();
    s.op("addFact", json!({ "text": "אוהב אספרסו ☕️ בבוקר" })).unwrap();
    s.op("addReminder", json!({ "text": "לשתות מים 💧", "due": now_ms() + 120_000 })).unwrap();
    s.op("addChatSummary", json!({ "text": "On the phone Ben asked: מה המצב? — JARVIS answered: הכל טוב 👍" })).unwrap();
    let body = json!({ "mem": { "device": "0f0f0f0f0f0f", "name": "DESKTOP-ל", "updatedAt": now_ms(),
        "commitments": [{ "id": "c9", "text": "לשלוח חשבונית 🧾", "status": "open", "due": now_ms() + 3_600_000, "createdAt": 1, "kind": "reminder" }],
        "facts": [{ "id": "f9", "text": "סוחר זהב MGC בסשן לונדון", "createdAt": 1 }] },
        "learned": [{ "kind": "habit", "text": "פותח NinjaTrader ב־9 🕘" }], "ack": 0 });
    let r = s.op("sync", json!({ "body": body })).unwrap();
    assert!(r["result"].is_object(), "{r}");
    s.op("addStay", json!({ "start": 1_800_000_000_000u64, "end": 1_800_002_400_000u64, "lat": 32.08, "lon": 34.78 })).unwrap();
    s.op("renamePlace", json!({ "id": "p1", "name": "בית 🏠" })).unwrap();
    drop(s);
    let s2 = Store::open(&d);
    let st = s2.op("get", json!({})).unwrap()["state"].clone();
    assert_eq!(st["places"][0]["name"], "בית 🏠");
    assert!(st.to_string().contains("פותח NinjaTrader ב־9 🕘"), "the laptop's learned text, as sent");
}
