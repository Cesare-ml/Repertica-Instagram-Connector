// Reading the stored chats and writing the owner's marks. One place for what the app and the assistant both see.
import { QUIET } from './classify.js';
import { isMessenger, messengerPage, pagePrefix, visible } from './meta.js';
import { RETENTION_DAYS, readState } from './sync.js';

export const FILTERS = ['to_reply', 'drafts', 'to_draft', 'reactions', 'clients', 'all', 'ignored'];
export const LABELS = ['client', 'quote', 'ignore', 'none'];
/** Instagram lets a business answer freely within a day of the other person's last message. */
export const REPLY_WINDOW = 24 * 3600;

// Messages of theirs count as waiting when they are newer than our last answer and than the last "handled".
const CUT = 'MAX(COALESCE(c.last_out_at,0), COALESCE(c.done_at,0))';
const PENDING = `SELECT 1 FROM messages m WHERE m.chat_id=c.id AND m.from_me=0 AND m.sent_at>${CUT}`;
const VIEW = `
  SELECT c.*, d.id AS draft_id, d.message_id AS draft_message, d.status AS draft_status,
    d.author AS draft_author, d.updated_at AS draft_time, d.text AS draft_text,
    d.revision AS draft_revision, (SELECT revision FROM reply_settings WHERE id=1) AS settings_revision,
    (SELECT id FROM messages WHERE chat_id=c.id ORDER BY sent_at DESC, id DESC LIMIT 1) AS latest_id,
    CASE WHEN c.unreadable=1 THEN c.updated_at>COALESCE(c.done_at,0)
         ELSE COALESCE(c.last_in_at,0)>${CUT} END AS waiting,
    CASE WHEN c.unreadable=1 THEN c.updated_at>COALESCE(c.done_at,0)
         ELSE EXISTS(${PENDING} AND m.kind NOT IN (${QUIET.map((kind) => `'${kind}'`).join(',')})) END AS substantial,
    (SELECT MIN(m.sent_at) FROM messages m WHERE m.chat_id=c.id AND m.from_me=0 AND m.sent_at>${CUT}) AS waiting_since
  FROM chats c LEFT JOIN reply_drafts d ON d.chat_id=c.id`;

// Only a validated numeric Page id can enter this expression. Unlinked Pages are inaccessible even by id.
function channelWhere(env, channel) {
  const instagram = "id NOT GLOB 'fb:*'";
  const prefix = pagePrefix(env);
  const messenger = prefix ? `id GLOB '${prefix}*'` : '0';
  if (channel === 'instagram') return instagram;
  if (channel === 'messenger') return messenger;
  if (channel !== 'all') throw new Error('Canale sconosciuto');
  return `(${instagram} OR ${messenger})`;
}

// ?1 is the oldest a chat can be and still be "waiting".
const WHERE = {
  to_reply: "waiting=1 AND substantial=1 AND label<>'ignore' AND updated_at>=?1",
  drafts: "draft_status IN ('pending','sending','unknown') AND ?1>=0",
  to_draft: `waiting=1 AND substantial=1 AND label<>'ignore' AND unreadable=0 AND latest_id IS NOT NULL
     AND last_in_at>?1+${RETENTION_DAYS * 86400 - REPLY_WINDOW}
     AND (draft_id IS NULL OR (draft_status IN ('discarded','sent') AND draft_message<>latest_id))`,
  reactions: "waiting=1 AND substantial=0 AND label<>'ignore' AND updated_at>=?1",
  clients: "label IN ('client','quote') AND ?1>=0",
  all: "label<>'ignore' AND ?1>=0",
  ignored: "label='ignore' AND ?1>=0",
};

const zoneFormats = new Map();
export function localTime(stamp, timeZone) {
  if (!stamp) return null;
  if (!zoneFormats.has(timeZone)) {
    zoneFormats.set(timeZone, new Intl.DateTimeFormat('sv-SE', {
      timeZone, year: 'numeric', month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit',
    }));
  }
  return zoneFormats.get(timeZone).format(new Date(stamp * 1000));
}

export const zoneOf = (env) => env.TIMEZONE || 'Europe/Rome';
const oldest = (now) => now - RETENTION_DAYS * 86400;

function chatView(row, messages, zone, now) {
  const waiting = Boolean(row.waiting);
  const windowEnd = row.last_in_at ? row.last_in_at + REPLY_WINDOW : 0;
  const messenger = isMessenger(row.id);
  const draft = ['pending', 'sending', 'unknown'].includes(row.draft_status) ? {
    id: row.draft_id, text: row.draft_text, author: row.draft_author, status: row.draft_status,
    updated_at: localTime(row.draft_time, zone), message_id: row.draft_message,
    stale: row.draft_message !== row.latest_id || row.draft_revision !== (row.settings_revision || '')
      || !waiting || Boolean(row.unreadable) || row.label === 'ignore',
  } : null;
  return {
    id: row.id,
    channel: messenger ? 'messenger' : 'instagram',
    draft,
    user: row.peer || null,
    profile_url: !messenger && row.peer ? `https://www.instagram.com/${encodeURIComponent(row.peer)}/` : null,
    label: row.label || 'none',
    note: row.note,
    handled: Boolean(row.done_at) && !waiting,
    waiting,
    needs_reply: waiting && Boolean(row.substantial) && row.label !== 'ignore',
    waiting_since: waiting ? localTime(row.waiting_since || row.updated_at, zone) : null,
    waiting_hours: waiting ? Math.max(0, Math.round((now - (row.waiting_since || row.updated_at)) / 3600)) : null,
    last_message_at: localTime(row.last_at || row.updated_at, zone),
    reply_window_until: windowEnd > now ? localTime(windowEnd, zone) : null,
    last_message_id: messages.length ? messages[messages.length - 1].id : null,
    unreadable: Boolean(row.unreadable),
    messages: messages.map((m) => ({ at: localTime(m.sent_at, zone), from: m.from_me ? 'me' : 'them', kind: m.kind, text: m.text })),
  };
}

/** The latest `each` messages of each chat, oldest first. */
async function latest(db, ids, each) {
  if (!ids.length) return new Map();
  const rows = (await db.prepare(
    `SELECT id,chat_id,sent_at,from_me,kind,text FROM (
       SELECT *, ROW_NUMBER() OVER (PARTITION BY chat_id ORDER BY sent_at DESC, id DESC) AS n
       FROM messages WHERE chat_id IN (SELECT value FROM json_each(?1)))
     WHERE n<=?2 ORDER BY chat_id, sent_at, n DESC`,
  ).bind(JSON.stringify(ids), each).all()).results;
  const found = new Map();
  for (const row of rows) {
    if (!found.has(row.chat_id)) found.set(row.chat_id, []);
    found.get(row.chat_id).push(row);
  }
  return found;
}

export async function status(env, now, channel = 'all') {
  const zone = zoneOf(env);
  const sync = await readState(env.DB, 'sync', {});
  const page = messengerPage(env);
  const fb = page ? await readState(env.DB, `sync:fb:${page}`, {}) : {};
  const counts = await env.DB.prepare(
    `SELECT ${FILTERS.map((name) => `COALESCE(SUM(CASE WHEN ${WHERE[name]} THEN 1 ELSE 0 END),0) AS ${name === 'all' ? 'everything' : name}`).join(', ')}
     FROM (${VIEW}) WHERE ${channelWhere(env, channel)}`,
  ).bind(oldest(now)).first();
  const { everything, ...rest } = counts;
  return {
    account: env.IG_EXPECTED_USERNAME || null,
    reply_drafts: true,
    messenger: page ? { page_id: page, name: env.FB_PAGE_NAME || '', updated_at: localTime(fb.at, zone),
      complete: fb.complete === true, error: fb.error || null } : null,
    now: localTime(now, zone),
    timezone: zone,
    updated_at: localTime(sync.at, zone),
    error: sync.error || null,
    // The first copy takes a few runs: until then the list is not all there.
    complete: sync.complete === true,
    counts: { ...rest, all: everything },
  };
}

export async function listChats(env, { filter = 'to_reply', limit = 20, offset = 0, each = 3, channel = 'all' } = {}, now) {
  if (!FILTERS.includes(filter)) throw new Error(`filter deve essere uno di: ${FILTERS.join(', ')}`);
  const size = Math.min(Math.max(Math.trunc(limit) || 20, 1), 50);
  const skip = Math.max(Math.trunc(offset) || 0, 0);
  const order = filter === 'all' || filter === 'ignored' ? 'updated_at DESC'
    : "CASE label WHEN 'quote' THEN 0 WHEN 'client' THEN 1 ELSE 2 END, updated_at DESC";
  const rows = (await env.DB.prepare(
    `SELECT * FROM (${VIEW}) WHERE ${WHERE[filter]} AND ${channelWhere(env, channel)} ORDER BY ${order}, id LIMIT ?2 OFFSET ?3`,
  ).bind(oldest(now), size, skip).all()).results;
  const messages = await latest(env.DB, rows.map((row) => row.id), Math.min(Math.max(Math.trunc(each) || 3, 1), 10));
  const overview = await status(env, now, channel);
  return {
    ...overview, filter, total: overview.counts[filter], offset: skip,
    chats: rows.map((row) => chatView(row, messages.get(row.id) || [], zoneOf(env), now)),
  };
}

export async function getChat(env, id, now, each = 50) {
  if (!visible(env, id)) throw new Error('Chat non trovata');
  const row = await env.DB.prepare(`SELECT * FROM (${VIEW}) WHERE id=?1`).bind(String(id)).first();
  if (!row) throw new Error('Chat non trovata');
  const messages = await latest(env.DB, [row.id], each);
  return chatView(row, messages.get(row.id) || [], zoneOf(env), now);
}

/** The owner's own marks. Nothing here touches Instagram. */
export async function markChat(env, id, { label, note, handled } = {}, now) {
  if (!visible(env, id)) throw new Error('Chat non trovata');
  if (label !== undefined && !LABELS.includes(label)) throw new Error(`label deve essere uno di: ${LABELS.join(', ')}`);
  if (note !== undefined && (typeof note !== 'string' || note.length > 500)) throw new Error('note: al massimo 500 caratteri');
  if (handled !== undefined && typeof handled !== 'boolean') throw new Error('handled deve essere vero o falso');
  if (label === undefined && note === undefined && handled === undefined) throw new Error('Indica label, note o handled');
  const result = await env.DB.prepare(
    `UPDATE chats SET label=COALESCE(?2,label), note=COALESCE(?3,note),
       done_at=CASE ?4 WHEN 1 THEN MAX(?5, COALESCE(last_at,0), updated_at) WHEN 0 THEN NULL ELSE done_at END
     WHERE id=?1`,
  ).bind(String(id), label === undefined ? null : label === 'none' ? '' : label, note === undefined ? null : note.trim(),
    handled === undefined ? null : handled ? 1 : 0, now).run();
  if (!result.meta.changes) throw new Error('Chat non trovata');
  return getChat(env, id, now, 5);
}
