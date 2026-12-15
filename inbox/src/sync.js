// Brings the chats up to date. One run keeps within Cloudflare's free plan (50 outgoing calls, 50 database queries):
// it reads a few pages of the list, then the messages of the conversations that changed, newest first, and leaves the
// rest to the next run.
import { classify } from './classify.js';
import { MetaError, metaReader, messengerPage } from './meta.js';

export const READS_PER_RUN = 20;
export const PAGES_PER_RUN = 4;
/** Meta can take seconds for each conversation. Two at a time halves a reading and stays within its two a second. */
export const READS_AT_ONCE = 2;
export const RETENTION_DAYS = 90;
/** Meta's "no such thing": this one conversation cannot be read, the others can. */
const UNREADABLE_CODE = 100;

export async function readState(db, key, fallback = null) {
  const row = await db.prepare('SELECT value FROM state WHERE key=?1').bind(key).first();
  if (!row) return fallback;
  try {
    return JSON.parse(row.value);
  } catch {
    return fallback;
  }
}

export async function writeState(db, key, value) {
  await db.prepare('INSERT INTO state(key,value) VALUES(?1,?2) ON CONFLICT(key) DO UPDATE SET value=?2')
    .bind(key, JSON.stringify(value)).run();
}

const seconds = (stamp) => {
  const value = Math.floor(Date.parse(stamp) / 1000);
  return Number.isFinite(value) ? value : 0;
};

/** The conversations of a page whose messages are not the ones stored. */
async function changed(db, chats) {
  if (!chats.length) return [];
  const known = (await db.prepare('SELECT id,updated_time FROM chats WHERE id IN (SELECT value FROM json_each(?1))')
    .bind(JSON.stringify(chats.map((chat) => chat.id))).all()).results;
  const stored = new Map(known.map((row) => [row.id, row.updated_time]));
  return chats.filter((chat) => stored.get(chat.id) !== chat.updated_time);
}

/**
 * Which conversations to read now. While the first copy is going on, `after` remembers how far the list has been
 * walked; later only its top is looked at, further down only when a whole page is new.
 */
async function pick(db, meta, state, budget) {
  const first = await meta.listChats();
  const found = await changed(db, first.chats);
  let complete = state.complete === true;
  let after = null;
  if (complete) {
    let page = first;
    let fresh = found.length;
    for (let pages = 1; page.after && pages < PAGES_PER_RUN && page.chats.length && fresh === page.chats.length; pages += 1) {
      page = await meta.listChats(page.after);
      const more = await changed(db, page.chats);
      fresh = more.length;
      found.push(...more);
    }
    if (found.length > budget) complete = false;
  } else {
    after = state.after || first.after;
    for (let pages = 1; after && pages < PAGES_PER_RUN && found.length < budget; pages += 1) {
      let page;
      try {
        page = await meta.listChats(after);
      } catch (error) {
        if (error instanceof MetaError && error.code === UNREADABLE_CODE) { after = null; break; }   // stale cursor
        throw error;
      }
      found.push(...await changed(db, page.chats));
      if (found.length > budget) break;                      // this page is not finished: come back to it
      after = page.after;
    }
    if (!after && found.length <= budget) complete = true;
  }
  const unique = [...new Map(found.map((chat) => [chat.id, chat])).values()];
  unique.sort((a, b) => seconds(b.updated_time) - seconds(a.updated_time));
  return { queue: unique.slice(0, budget), left: Math.max(0, unique.length - budget), complete, after };
}

export async function save(db, read) {
  if (!read.length) return;
  const chats = read.map(({ chat, unreadable }) => ({
    id: chat.id, peer: chat.peer, updated_time: chat.updated_time, updated_at: seconds(chat.updated_time),
    unreadable: unreadable ? 1 : 0,
  }));
  await db.prepare(
    `INSERT INTO chats(id,peer,updated_time,updated_at,unreadable)
     SELECT json_extract(value,'$.id'), json_extract(value,'$.peer'), json_extract(value,'$.updated_time'),
            json_extract(value,'$.updated_at'), json_extract(value,'$.unreadable')
     FROM json_each(?1) WHERE true
     ON CONFLICT(id) DO UPDATE SET
       peer=CASE WHEN excluded.peer<>'' THEN excluded.peer ELSE chats.peer END,
       updated_time=excluded.updated_time, updated_at=excluded.updated_at, unreadable=excluded.unreadable`,
  ).bind(JSON.stringify(chats)).run();

  const messages = read.flatMap((entry) => entry.messages);
  if (messages.length) {
    await db.prepare(
      `INSERT INTO messages(id,chat_id,sent_at,from_me,kind,text)
       SELECT json_extract(value,'$.id'), json_extract(value,'$.chat_id'), json_extract(value,'$.sent_at'),
              json_extract(value,'$.from_me'), json_extract(value,'$.kind'), json_extract(value,'$.text')
       FROM json_each(?1) WHERE true
       ON CONFLICT(id) DO UPDATE SET kind=excluded.kind, text=excluded.text`,
    ).bind(JSON.stringify(messages)).run();

    // A message inside the span Meta just gave, but not among them, was taken back by its author: forget it too.
    const spans = read.filter((entry) => entry.messages.length)
      .map((entry) => ({ id: entry.chat.id, oldest: Math.min(...entry.messages.map((m) => m.sent_at)) }));
    await db.prepare(
      `DELETE FROM messages WHERE id IN (
         SELECT m.id FROM messages m JOIN json_each(?1) s ON m.chat_id=json_extract(s.value,'$.id')
         WHERE m.sent_at>json_extract(s.value,'$.oldest'))
       AND id NOT IN (SELECT value FROM json_each(?2))`,
    ).bind(JSON.stringify(spans), JSON.stringify(messages.map((m) => m.id))).run();
  }

  await db.prepare(
    `UPDATE chats SET
       last_at=(SELECT MAX(sent_at) FROM messages WHERE chat_id=chats.id),
       last_in_at=(SELECT MAX(sent_at) FROM messages WHERE chat_id=chats.id AND from_me=0),
       last_out_at=(SELECT MAX(sent_at) FROM messages WHERE chat_id=chats.id AND from_me=1)
     WHERE id IN (SELECT value FROM json_each(?1))`,
  ).bind(JSON.stringify(read.map((entry) => entry.chat.id))).run();
}

/** A message as Meta gives it, in the shape the database keeps. */
export const stored = (meta, chatId, item) => ({
  id: String(item.id), chat_id: chatId, sent_at: seconds(item.created_time),
  from_me: meta.isOwn(item.from) ? 1 : 0, ...classify(item),
});

async function readOne(meta, chat) {
  try {
    const messages = (await meta.readChat(chat.id)).map((item) => stored(meta, chat.id, item));
    return { chat, messages, unreadable: false };
  } catch (error) {
    if (!(error instanceof MetaError) || error.code !== UNREADABLE_CODE) throw error;
    return { chat, messages: [], unreadable: true };
  }
}

/** One run. Never throws for a problem on Meta's side: it is written down for the owner and the assistant to see. */
async function syncChannel(env, options, now, messenger, budget) {
  const db = env.DB;
  const key = messenger ? `sync:fb:${messengerPage(env)}` : 'sync';
  const meta = metaReader(env, options, messenger);
  const before = await readState(db, key, {});
  const read = [];
  let picked = null;
  let problem = null;
  try {
    if (messenger) await meta.checkIdentity();
    picked = await pick(db, meta, before, budget);
    for (let at = 0; at < picked.queue.length; at += READS_AT_ONCE) {
      const results = await Promise.allSettled(picked.queue.slice(at, at + READS_AT_ONCE).map((chat) => readOne(meta, chat)));
      // What was read is kept even when its neighbour failed.
      read.push(...results.filter((result) => result.status === 'fulfilled').map((result) => result.value));
      const failed = results.find((result) => result.status === 'rejected');
      if (failed) throw failed.reason;
    }
  } catch (error) {
    if (!(error instanceof MetaError)) throw error;
    problem = error.message.slice(0, 300);      // token refused, too many requests, no network: try again later
  }
  if (await readState(db, 'stopped', false)) return { stopped: true };
  await save(db, read);
  const done = !problem && picked;
  const state = {
    at: done ? now : before.at ?? null,
    tried_at: now,
    error: problem,
    complete: done ? picked.complete : before.complete === true,
    after: done ? picked.after : before.after ?? null,
    pending: done ? picked.left : null,
  };
  await writeState(db, key, state);
  return { read: read.length, error: problem, pending: state.pending, complete: state.complete };
}

export async function syncChats(env, options = {}) {
  const now = (options.now || (() => Math.floor(Date.now() / 1000)))();
  if (await readState(env.DB, 'stopped', false)) return { stopped: true };
  const page = messengerPage(env);
  const budget = page ? READS_PER_RUN / 2 : READS_PER_RUN;
  const instagram = await syncChannel(env, options, now, false, budget);
  if (page) instagram.messenger = await syncChannel(env, options, now, true, budget);
  const cutoff = now - RETENTION_DAYS * 86400;
  await env.DB.prepare('DELETE FROM messages WHERE sent_at<?1').bind(cutoff).run();
  await env.DB.prepare('DELETE FROM sends WHERE at<?1').bind(cutoff).run();
  await env.DB.prepare('DELETE FROM reply_drafts WHERE updated_at<?1').bind(cutoff).run();
  return instagram;
}
