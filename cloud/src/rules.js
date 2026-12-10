// The rules of the comment automations, a port of src/repertica_instagram/automations.py (the part that decides what
// to answer). tests/test_cloud_rules.py runs both on the same examples: change one, change the other.

export const DM_MAX_BYTES = 1000;
const REPLY_MAX_CHARS = 300;
const TITLE_MAX = 100;
const USERNAME_MAX = 30;
const COMMENT_ECHO_MAX = 200;
export const REPLY_WINDOW = 7 * 24 * 3600;
export const REPLY_WINDOW_MARGIN = 3600;
export const SCAN_OVERLAP = 15 * 60;

const DM_PLACEHOLDERS = ['username', 'commento', 'data', 'ora', 'link', 'titolo'];
const REPLY_PLACEHOLDERS = ['username', 'data', 'ora', 'titolo'];
const PLACEHOLDER = /\{\{\s*([a-zA-Z0-9_.]+)\s*\}\}/g;
const RESIDUAL = /\{\{[^{}]*\}\}/;

const stripMarks = (text) => text.normalize('NFKD').replace(/\p{M}/gu, '');

export function normalizeText(value) {
  let text = stripMarks(stripMarks(value || '').toLowerCase());
  text = text.replace(/(\p{L})\1{2,}/gu, '$1');
  text = text.replace(/['’‘‛`´]/g, ' ');
  return text.replace(/[^\p{L}\p{N}]+/gu, ' ').trim();
}

export function matchComment(comment, keywords, mode) {
  const normalized = normalizeText(comment);
  const candidates = keywords.map((text, index) => ({ index, text, term: normalizeText(text) })).filter((c) => c.term);
  const hit = ({ term }) => {
    if (mode === 'EXACT_COMMENT') return normalized === term;
    if (mode === 'CONTAINS_TEXT') return normalized.includes(term);
    return ` ${normalized} `.includes(` ${term} `);
  };
  const found = candidates.filter(hit);
  const matched = mode === 'ALL_TERMS' ? found.length === candidates.length && candidates.length > 0 : found.length > 0;
  const winner = matched ? [...found].sort((a, b) => [...b.term].length - [...a.term].length || a.index - b.index)[0].text : null;
  return { matched, keyword: winner };
}

function safeValue(value, limit) {
  const text = String(value || '').replace(/[{}]/g, ' ').split(/\s+/).filter(Boolean).join(' ');
  const letters = [...text];
  return letters.length <= limit ? text : `${letters.slice(0, limit - 1).join('').trimEnd()}…`;
}

function renderTemplate(template, context, allowed) {
  const names = [...String(template || '').matchAll(PLACEHOLDER)].map((m) => m[1]);
  if (names.some((name) => !allowed.includes(name) || !context[name])) return { rendered: null, names };
  const rendered = String(template).replace(PLACEHOLDER, (_, name) => String(context[name]));
  return { rendered: RESIDUAL.test(rendered) ? null : rendered, names };
}

/** The date and time as the owner's clock shows them. */
function localParts(now, timeZone) {
  const parts = Object.fromEntries(new Intl.DateTimeFormat('en-GB', {
    timeZone, day: '2-digit', month: '2-digit', year: 'numeric', hour: '2-digit', minute: '2-digit', hourCycle: 'h23',
  }).formatToParts(new Date(now * 1000)).map((p) => [p.type, p.value]));
  return { data: `${parts.day}/${parts.month}/${parts.year}`, ora: `${parts.hour}:${parts.minute}` };
}

function context(definition, comment, now, timeZone, echo = COMMENT_ECHO_MAX) {
  return {
    username: safeValue(comment.username, USERNAME_MAX),
    commento: safeValue(comment.text, echo),
    ...localParts(now, timeZone),
    link: definition.destination_url || '',
    titolo: safeValue(definition.destination_title, TITLE_MAX),
  };
}

const bytes = (text) => new TextEncoder().encode(text).length;

/** {text} or {reason}: a message with a hole in it is never sent. */
export function renderDm(definition, comment, now, timeZone) {
  let echo = COMMENT_ECHO_MAX;
  for (;;) {
    const { rendered, names } = renderTemplate(definition.dm_text, context(definition, comment, now, timeZone, echo), DM_PLACEHOLDERS);
    if (rendered === null) return { reason: 'NOT_RENDERABLE' };
    const text = rendered.trim();
    if (bytes(text) <= DM_MAX_BYTES) return { text };
    if (!names.includes('commento') || echo <= 20) return { reason: 'DM_TOO_LONG' };
    echo = Math.floor(echo / 2);
  }
}

export function renderReply(definition, variant, comment, now, timeZone) {
  const { rendered } = renderTemplate(variant, context(definition, comment, now, timeZone), REPLY_PLACEHOLDERS);
  const text = (rendered || '').trim();
  return text && [...text].length <= REPLY_MAX_CHARS ? text : null;
}

/** A shuffled bag that is emptied before it is refilled; the first of a new round is never the one used last. */
export function nextVariant(count, state, random = Math.random) {
  const last = Number.isInteger(state?.last) ? state.last : null;
  let bag = (state?.bag || []).filter((i) => Number.isInteger(i) && i >= 0 && i < count);
  if (!bag.length) {
    bag = Array.from({ length: count }, (_, i) => i);
    for (let i = bag.length - 1; i > 0; i -= 1) {
      const j = Math.floor(random() * (i + 1));
      [bag[i], bag[j]] = [bag[j], bag[i]];
    }
    if (count > 1 && bag[0] === last) [bag[0], bag[1]] = [bag[1], bag[0]];
  }
  const chosen = bag.shift();
  return { index: chosen, state: { bag, last: chosen } };
}

/** Who wrote the comment, as a key that holds no name. Same value as the PC's user_key. */
export async function userKey(comment) {
  let raw = null;
  if (comment.user_id) raw = `id:${comment.user_id}`;
  else if (comment.username) raw = `un:${String(comment.username).trim().toLowerCase()}`;
  if (raw === null) return null;
  const digest = new Uint8Array(await crypto.subtle.digest('SHA-256', new TextEncoder().encode(raw)));
  return [...digest].map((b) => b.toString(16).padStart(2, '0')).join('').slice(0, 24);
}

/** Seconds since 1970 from an ISO date (Instagram writes +0000 without the colon). Null when it is not a date. */
export function seconds(value) {
  if (!value) return null;
  const ms = Date.parse(String(value).trim().replace(/([+-]\d{2})(\d{2})$/, '$1:$2'));
  return Number.isNaN(ms) ? null : Math.floor(ms / 1000);
}

/** The way the PC writes instants, so both sides compare them as text. */
export const iso = (secs) => new Date(secs * 1000).toISOString().replace(/\.\d{3}Z$/, '+00:00');

export function windowOf(automation, now) {
  let floor = seconds(automation.activated_at) ?? now;
  if (automation.include_existing) floor -= REPLY_WINDOW;
  const starts = seconds(automation.starts_at);
  if (starts) floor = Math.max(floor, starts);
  return { floor, ceiling: seconds(automation.ends_at) };
}

export function displayStatus(automation, now) {
  if (automation.status !== 'active' && automation.status !== 'paused') return 'draft';
  const ends = seconds(automation.ends_at);
  if (ends && ends <= now) return 'ended';
  if (automation.status === 'paused') return 'paused';
  const starts = seconds(automation.starts_at);
  return starts && starts > now ? 'scheduled' : 'active';
}

const RATE_LIMIT_CODES = [4, 17, 32, 613];
const TOKEN_CODES = [190, 102];

/** offline | uncertain | rate | token | server | refused — what to do with a message Meta did not accept. */
export function classifyFailure(error) {
  const { status = null, code = null, subcode = null } = error || {};
  if (error?.invalid) return { kind: 'refused', signature: 'invalid' };
  if (status === 429 || RATE_LIMIT_CODES.includes(code)) return { kind: 'rate' };
  if (status === 401 || TOKEN_CODES.includes(code)) return { kind: 'token' };
  if (status !== null && status >= 500) return { kind: 'server' };
  if (status === null && code === null) return { kind: 'uncertain' };
  return { kind: 'refused', signature: `${status}/${code}/${subcode}` };
}
