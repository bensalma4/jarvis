// What JARVIS costs Ben (the Costs page): estimates from what each part used and the published prices, never the
// bill itself (that is in the Claude Console and on fish.audio). Pure: the sidecar gathers the records, this prices
// and sums them.
//   app    - JARVIS on the laptop (chat and actions): usage.jsonl, one line per request with its model and tokens
//   core   - the JARVIS core (daily learning, suggestions): its ai_calls, by day and model
//   phone  - chat on the phone: the phone's own count, by day and model, sent with each sync
//   voice  - spoken replies: voice-usage.jsonl, one line per reply with its provider, model and UTF-8 bytes
import { FISH_CHOICES, FREE_MODEL } from './fish.mjs';
import { dayKey } from './usage.mjs';

// USD per million tokens, from Anthropic's pricing page (platform.claude.com/docs/en/about-claude/pricing), checked
// 2026-12-20. cw: a 5-minute cache write (1.25x input). Haiku 5.5 costs 5x more on a prompt over 100,000 tokens.
export const PRICES_AS_OF = '2026-12-20';
export const CLAUDE_PRICES = {
  'claude-haiku-5-5': { in: 0.10, out: 0.50, cr: 0.01, cw: 0.125, long: { over: 100_000, in: 0.50, out: 2.50, cr: 0.05, cw: 0.625 } },
  'claude-sonnet-5-5': { in: 2, out: 10, cr: 0.10, cw: 2.50 },
  'claude-opus-5-5': { in: 4, out: 20, cr: 0.20, cw: 5 },
};
// USD per million UTF-8 bytes of text sent to Fish Audio (fish.mjs, from docs.fish.audio); the free tier costs nothing.
export const FISH_PRICES = { ...Object.fromEntries(FISH_CHOICES.map((c) => [c.id, c.perM])), [FREE_MODEL]: 0 };

const MODEL_NAMES = { 'claude-haiku-5-5': 'Haiku', 'claude-sonnet-5-5': 'Sonnet', 'claude-opus-5-5': 'Opus' };
/** 'anthropic:claude-opus-5-5', 'claude-opus-5-5-20261001' → 'claude-opus-5-5'. */
export function claudeModel(id) {
  const m = String(id ?? '').replace(/^[a-z]+:/, '');
  return Object.keys(CLAUDE_PRICES).find((k) => m === k || m.startsWith(`${k}-`) || m.startsWith(`${k}[`)) ?? m;
}
export const modelName = (id) => MODEL_NAMES[claudeModel(id)] ?? String(id ?? '').replace(/^[a-z]+:/, '');

/** One request's (or day's) Claude use in USD; null when the model's price isn't known. calls: how many API calls the
 * tokens came from, for Haiku's long-prompt price (judged per call). */
export function claudeCost(model, u = {}, calls = 1) {
  const p = CLAUDE_PRICES[claudeModel(model)];
  if (!p) return null;
  const [i, o, cr, cw] = [u.in, u.out, u.cacheRead, u.cacheWrite].map((x) => Number(x) || 0);
  const r = p.long && (i + cr + cw) / Math.max(1, calls) > p.long.over ? p.long : p;
  return (i * r.in + o * r.out + cr * r.cr + cw * r.cw) / 1e6;
}

export function fishCost(model, bytes) {
  const per = FISH_PRICES[model];
  return per == null ? null : ((Number(bytes) || 0) * per) / 1e6;
}

// The three periods, as day keys (local days, like usage.jsonl): today, the last 7 days, this calendar month.
function periodsOf(day, now) {
  const today = dayKey(now), d = new Date(now);
  const weekStart = dayKey(new Date(d.getFullYear(), d.getMonth(), d.getDate() - 6).getTime());
  const monthStart = dayKey(new Date(d.getFullYear(), d.getMonth(), 1).getTime());
  return { today: day === today, week: day >= weekStart && day <= today, month: day >= monthStart && day <= today };
}

/**
 * app: [{t, model, in, cacheRead, cacheWrite, out, calls}]; core: [{day, model, in, out}]; phone: {day: {model: {in, out,
 * cacheRead, cacheWrite, calls}}}; voice: [{t, provider, model, bytes}]. subscription: the app's Claude runs on Ben's
 * Claude plan (Sign in with Claude), so it costs nothing extra.
 */
export function buildCosts({ app = [], core = [], phone = {}, voice = [], subscription = false, fishCredit = null, now = Date.now() } = {}) {
  const lines = new Map();
  const line = (id, label, extra = {}) => lines.get(id) ?? lines.set(id, { id, label, today: 0, week: 0, month: 0, unpriced: 0, ...extra }).get(id);
  const add = (l, day, usd) => {
    if (usd == null) { l.unpriced++; return; }
    const p = periodsOf(day, now);
    for (const k of ['today', 'week', 'month']) if (p[k]) l[k] += usd;
  };
  for (const r of app) {
    const m = claudeModel(r.model);
    add(line(`app:${m}`, `JARVIS on the laptop · ${modelName(m)}`, { included: subscription && m.startsWith('claude-') }), dayKey(r.t), claudeCost(m, r, r.calls));
  }
  for (const r of core) {
    const m = claudeModel(r.model);
    add(line(`core:${m}`, `Learning and suggestions · ${modelName(m)}`), r.day, claudeCost(m, r));
  }
  for (const [day, models] of Object.entries(phone ?? {})) {
    for (const [model, u] of Object.entries(models ?? {})) {
      const m = claudeModel(model);
      add(line(`phone:${m}`, `Chat on the phone · ${modelName(m)}`), day, claudeCost(m, u, u.calls));
    }
  }
  for (const r of voice) {
    const free = r.model === FREE_MODEL;
    add(line(`voice:${r.model}`, `Voice · ${r.provider === 'fish' ? 'Fish ' : ''}${r.model}${free ? ' (free)' : ''}`), dayKey(r.t),
      r.provider === 'fish' ? fishCost(r.model, r.bytes) : null);
  }
  const all = [...lines.values()].sort((a, b) => b.month - a.month || b.week - a.week);
  const sum = (k) => all.filter((l) => !l.included).reduce((s, l) => s + l[k], 0);
  const totals = { today: sum('today'), week: sum('week'), month: sum('month') };
  const top = all.find((l) => !l.included && l.month > 0);
  return {
    totals, lines: all, subscription, fishCredit, pricesAsOf: PRICES_AS_OF,
    top: top && totals.month > 0 ? { label: top.label, share: top.month / totals.month } : null,
  };
}
