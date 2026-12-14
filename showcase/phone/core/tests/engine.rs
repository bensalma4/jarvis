//! The page's modules in Boa give the same answers as in Node (tests/engine_node.mjs prints Node's).
use jarvis_phone_core::engine::Engine;
use serde_json::{json, Value};
use std::process::Command;

fn run(e: &mut Engine, st: &str, op: &str, args: Value) -> (String, Value) {
    let out: Value = serde_json::from_str(&e.run(st, op, &args.to_string()).expect(op)).unwrap();
    (out["state"].to_string(), out["result"].clone())
}

#[test]
fn ops_and_sync_match_node() {
    let mut e = Engine::new().expect("engine");
    let now = 1_800_000_000_000u64;
    // a new phone: an id is made and kept
    let (st0, _) = run(&mut e, "", "get", json!({}));
    let dev = serde_json::from_str::<Value>(&st0).unwrap()["device"].as_str().unwrap().to_string();
    assert_eq!(dev.len(), 12);
    let (st1, _) = run(&mut e, &st0, "get", json!({}));
    assert_eq!(serde_json::from_str::<Value>(&st1).unwrap()["device"], dev.as_str(), "same id");

    // a fixed starting state so Node and Boa can be compared exactly
    let base = json!({ "device": "a1b2c3d4e5f6", "name": "Phone",
        "memory": { "commitments": [{ "id": "c111111111111", "text": "Pay the bill", "status": "open", "due": now + 3_600_000, "createdAt": now - 5000, "remindedAt": null, "kind": "reminder" }],
                    "facts": [{ "id": "f222222222222", "text": "Parks at the north lot", "createdAt": now - 9000 }] },
        "events": [], "seq": 0, "learned": [] }).to_string();
    let (s1, n1) = run(&mut e, &base, "addNote", json!({ "text": "Call the broker", "now": now }));
    assert_eq!(n1["id"], "a1b2c3d4e5f6:1");
    let body = json!({ "mem": { "device": "0f0f0f0f0f0f", "name": "LAPTOP", "updatedAt": now - 1000,
        "commitments": [{ "id": "c333333333333", "text": "Send the invoice", "status": "open", "due": null, "createdAt": now - 70000, "kind": "commitment" }],
        "facts": [] }, "learned": [{ "kind": "habit", "text": "Trades MGC in London" }], "ack": 0 });
    let (s2, reply) = run(&mut e, &s1, "sync", json!({ "body": body, "now": now + 1000 }));
    let (_, plan) = run(&mut e, &s2, "notifications", json!({ "now": now + 2000 }));

    let node = Command::new("node").arg("tests/engine_node.mjs")
        .arg(&base).arg(body.to_string()).arg(now.to_string()).output().expect("node");
    assert!(node.status.success(), "{}", String::from_utf8_lossy(&node.stderr));
    let n: Value = serde_json::from_slice(&node.stdout).unwrap();
    assert_eq!(serde_json::from_str::<Value>(&s2).unwrap(), n["state"], "same state after the sync");
    assert_eq!(reply, n["reply"], "same sync answer");
    assert_eq!(plan, n["plan"], "same notifications");
    assert_eq!(plan["add"][0]["body"], "Pay the bill");
}

#[test]
fn bad_op_is_an_error_not_a_crash() {
    let mut e = Engine::new().unwrap();
    assert!(e.run("", "nope", "{}").is_err());
    assert!(e.run("{not json", "get", "{}").is_ok(), "a broken state file starts fresh (state.mjs load)");
}
