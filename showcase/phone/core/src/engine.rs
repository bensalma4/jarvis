//! The page's own modules (`www/state.mjs`, `syncmerge.mjs`, `sync.mjs`, `remind.mjs`) running in Rust, in Boa (a
//! JavaScript engine written in Rust), so the phone's memory and its sync answer work without the page: in the
//! background, with the app closed. The laptop's merge stays the only merge (www/syncmerge.mjs is its copy).
//!
//! One entry point: `run(state_json, op, args_json) -> {state, result}` from `host.mjs` below. The state is a JSON
//! string owned by the caller (see store.rs); an empty string means a phone that has no state yet.

use std::path::Path;
use std::rc::Rc;

use boa_engine::module::{MapModuleLoader, Module};
use boa_engine::{js_string, Context, JsObject, JsValue, NativeFunction, Source};
use boa_engine::builtins::promise::PromiseState;

/// The modules, as the page has them, compiled in.
pub const MODULES: &[(&str, &str)] = &[
    ("syncmerge.mjs", include_str!("../../www/syncmerge.mjs")),
    ("state.mjs", include_str!("../../www/state.mjs")),
    ("sync.mjs", include_str!("../../www/sync.mjs")),
    ("remind.mjs", include_str!("../../www/remind.mjs")),
    ("places.mjs", include_str!("../../www/places.mjs")),
    ("host.mjs", HOST),
];

/// What the page needs from the web platform and Boa doesn't have: UTF-8 encoding (the merge's sha256) and random
/// bytes (new ids), the latter from the operating system through __rand.
const POLYFILLS: &str = r#"
globalThis.TextEncoder ??= class { encode(s) {
  const out = []; s = String(s);
  for (let i = 0; i < s.length; i++) {
    let c = s.codePointAt(i); if (c > 0xffff) i++;
    if (c < 0x80) out.push(c);
    else if (c < 0x800) out.push(0xc0 | (c >> 6), 0x80 | (c & 63));
    else if (c < 0x10000) out.push(0xe0 | (c >> 12), 0x80 | ((c >> 6) & 63), 0x80 | (c & 63));
    else out.push(0xf0 | (c >> 18), 0x80 | ((c >> 12) & 63), 0x80 | ((c >> 6) & 63), 0x80 | (c & 63));
  }
  return new Uint8Array(out);
} };
globalThis.crypto ??= { getRandomValues(a) { const b = __rand(a.length); for (let i = 0; i < a.length; i++) a[i] = b[i]; return a; } };
"#;

/// The operations on the phone's memory. Each gets the state (loaded the page's way) and its arguments, may change
/// the state, and returns a result; the caller keeps the state that comes back.
const HOST: &str = r#"
import * as St from './state.mjs';
import { answerSync } from './sync.mjs';
import { plan } from './remind.mjs';
import { addStay, renamePlace } from './places.mjs';

const OPS = {
  get: () => null,
  addNote: (st, a) => St.addNote(st, a.text, a.now),
  addChatSummary: (st, a) => St.addChatSummary(st, a.text, a.now),
  addFact: (st, a) => St.addFact(st, a.text, a.now),
  addReminder: (st, a) => St.addReminder(st, a.text, a.due, a.now),
  setDone: (st, a) => St.setDone(st, a.id, a.now),
  setLaptop: (st, a) => { st.laptop = a.laptop ?? null; return st.laptop; },
  addStay: (st, a) => addStay(st, a),
  addUsage: (st, a) => St.addUsage(st, a.model, a.usage, a.now),
  renamePlace: (st, a) => renamePlace(st, a.id, a.name),
  sync: (st, a) => answerSync(st, a.body, a.now),
  // the notifications that should exist now; remembers them as scheduled
  notifications: (st, a) => { const p = plan(st.memory.commitments, st.scheduled, a.now); st.scheduled = p.next; return p; },
};

export function run(stateJson, op, argsJson) {
  const storage = { getItem: () => stateJson || null, setItem: () => {} };
  const st = St.load(storage);
  const fn = OPS[op];
  if (!fn) throw new Error(`unknown op ${op}`);
  const result = fn(st, JSON.parse(argsJson || '{}') ?? {});
  return JSON.stringify({ state: st, result: result ?? null });
}
"#;

pub struct Engine {
    ctx: Context,
    run: JsObject,
}

fn err(e: impl std::fmt::Display) -> String { e.to_string() }

impl Engine {
    pub fn new() -> Result<Engine, String> {
        let loader = Rc::new(MapModuleLoader::new());
        let mut ctx = Context::builder().module_loader(loader.clone()).build().map_err(err)?;
        ctx.register_global_callable(js_string!("__rand"), 1, NativeFunction::from_fn_ptr(|_, args, ctx| {
            let n = args.first().cloned().unwrap_or_default().to_u32(ctx)?.min(65_536) as usize;
            let mut b = vec![0u8; n];
            getrandom::getrandom(&mut b).map_err(|e| boa_engine::JsNativeError::error().with_message(e.to_string()))?;
            let arr = boa_engine::object::builtins::JsArray::from_iter(b.into_iter().map(JsValue::from), ctx);
            Ok(arr.into())
        })).map_err(err)?;
        ctx.eval(Source::from_bytes(POLYFILLS)).map_err(err)?;

        let mut host = None;
        for (name, src) in MODULES {
            let path = format!("/www/{name}");
            let m = Module::parse(Source::from_bytes(src).with_path(Path::new(&path)), None, &mut ctx).map_err(|e| format!("{name}: {e}"))?;
            loader.insert(&path, m.clone());
            if *name == "host.mjs" { host = Some(m); }
        }
        let host = host.ok_or("no host module")?;
        let p = host.load_link_evaluate(&mut ctx);
        ctx.run_jobs().map_err(err)?;
        if let PromiseState::Rejected(e) = p.state() {
            return Err(format!("modules didn't load: {}", e.display()));
        }
        let run = host.namespace(&mut ctx).get(js_string!("run"), &mut ctx).map_err(err)?
            .as_object().ok_or("host.run is missing")?.clone();
        Ok(Engine { ctx, run })
    }

    /// Runs one operation: returns the JSON `{state, result}`.
    pub fn run(&mut self, state_json: &str, op: &str, args_json: &str) -> Result<String, String> {
        let args = [JsValue::from(js_string!(state_json)), JsValue::from(js_string!(op)), JsValue::from(js_string!(args_json))];
        let out = self.run.call(&JsValue::undefined(), &args, &mut self.ctx).map_err(|e| format!("{op}: {e}"))?;
        let s = out.to_string(&mut self.ctx).map_err(err)?;
        Ok(s.to_std_string_escaped())
    }
}
