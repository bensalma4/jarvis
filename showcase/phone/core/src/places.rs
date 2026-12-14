//! Location fixes → stays. The Android service appends a fix every few minutes to `fixes.jsonl` (Places on); this
//! turns them into stays (15+ minutes within 150 m of where they started) and deletes them. A stay that hasn't ended
//! yet waits in `fixes-open.jsonl`. Stays go to places.mjs (named places, events for the laptop without coordinates).
use serde_json::{json, Value};
use std::path::Path;

pub const NEAR_M: f64 = 150.0;
pub const MIN_STAY_MS: u64 = 15 * 60_000;
pub const MAX_ACC_M: f64 = 200.0;

#[derive(Clone, Debug, PartialEq)]
pub struct Fix { pub t: u64, pub lat: f64, pub lon: f64, pub acc: f64 }
#[derive(Clone, Debug, PartialEq)]
pub struct Stay { pub start: u64, pub end: u64, pub lat: f64, pub lon: f64 }

pub fn distance(a: (f64, f64), b: (f64, f64)) -> f64 {
    let r = |d: f64| d.to_radians();
    let (dlat, dlon) = (r(b.0 - a.0), r(b.1 - a.1));
    let h = (dlat / 2.0).sin().powi(2) + r(a.0).cos() * r(b.0).cos() * (dlon / 2.0).sin().powi(2);
    2.0 * 6_371_000.0 * h.sqrt().min(1.0).asin()
}

fn centre(c: &[Fix]) -> (f64, f64) {
    let n = c.len() as f64;
    (c.iter().map(|f| f.lat).sum::<f64>() / n, c.iter().map(|f| f.lon).sum::<f64>() / n)
}

/// `open`: the fixes of the stay in progress from last time; `new`: fixes since. Returns the finished stays and the
/// fixes of the one still in progress.
pub fn stays(open: Vec<Fix>, mut new: Vec<Fix>) -> (Vec<Stay>, Vec<Fix>) {
    new.retain(|f| f.acc <= MAX_ACC_M && f.lat.is_finite() && f.lon.is_finite());
    new.sort_by_key(|f| f.t);
    let (mut out, mut cluster) = (Vec::new(), open);
    for f in new {
        if cluster.last().map_or(false, |l| f.t <= l.t) { continue; }                     // already seen
        if cluster.is_empty() || distance(centre(&cluster), (f.lat, f.lon)) <= NEAR_M { cluster.push(f); continue; }
        let (first, last) = (cluster[0].t, cluster[cluster.len() - 1].t);
        if last - first >= MIN_STAY_MS { let (lat, lon) = centre(&cluster); out.push(Stay { start: first, end: last, lat, lon }); }
        cluster = vec![f];
    }
    (out, cluster)
}

fn read_fixes(path: &Path) -> Vec<Fix> {
    std::fs::read_to_string(path).unwrap_or_default().lines().filter_map(|l| {
        let v: Value = serde_json::from_str(l).ok()?;
        Some(Fix { t: v["t"].as_u64()?, lat: v["lat"].as_f64()?, lon: v["lon"].as_f64()?, acc: v["acc"].as_f64().unwrap_or(0.0) })
    }).collect()
}

/// One pass over the files in `dir`: new stays out, fixes used up. The service keeps appending to fixes.jsonl, so it
/// is moved aside first (a fix written meanwhile starts a new file and waits for the next pass).
pub fn process(dir: &Path) -> Vec<Stay> {
    let (incoming, work, open_f) = (dir.join("fixes.jsonl"), dir.join("fixes.work"), dir.join("fixes-open.jsonl"));
    if incoming.exists() && !work.exists() && std::fs::rename(&incoming, &work).is_err() { return vec![]; }
    let (done, open) = stays(read_fixes(&open_f), read_fixes(&work));
    let text: String = open.iter().map(|f| json!({ "t": f.t, "lat": f.lat, "lon": f.lon, "acc": f.acc }).to_string() + "\n").collect();
    let tmp = open_f.with_extension("tmp");
    if std::fs::write(&tmp, text).and_then(|_| std::fs::rename(&tmp, &open_f)).is_ok() { let _ = std::fs::remove_file(&work); }
    done
}
