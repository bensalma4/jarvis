//! Fixes → stays, with a recorded day: home, a drive, the office, a short coffee stop, home again.
use jarvis_phone_core::places::{distance, process, stays, Fix, MIN_STAY_MS};

const M: u64 = 60_000;
fn fix(t: u64, lat: f64, lon: f64) -> Fix { Fix { t, lat, lon, acc: 30.0 } }

fn day() -> Vec<Fix> {
    let mut v = vec![];
    for i in 0..12 { v.push(fix(i * 5 * M, 32.0853 + (i % 3) as f64 * 0.0002, 34.7818)); }      // home 55 min, jitter ~20 m
    for i in 0..6 { v.push(fix(60 * M + i * 2 * M, 32.08 - i as f64 * 0.003, 34.79)); }         // driving
    for i in 0..30 { v.push(fix(80 * M + i * 5 * M, 32.0700, 34.7900 + (i % 2) as f64 * 0.0003)); } // office 2.5 h
    for i in 0..2 { v.push(fix(240 * M + i * 5 * M, 32.0600, 34.8000)); }                     // coffee 5 min: no stay
    for i in 0..4 { v.push(fix(260 * M + i * 5 * M, 32.0853, 34.7818)); }                     // home, still there
    v
}

#[test]
fn a_day_becomes_stays() {
    let (s, open) = stays(vec![], day());
    assert_eq!(s.len(), 2, "{s:?}");
    assert_eq!((s[0].start, s[0].end), (0, 55 * M));
    assert!(distance((s[0].lat, s[0].lon), (32.0855, 34.7818)) < 40.0);
    assert_eq!((s[1].start, s[1].end), (80 * M, 225 * M));
    assert_eq!(open.len(), 4, "home again: still in progress");
    assert!(s.iter().all(|x| x.end - x.start >= MIN_STAY_MS));
}

#[test]
fn passes_in_pieces_give_the_same_stays() {
    let all = day();
    let (mut got, mut open) = (vec![], vec![]);
    for chunk in all.chunks(7) { let (s, o) = stays(open, chunk.to_vec()); got.extend(s); open = o; }
    assert_eq!(got, stays(vec![], all).0);
    let (again, _) = stays(open.clone(), open.clone());
    assert!(again.is_empty(), "fixes seen twice don't make stays");
}

#[test]
fn poor_fixes_are_ignored() {
    let mut v = day();
    v.insert(5, Fix { t: 5 * M * 1 + 1, lat: 33.0, lon: 35.0, acc: 1500.0 });                // a wild cell-tower fix
    assert_eq!(stays(vec![], v).0.len(), 2);
}

#[test]
fn files_are_used_up() {
    let d = std::env::temp_dir().join(format!("jarvis-places-{}", std::process::id()));
    let _ = std::fs::remove_dir_all(&d); std::fs::create_dir_all(&d).unwrap();
    let lines: String = day().iter().map(|f| format!("{{\"t\":{},\"lat\":{},\"lon\":{},\"acc\":30}}\n", f.t, f.lat, f.lon)).collect();
    std::fs::write(d.join("fixes.jsonl"), lines).unwrap();
    let s = process(&d);
    assert_eq!(s.len(), 2);
    assert!(!d.join("fixes.jsonl").exists() && !d.join("fixes.work").exists(), "the fixes are gone once used");
    assert_eq!(std::fs::read_to_string(d.join("fixes-open.jsonl")).unwrap().lines().count(), 4);
    std::fs::write(d.join("fixes.jsonl"), format!("{{\"t\":{},\"lat\":32.07,\"lon\":34.79,\"acc\":30}}\n", 400 * M)).unwrap();
    let s2 = process(&d);
    assert_eq!(s2.len(), 1, "leaving home ends the stay that was in progress: {s2:?}");
    assert_eq!(s2[0].start, 260 * M);
}
