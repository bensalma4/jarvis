//! The phone's sync server: the laptop on its hotspot POSTs one sealed request to /jarvis/sync on PORT; the server
//! opens it (link::open_request), answers a hello with the phone's id itself, hands any other body to the Handler and
//! seals its answer. Anything that isn't a request from the paired laptop is dropped without a word.
use crate::link::{self, Seen};
use serde_json::{json, Value};
use std::io::{BufRead, BufReader, Read, Write};
use std::net::{TcpListener, TcpStream};
use std::sync::{Arc, Mutex};
use std::time::{Duration, SystemTime, UNIX_EPOCH};

pub const PORT: u16 = 47833;
const MAX_BODY: usize = 1024 * 1024;

pub trait Handler: Send + Sync + 'static {
    /// The paired laptop's id and the key, or None before pairing.
    fn paired(&self) -> Option<(String, [u8; 32])>;
    /// This phone's id and name.
    fn phone(&self) -> (String, String);
    /// The answer to a sync body (the page merges and answers).
    fn sync(&self, body: Value) -> Result<Value, String>;
}

pub struct Server { port: u16 }

impl Server {
    pub fn start(addr: &str, handler: Arc<dyn Handler>) -> std::io::Result<Server> {
        let listener = TcpListener::bind(addr)?;
        let port = listener.local_addr()?.port();
        let seen = Arc::new(Mutex::new(Seen::default()));
        std::thread::spawn(move || {
            for stream in listener.incoming().flatten() {
                let (h, s) = (handler.clone(), seen.clone());
                std::thread::spawn(move || { let _ = serve(stream, &*h, &s); });
            }
        });
        Ok(Server { port })
    }
    pub fn port(&self) -> u16 { self.port }
}

fn now_ms() -> i64 { SystemTime::now().duration_since(UNIX_EPOCH).map(|d| d.as_millis() as i64).unwrap_or(0) }

fn serve(stream: TcpStream, h: &dyn Handler, seen: &Mutex<Seen>) -> Result<(), &'static str> {
    stream.set_read_timeout(Some(Duration::from_secs(10))).ok();
    stream.set_write_timeout(Some(Duration::from_secs(10))).ok();
    let mut r = BufReader::new(stream.try_clone().map_err(|_| "io")?);
    let mut line = String::new();
    r.read_line(&mut line).map_err(|_| "io")?;
    if !line.starts_with("POST /jarvis/sync ") { return Err("not a sync"); }
    let mut len = 0usize;
    loop {
        let mut h = String::new();
        if r.read_line(&mut h).map_err(|_| "io")? == 0 { return Err("io"); }
        let h = h.trim_end();
        if h.is_empty() { break; }
        if let Some((k, v)) = h.split_once(':') { if k.eq_ignore_ascii_case("content-length") { len = v.trim().parse().map_err(|_| "length")?; } }
    }
    if len == 0 || len > MAX_BODY { return Err("length"); }
    let mut raw = vec![0u8; len];
    r.read_exact(&mut raw).map_err(|_| "io")?;
    let msg: Value = serde_json::from_slice(&raw).map_err(|_| "json")?;
    let (laptop, key) = h.paired().ok_or("not paired")?;
    let (nonce, body) = {
        let mut seen = seen.lock().map_err(|_| "lock")?;
        link::open_request(&key, &laptop, &msg, now_ms(), &mut seen)?
    };
    let (device, name) = h.phone();
    let answer = if body.get("hello") == Some(&Value::Bool(true)) { json!({ "phone": { "device": device, "name": name } }) }
                 else { h.sync(body).map_err(|_| "handler")? };
    let out = serde_json::to_vec(&link::reply(&key, &device, &nonce, &answer, now_ms())).map_err(|_| "json")?;
    let mut w = stream;
    write!(w, "HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: {}\r\nConnection: close\r\n\r\n", out.len()).map_err(|_| "io")?;
    w.write_all(&out).map_err(|_| "io")?;
    Ok(())
}
