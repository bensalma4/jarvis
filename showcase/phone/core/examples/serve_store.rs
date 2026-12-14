//! A phone for tests/laptop_store.mjs: the real server answering from the real store (the page's modules in Boa).
//! Args: <pairing text> <data dir>. Prints the port, then the store's state after each sync.
use jarvis_phone_core::{pairing::Pairing, server::{Handler, Server}, store::Store};
use serde_json::{json, Value};
use std::io::Write;
use std::sync::Arc;

struct Phone { pairing: Pairing, store: Store }
impl Handler for Phone {
    fn paired(&self) -> Option<(String, [u8; 32])> { Some((self.pairing.laptop.clone(), self.pairing.key)) }
    fn phone(&self) -> (String, String) {
        let st = self.store.op("get", json!({})).map(|o| o["state"].clone()).unwrap_or(Value::Null);
        (st["device"].as_str().unwrap_or("").into(), st["name"].as_str().unwrap_or("Phone").into())
    }
    fn sync(&self, body: Value) -> Result<Value, String> {
        let out = self.store.op("sync", json!({ "body": body }))?;
        println!("{}", json!({ "state": out["state"] })); std::io::stdout().flush().ok();
        Ok(out["result"].clone())
    }
}

fn main() {
    let mut a = std::env::args().skip(1);
    let pairing = Pairing::read(&a.next().expect("pairing text")).expect("a pairing");
    let store = Store::open(a.next().expect("data dir"));
    store.op("addNote", json!({ "text": "Note from the phone" })).expect("note");
    store.op("addFact", json!({ "text": "Parks at the north lot" })).expect("fact");
    let server = Server::start("127.0.0.1:0", Arc::new(Phone { pairing, store })).expect("listen");
    println!("{}", json!({ "port": server.port() })); std::io::stdout().flush().ok();
    loop { std::thread::park(); }
}
