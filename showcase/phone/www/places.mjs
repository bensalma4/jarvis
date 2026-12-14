// Places: where Ben stays. The phone turns location fixes into stays (15+ minutes within 150 m; Rust, core/src/
// places.rs) and hands each here: it is matched to a known place within 150 m or starts a new one, and becomes a stay
// event for the laptop with the place's name and times only. Ben names places on the phone ("Home", "Office").
import { addStayEvent } from './state.mjs';

export const NEAR_M = 150;

export function distance(a, b) {
  const r = (d) => (d * Math.PI) / 180, R = 6371000;
  const dLat = r(b.lat - a.lat), dLon = r(b.lon - a.lon);
  const h = Math.sin(dLat / 2) ** 2 + Math.cos(r(a.lat)) * Math.cos(r(b.lat)) * Math.sin(dLon / 2) ** 2;
  return 2 * R * Math.asin(Math.min(1, Math.sqrt(h)));
}

export const label = (p) => p.name || `Place ${p.id.slice(1)}`;

export function addStay(st, { start, end, lat, lon }) {
  if (![start, end, lat, lon].every(Number.isFinite) || end <= start) return null;
  let p = st.places.map((x) => [x, distance(x, { lat, lon })]).filter(([, d]) => d <= NEAR_M).sort((a, b) => a[1] - b[1])[0]?.[0];
  if (!p) {
    p = { id: `p${st.places.length + 1}`, name: '', lat: Math.round(lat * 1e4) / 1e4, lon: Math.round(lon * 1e4) / 1e4, visits: 0 };
    st.places.push(p);
  }
  p.visits = (p.visits ?? 0) + 1; p.last = end;
  st.stays = [...st.stays, { start, end, place: p.id }].slice(-100);
  return addStayEvent(st, start, end, label(p));
}

export function renamePlace(st, id, name) {
  const p = st.places.find((x) => x.id === id);
  if (p) p.name = String(name ?? '').trim().slice(0, 60);
  return p ?? null;
}
