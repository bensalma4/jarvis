//! A phone for tests/laptop_pass.mjs: the real server with a small handler. Prints the port, then one JSON line per
//! sync body it was given. Args: <pairing text>
use jarvis_phone_core::{pairing::Pairing, server::{Handler, Server}};
use serde_json::{json, Value};
use std::io::Write;
use std::sync::Arc;

struct Test { pairing: Pairing }
impl Handler for Test {
    fn paired(&self) -> Option<(String, [u8; 32])> { Some((self.pairing.laptop.clone(), self.pairing.key)) }
    fn phone(&self) -> (String, String) { ("0a0b0c0d0e0f".into(), "Test phone".into()) }
    fn sync(&self, body: Value) -> Result<Value, String> {
        println!("{}", json!({ "got": body })); std::io::stdout().flush().ok();
        let ack = body.get("ack").and_then(Value::as_i64).unwrap_or(0);
        let events: Vec<Value> = (1..=2).filter(|n| *n > ack).map(|n| json!({ "id": format!("0a0b0c0d0e0f:{n}"), "kind": "note",
            "start": "2026-12-11T10:00:00+02:00", "text": format!("Note {n} from the phone") })).collect();
        Ok(json!({ "phone": { "device": "0a0b0c0d0e0f", "name": "Test phone" }, "mem": null, "events": events }))
    }
}

fn main() {
    let pairing = Pairing::read(&std::env::args().nth(1).expect("pairing text")).expect("a pairing");
    let server = Server::start("127.0.0.1:0", Arc::new(Test { pairing })).expect("listen");
    println!("{}", json!({ "port": server.port() })); std::io::stdout().flush().ok();
    loop { std::thread::park(); }
}
