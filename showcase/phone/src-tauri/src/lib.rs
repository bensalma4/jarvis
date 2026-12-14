//! JARVIS on the phone: starts the sync server (jarvis-phone-core) on port 47833, bridges each sync to the page (an
//! event out, `sync_answer` back), keeps the pairing key and the Claude key in this app's private storage, and calls
//! Claude for the page, so neither key is ever in the page.
use base64::{engine::general_purpose::STANDARD as B64, Engine};
use jarvis_phone_core::{pairing::Pairing, sealbox, server::{Handler, Server, PORT}};
use serde_json::{json, Value};
use std::collections::HashMap;
use std::path::PathBuf;
use std::sync::atomic::{AtomicU64, Ordering};
use std::sync::{mpsc, Arc, Mutex};
use std::time::Duration;
use tauri::{AppHandle, Emitter, Manager, State};

struct Shared {
    dir: PathBuf,
    app: AppHandle,
    phone: Mutex<(String, String)>,
    pending: Mutex<HashMap<u64, mpsc::Sender<Value>>>,
    next: AtomicU64,
}

impl Shared {
    fn file(&self, name: &str) -> PathBuf { self.dir.join(name) }
    fn write_private(&self, name: &str, text: &str) -> Result<(), String> {
        std::fs::create_dir_all(&self.dir).map_err(|e| e.to_string())?;
        std::fs::write(self.file(name), text).map_err(|e| e.to_string())
    }
    fn read(&self, name: &str) -> Option<String> { std::fs::read_to_string(self.file(name)).ok() }
}

impl Handler for Shared {
    fn paired(&self) -> Option<(String, [u8; 32])> {
        let v: Value = serde_json::from_str(&self.read("pairing.json")?).ok()?;
        Some((v.get("laptop")?.as_str()?.to_string(), sealbox::key_from_b64(v.get("key")?.as_str()?)?))
    }
    fn phone(&self) -> (String, String) { self.phone.lock().map(|p| p.clone()).unwrap_or_default() }
    /// The page answers (it holds the phone's memory); if it can't within 8 s (the app is in the background), busy.
    fn sync(&self, body: Value) -> Result<Value, String> {
        let id = self.next.fetch_add(1, Ordering::SeqCst);
        let (tx, rx) = mpsc::channel();
        self.pending.lock().map_err(|e| e.to_string())?.insert(id, tx);
        let _ = self.app.emit("sync-request", json!({ "id": id, "body": body }));
        let answer = rx.recv_timeout(Duration::from_secs(8));
        self.pending.lock().map_err(|e| e.to_string())?.remove(&id);
        let (device, name) = self.phone();
        Ok(answer.unwrap_or_else(|_| json!({ "phone": { "device": device, "name": name }, "busy": true })))
    }
}

#[tauri::command]
fn set_phone(s: State<Arc<Shared>>, device: String, name: String) -> Result<(), String> {
    if device.len() != 12 || !device.chars().all(|c| c.is_ascii_hexdigit()) { return Err("bad id".into()); }
    *s.phone.lock().map_err(|e| e.to_string())? = (device, name.chars().take(60).collect());
    Ok(())
}

#[tauri::command]
fn phone_info(s: State<Arc<Shared>>) -> Value {
    json!({ "hasKey": s.read("claude.key").map(|k| !k.trim().is_empty()).unwrap_or(false), "paired": s.paired().is_some() })
}

#[tauri::command]
fn pair(s: State<Arc<Shared>>, text: String) -> Result<Value, String> {
    let p = Pairing::read(&text).ok_or("not a JARVIS pairing")?;
    s.write_private("pairing.json", &json!({ "laptop": p.laptop, "name": p.name, "key": B64.encode(p.key) }).to_string())?;
    Ok(json!({ "laptop": p.laptop, "name": p.name }))
}

#[tauri::command]
fn unpair(s: State<Arc<Shared>>) -> Result<(), String> {
    let _ = std::fs::remove_file(s.file("pairing.json"));
    Ok(())
}

#[tauri::command]
fn set_key(s: State<Arc<Shared>>, key: String) -> Result<(), String> {
    let k = key.trim();
    if !k.starts_with("sk-ant-") || k.len() < 30 { return Err("not an Anthropic API key".into()); }
    s.write_private("claude.key", k)
}

#[tauri::command]
fn sync_answer(s: State<Arc<Shared>>, id: u64, reply: Value) -> Result<(), String> {
    if let Some(tx) = s.pending.lock().map_err(|e| e.to_string())?.remove(&id) { let _ = tx.send(reply); }
    Ok(())
}

/// One Messages API call for the page; the key is added here.
#[tauri::command]
async fn claude(s: State<'_, Arc<Shared>>, body: Value) -> Result<Value, String> {
    let key = s.read("claude.key").map(|k| k.trim().to_string()).filter(|k| !k.is_empty()).ok_or("no Claude key yet")?;
    let r = reqwest::Client::new()
        .post("https://api.anthropic.com/v1/messages")
        .header("x-api-key", key)
        .header("anthropic-version", "2023-06-01")
        .json(&body)
        .timeout(Duration::from_secs(90))
        .send().await.map_err(|e| format!("no connection ({e})"))?;
    let ok = r.status().is_success();
    let v: Value = r.json().await.map_err(|e| e.to_string())?;
    if ok { Ok(v) } else { Err(v.pointer("/error/message").and_then(Value::as_str).unwrap_or("Claude refused the request").to_string()) }
}

#[cfg_attr(mobile, tauri::mobile_entry_point)]
pub fn run() {
    let mut b = tauri::Builder::default().plugin(tauri_plugin_notification::init());
    #[cfg(mobile)]
    { b = b.plugin(tauri_plugin_barcode_scanner::init()); }
    b.setup(|app| {
            let dir = app.path().app_data_dir()?;
            let shared = Arc::new(Shared { dir, app: app.handle().clone(), phone: Mutex::new((String::new(), "Phone".into())),
                                           pending: Mutex::new(HashMap::new()), next: AtomicU64::new(1) });
            if let Err(e) = Server::start(&format!("0.0.0.0:{PORT}"), shared.clone()) { eprintln!("sync server: {e}"); }
            app.manage(shared);
            Ok(())
        })
        .invoke_handler(tauri::generate_handler![set_phone, phone_info, pair, unpair, set_key, sync_answer, claude])
        .run(tauri::generate_context!())
        .expect("JARVIS on the phone");
}
