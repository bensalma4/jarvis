//! The phone's memory, owned by Rust: a JSON file and the engine (engine.rs) on one thread, so the page, the sync
//! server and the background all change it one at a time. After every change it writes `notify.json`: the
//! reminder notifications that should exist, for the Android service to schedule.

use std::panic::{catch_unwind, AssertUnwindSafe};
use std::path::{Path, PathBuf};
use std::sync::mpsc::{self, Sender};
use std::sync::{Mutex, Once};
use std::time::{SystemTime, UNIX_EPOCH};

use serde_json::{json, Value};

use crate::engine::Engine;

pub const STATE_FILE: &str = "phone-state.json";
pub const NOTIFY_FILE: &str = "notify.json";
pub const ERROR_LOG: &str = "phone-errors.log";
/// A fresh engine every this many operations: a long-lived one is the likeliest place for a slow fault to build up.
pub const ENGINE_OPS: u32 = 500;

// The message of the last panic on any thread (the store's included), for the error log. Earlier hooks still run.
static LAST_PANIC: Mutex<String> = Mutex::new(String::new());
static HOOK: Once = Once::new();
fn record_panics() {
    HOOK.call_once(|| {
        let prev = std::panic::take_hook();
        std::panic::set_hook(Box::new(move |info| {
            if let Ok(mut m) = LAST_PANIC.lock() { *m = info.to_string(); }
            prev(info);
        }));
    });
}
fn last_panic() -> String { LAST_PANIC.lock().map(|m| m.clone()).unwrap_or_default() }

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

struct Inner { dir: PathBuf, engine: Result<Engine, String>, state: String, ops: u32 }

impl Inner {
    /// Appends one line to the error log (kept to its last 200 lines), for the page and for us.
    fn log_error(&self, what: &str) {
        let path = self.dir.join(ERROR_LOG);
        let mut lines: Vec<String> = std::fs::read_to_string(&path).unwrap_or_default().lines().map(String::from).collect();
        lines.push(json!({ "at": now_ms(), "error": what.chars().take(1000).collect::<String>() }).to_string());
        let keep = lines.len().saturating_sub(200);
        let _ = write_atomic(&path, &(lines[keep..].join("\n") + "\n"));
    }

    /// Runs an operation; a panic anywhere inside (the JS engine included) is caught, logged, and answered with a fresh
    /// engine once more. The thread lives on either way, so one bad moment never stops the phone's memory for good.
    fn run_safe(&mut self, op: &str, args: Value) -> Result<Value, String> {
        self.ops += 1;
        if self.ops % ENGINE_OPS == 0 { self.engine = Engine::new(); }
        for attempt in 0..2 {
            match catch_unwind(AssertUnwindSafe(|| self.run(op, args.clone()))) {
                Ok(r) => {
                    if let Err(e) = &r { self.log_error(&format!("{op}: {e}")); }
                    return r;
                }
                Err(_) => {
                    let msg = format!("{op}: panic: {}", last_panic());
                    self.log_error(&msg);
                    self.engine = Engine::new();
                    if attempt == 1 { return Err(msg); }
                }
            }
        }
        unreachable!()
    }

    fn run(&mut self, op: &str, mut args: Value) -> Result<Value, String> {
        if op == "__panic_for_test" { panic!("a test panic"); }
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
        record_panics();
        std::thread::Builder::new().name("phone-store".into()).spawn(move || {
            let state = std::fs::read_to_string(dir.join(STATE_FILE)).unwrap_or_default();
            let mut inner = Inner { dir, engine: Engine::new(), state, ops: 0 };
            if let Err(e) = &inner.engine { inner.log_error(&format!("engine: {e}")); }
            // A new phone gets its id at once, and the notifications file matches the state from the start.
            if inner.run_safe("get", json!({})).is_ok() { let _ = catch_unwind(AssertUnwindSafe(|| inner.notifications())); }
            for job in rx {
                match job {
                    Job::Op { op, args, reply } => { let _ = reply.send(inner.run_safe(&op, args)); }
                    Job::Import { state, reply } => {
                        // once: replaces a fresh store (only its new id), never one already in use
                        let marker = inner.dir.join("imported");
                        let cur: Value = serde_json::from_str(&inner.state).unwrap_or(Value::Null);
                        let fresh = cur["lastSync"].is_null() && cur["events"].as_array().map_or(true, |a| a.is_empty())
                            && cur["memory"]["facts"].as_array().map_or(true, |a| a.is_empty())
                            && cur["memory"]["commitments"].as_array().map_or(true, |a| a.is_empty());
                        let r = if marker.exists() || !state.is_object() || !fresh { Ok(false) } else {
                            inner.state = state.to_string();
                            inner.run_safe("get", json!({})).and_then(|_| {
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
