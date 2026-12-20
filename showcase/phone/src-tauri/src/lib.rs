//! JARVIS on the phone: the phone's memory lives here (jarvis-phone-core's store: a file, and the page's own modules
//! running in Rust), so the sync server on port 47833 answers the laptop without the page, in the background or with
//! the app closed (the jarvis-bg service keeps the process alive). Once a minute, location fixes the service recorded
//! become stays. The page shows the memory and changes it through `state_op`. The pairing key and the Claude key stay
//! in this app's private storage; Claude is called from here, so neither key is ever in the page.
use base64::{engine::general_purpose::STANDARD as B64, Engine};
use jarvis_phone_core::{pairing::Pairing, places, sealbox, server::{Handler, Server, PORT}, store::{Store, ERROR_LOG}};
use serde_json::{json, Value};
use std::path::PathBuf;
use std::sync::Arc;
use std::time::Duration;
use tauri::{AppHandle, Emitter, Manager, State};

struct Shared {
    dir: PathBuf,
    app: AppHandle,
    store: Store,
}

impl Shared {
    fn file(&self, name: &str) -> PathBuf { self.dir.join(name) }
    fn write_private(&self, name: &str, text: &str) -> Result<(), String> {
        std::fs::create_dir_all(&self.dir).map_err(|e| e.to_string())?;
        std::fs::write(self.file(name), text).map_err(|e| e.to_string())
    }
    fn read(&self, name: &str) -> Option<String> { std::fs::read_to_string(self.file(name)).ok() }
    fn changed(&self) { let _ = self.app.emit("state-changed", ()); }
}

impl Handler for Shared {
    fn paired(&self) -> Option<(String, [u8; 32])> {
        let v: Value = serde_json::from_str(&self.read("pairing.json")?).ok()?;
        Some((v.get("laptop")?.as_str()?.to_string(), sealbox::key_from_b64(v.get("key")?.as_str()?)?))
    }
    fn phone(&self) -> (String, String) {
        let st = self.store.op("get", json!({})).map(|o| o["state"].clone()).unwrap_or(Value::Null);
        (st["device"].as_str().unwrap_or("").into(), st["name"].as_str().unwrap_or("Phone").into())
    }
    /// Answered from the store: no page needed.
    fn sync(&self, body: Value) -> Result<Value, String> {
        let out = self.store.op("sync", json!({ "body": body }))?;
        self.changed();
        Ok(out["result"].clone())
    }
}

/// The phone's memory and the folder the background service shares files with.
#[tauri::command]
fn state_get(s: State<Arc<Shared>>) -> Result<Value, String> {
    let mut out = s.store.op("get", json!({}))?;
    out["dir"] = json!(s.dir.to_string_lossy());
    Ok(out)
}

/// One change to the memory (engine.rs HOST lists them): returns `{state, result}`.
#[tauri::command]
fn state_op(s: State<Arc<Shared>>, op: String, args: Value) -> Result<Value, String> {
    if op == "sync" { return Err("sync comes from the laptop".into()); }
    s.store.op(&op, args)
}

/// The memory the page kept before this version (its localStorage), taken once.
#[tauri::command]
fn state_import(s: State<Arc<Shared>>, state: Value) -> Result<bool, String> { s.store.import(state) }

/// The last problems the phone's memory had (store.rs writes them), newest last, for Settings.
#[tauri::command]
fn phone_errors(s: State<Arc<Shared>>) -> Vec<Value> {
    let text = s.read(ERROR_LOG).unwrap_or_default();
    let lines: Vec<&str> = text.lines().collect();
    lines[lines.len().saturating_sub(5)..].iter().filter_map(|l| serde_json::from_str(l).ok()).collect()
}

#[tauri::command]
fn phone_info(s: State<Arc<Shared>>) -> Value {
    json!({ "hasKey": s.read("claude.key").map(|k| !k.trim().is_empty()).unwrap_or(false), "paired": s.paired().is_some() })
}

#[tauri::command]
fn pair(s: State<Arc<Shared>>, text: String) -> Result<Value, String> {
    let p = Pairing::read(&text).ok_or("not a JARVIS pairing")?;
    s.write_private("pairing.json", &json!({ "laptop": p.laptop, "name": p.name, "key": B64.encode(p.key) }).to_string())?;
    s.store.op("setLaptop", json!({ "laptop": { "id": p.laptop, "name": p.name } }))
}

#[tauri::command]
fn unpair(s: State<Arc<Shared>>) -> Result<Value, String> {
    let _ = std::fs::remove_file(s.file("pairing.json"));
    s.store.op("setLaptop", json!({ "laptop": null }))
}

#[tauri::command]
fn set_key(s: State<Arc<Shared>>, key: String) -> Result<(), String> {
    let k = key.trim();
    if !k.starts_with("sk-ant-") || k.len() < 30 { return Err("not an Anthropic API key".into()); }
    s.write_private("claude.key", k)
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

/// Once a minute: the service's location fixes become stays (places.rs), and those become named places and events
/// for the laptop (places.mjs).
fn places_loop(shared: Arc<Shared>) {
    std::thread::Builder::new().name("places".into()).spawn(move || loop {
        let stays = places::process(&shared.dir);
        for s in &stays {
            let _ = shared.store.op("addStay", json!({ "start": s.start, "end": s.end, "lat": s.lat, "lon": s.lon }));
        }
        if !stays.is_empty() { shared.changed(); }
        std::thread::sleep(Duration::from_secs(60));
    }).ok();
}

#[cfg_attr(mobile, tauri::mobile_entry_point)]
pub fn run() {
    let mut b = tauri::Builder::default().plugin(tauri_plugin_jarvis_bg::init());
    #[cfg(mobile)]
    { b = b.plugin(tauri_plugin_barcode_scanner::init()); }
    b.setup(|app| {
            let dir = app.path().app_data_dir()?;
            std::fs::create_dir_all(&dir)?;
            let shared = Arc::new(Shared { store: Store::open(&dir), dir, app: app.handle().clone() });
            if let Err(e) = Server::start(&format!("0.0.0.0:{PORT}"), shared.clone()) { eprintln!("sync server: {e}"); }
            places_loop(shared.clone());
            app.manage(shared);
            Ok(())
        })
        .invoke_handler(tauri::generate_handler![state_get, state_op, state_import, phone_errors, phone_info, pair, unpair, set_key, claude])
        .run(tauri::generate_context!())
        .expect("JARVIS on the phone");
}
