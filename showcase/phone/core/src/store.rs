//! The phone's memory, owned by Rust: a JSON file and the engine (engine.rs) on one thread, so the page, the sync
//! server and the background all change it one at a time. After every change it writes `notify.json`: the
//! reminder notifications that should exist, for the Android service to schedule.

use std::path::{Path, PathBuf};
use std::sync::mpsc::{self, Sender};
use std::time::{SystemTime, UNIX_EPOCH};

use serde_json::{json, Value};

use crate::engine::Engine;

pub const STATE_FILE: &str = "phone-state.json";
pub const NOTIFY_FILE: &str = "notify.json";

enum Job {
    Op { op: String, args: Value, reply: Sender<Result<Value, String>> },
    Import { state: Value, reply: Sender<Result<bool, String>> },
}

#[derive(Clone)]
pub struct Store { tx: Sender<Job> }

pub fn now_ms() -> u64 { SystemTime::now().duration_since(UNIX_EPOCH).map(|d| d.as_millis() as u64).unwrap_or(0) }

fn write_atomic(path: &Path, text: &str) -> std::io::Result<()> {
    if let Some(d) = path.parent() { std::fs::create_dir_all(d)?; }
    let tmp = path.with_extension("tmp");
    std::fs::write(&tmp, text)?;
    std::fs::rename(&tmp, path)
}

struct Inner { dir: PathBuf, engine: Result<Engine, String>, state: String }

impl Inner {
    fn run(&mut self, op: &str, mut args: Value) -> Result<Value, String> {
        let engine = self.engine.as_mut().map_err(|e| e.clone())?;
        if args.get("now").is_none() { if let Some(o) = args.as_object_mut() { o.insert("now".into(), json!(now_ms())); } }
        let out: Value = serde_json::from_str(&engine.run(&self.state, op, &args.to_string())?).map_err(|e| e.to_string())?;
        let next = out["state"].to_string();
        if next != self.state {
            write_atomic(&self.dir.join(STATE_FILE), &next).map_err(|e| e.to_string())?;
            self.state = next;
            if op != "notifications" { self.notifications(); }
        }
        Ok(out)
    }

    /// Re-plans the reminder notifications and writes the full list for the service.
    fn notifications(&mut self) {
        if self.run("notifications", json!({})).is_err() { return; }
        let st: Value = serde_json::from_str(&self.state).unwrap_or(Value::Null);
        let mut list: Vec<Value> = st["scheduled"].as_object().map(|m| m.values().map(|s| json!({
            "id": s["nid"], "at": s["due"], "title": "JARVIS", "body": s["text"] })).collect()).unwrap_or_default();
        list.sort_by_key(|v| v["at"].as_u64().unwrap_or(0));
        let _ = write_atomic(&self.dir.join(NOTIFY_FILE), &Value::Array(list).to_string());
    }
}

impl Store {
    pub fn open(dir: impl Into<PathBuf>) -> Store {
        let dir = dir.into();
        let (tx, rx) = mpsc::channel::<Job>();
        std::thread::Builder::new().name("phone-store".into()).spawn(move || {
            let state = std::fs::read_to_string(dir.join(STATE_FILE)).unwrap_or_default();
            let mut inner = Inner { dir, engine: Engine::new(), state };
            // A new phone gets its id at once, and the notifications file matches the state from the start.
            if inner.run("get", json!({})).is_ok() { inner.notifications(); }
            for job in rx {
                match job {
                    Job::Op { op, args, reply } => { let _ = reply.send(inner.run(&op, args)); }
                    Job::Import { state, reply } => {
                        // once: replaces a fresh store (only its new id), never one already in use
                        let marker = inner.dir.join("imported");
                        let cur: Value = serde_json::from_str(&inner.state).unwrap_or(Value::Null);
                        let fresh = cur["lastSync"].is_null() && cur["events"].as_array().map_or(true, |a| a.is_empty())
                            && cur["memory"]["facts"].as_array().map_or(true, |a| a.is_empty())
                            && cur["memory"]["commitments"].as_array().map_or(true, |a| a.is_empty());
                        let r = if marker.exists() || !state.is_object() || !fresh { Ok(false) } else {
                            inner.state = state.to_string();
                            inner.run("get", json!({})).and_then(|_| {
                                write_atomic(&inner.dir.join(STATE_FILE), &inner.state).map_err(|e| e.to_string())?;
                                inner.notifications(); Ok(true)
                            })
                        };
                        let _ = std::fs::write(&marker, "1");
                        let _ = reply.send(r);
                    }
                }
            }
        }).expect("store thread");
        Store { tx }
    }

    /// Runs an operation (engine.rs HOST): returns `{state, result}`.
    pub fn op(&self, op: &str, args: Value) -> Result<Value, String> {
        let (reply, rx) = mpsc::channel();
        self.tx.send(Job::Op { op: op.into(), args, reply }).map_err(|_| "store stopped".to_string())?;
        rx.recv().map_err(|_| "store stopped".to_string())?
    }

    /// The page's memory from before this store (its localStorage), taken once. False when already taken.
    pub fn import(&self, state: Value) -> Result<bool, String> {
        let (reply, rx) = mpsc::channel();
        self.tx.send(Job::Import { state, reply }).map_err(|_| "store stopped".to_string())?;
        rx.recv().map_err(|_| "store stopped".to_string())?
    }
}
