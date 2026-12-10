// Comment automations in the cloud: the same promises as src/repertica_instagram/automation_runner.py.
//   - nothing is answered unless the owner activated that automation on the PC;
//   - a comment is answered at most once, and (when asked) a person at most once: two unique indexes;
//   - a message is marked "sending" BEFORE it is sent; an unknown outcome is 'uncertain' and never repeated by itself;
//   - the private message goes first, the public reply only follows a delivered message;
//   - Meta asking to slow down, a refused token or three identical refusals stop the run.
// One run is small on purpose (free plan: 50 database queries, 50 outgoing calls): it runs every minute.
import { metaClient } from './meta.js';
import {
  DM_MAX_BYTES, REPLY_WINDOW, REPLY_WINDOW_MARGIN, SCAN_OVERLAP, classifyFailure, displayStatus, iso, matchComment,
  nextVariant, renderDm, renderReply, seconds, userKey, windowOf,
} from './rules.js';

const MAX_PAGES = 3;
const MAX_NEW_PER_RUN = 10;
const MAX_WRITES_PER_RUN = 5;
const DEFAULT_MAX_PER_HOUR = 100;
const MAX_PER_HOUR_LIMIT = 750;
const SEND_GAP_SECONDS = 2;
const STUCK_SECONDS = 10 * 60;
const BLOCK_SECONDS = 10 * 60;
const RATE_PAUSE_SECONDS = 15 * 60;
const POLL_EVERY_SECONDS = 110;
const PERSONAL_DATA_SECONDS = 90 * 24 * 3600;
const RETRY_DELAYS = [5 * 60, 15 * 60];
const MAX_ATTEMPTS = 3;
const BREAKER = 3;
const REPORT_PAGE = 100;

const NEXT_SEQ = '(SELECT IFNULL(MAX(seq),0)+1 FROM events)';

async function readState(db) {
  const rows = (await db.prepare('SELECT key,value FROM state').all()).results;
  const out = {};
  for (const row of rows) {
    try { out[row.key] = JSON.parse(row.value); } catch { out[row.key] = null; }
  }
  return out;
}

async function setState(db, key, value) {
  if (value === null) await db.prepare('DELETE FROM state WHERE key=?').bind(key).run();
  else {
    await db.prepare('INSERT INTO state(key,value) VALUES(?1,?2) ON CONFLICT(key) DO UPDATE SET value=?2')
      .bind(key, JSON.stringify(value)).run();
  }
}

async function updateEvent(db, id, now, fields) {
  const names = Object.keys(fields);
  await db.prepare(`UPDATE events SET ${names.map((n) => `${n}=?`).join(',')}, updated_at=?, seq=${NEXT_SEQ} WHERE id=?`)
    .bind(...names.map((n) => fields[n]), iso(now), id).run();
}

const decode = (row) => ({
  ...JSON.parse(row.definition), id: row.id, status: row.status, activated_at: row.activated_at,
  restart_at: row.restart_at, scan_from: row.scan_from, rotation: row.rotation ? JSON.parse(row.rotation) : null,
  last_polled_at: row.last_polled_at,
});

export async function runAutomations(env, options = {}) {
  const clock = options.now || (() => Math.floor(Date.now() / 1000));
  const sleep = options.sleep || ((s) => new Promise((r) => setTimeout(r, s * 1000)));
  const db = env.DB;
  const now = clock();

  // A send that began and never reported back: nobody knows whether Meta delivered it.
  await db.prepare(
    `UPDATE events SET state='uncertain', reason='INTERRUPTED',
       dm_state=CASE WHEN dm_state='sending' THEN 'uncertain' ELSE dm_state END,
       reply_state=CASE WHEN reply_state='sending' THEN 'uncertain' ELSE reply_state END, updated_at=?1, seq=${NEXT_SEQ}
     WHERE state='sending' AND updated_at<?2`,
  ).bind(iso(now), iso(now - STUCK_SECONDS)).run();

  const automations = (await db.prepare("SELECT * FROM automations WHERE status<>'off'").all()).results.map(decode);
  if (!automations.length) return null;
  const state = await readState(db);
  const until = (entry) => (entry ? seconds(entry.until) : null);
  if ((until(state.blocked) || 0) > now) return { at: iso(now), stopped: 'blocked' };
  if ((until(state.throttled) || 0) > now) return { at: iso(now), stopped: 'rate_limited' };

  const run = {
    now, stopped: null, polled: 0, new: 0, sent: 0, replied: 0, failed: 0, uncertain: 0, skipped: 0, writes: 0, refusals: [],
  };
  const stop = (reason) => { run.stopped ||= reason; };
  const ctx = { env, db, run, stop, sleep, meta: metaClient(env, options), random: options.random,
    timeZone: env.TIMEZONE || 'Europe/Rome' };

  if (state.engine?.paused) stop('paused');
  else {
    const due = automations
      .filter((a) => displayStatus(a, now) === 'active' && (seconds(a.last_polled_at) || 0) <= now - POLL_EVERY_SECONDS)
      .sort((a, b) => (seconds(a.last_polled_at) || 0) - (seconds(b.last_polled_at) || 0));
    if (due.length) await poll(ctx, due[0]);
    if (!run.stopped) {
      const cap = state.engine?.max_per_hour || DEFAULT_MAX_PER_HOUR;
      const used = await db.prepare("SELECT COUNT(*) AS n FROM events WHERE dm_state IN ('sending','sent','uncertain') AND dm_at>=?")
        .bind(iso(now - 3600)).first();
      ctx.capLeft = Math.max(0, cap - used.n);
      await answer(ctx, automations);
    }
  }

  if ((seconds(state.maintenance_at) || 0) <= now - 24 * 3600) {
    await setState(db, 'maintenance_at', iso(now));
    await db.prepare('UPDATE events SET username=NULL, comment_text=NULL, dm_text=NULL, reply_text=NULL WHERE created_at<?')
      .bind(iso(now - PERSONAL_DATA_SECONDS)).run();
  }

  const { writes, refusals, now: at, ...summary } = run;
  if (summary.polled || summary.sent || summary.replied || summary.failed || summary.uncertain) {
    await setState(db, 'automations_last_run', { ...summary, at: iso(now) });
  }
  return { ...summary, at: iso(now) };
}

// --- reading the comments -----------------------------------------------------------------------
async function poll(ctx, automation) {
  const { db, run, meta } = ctx;
  const now = run.now;
  const { floor, ceiling } = windowOf(automation, now);
  const start = Math.max(floor, seconds(automation.scan_from) || 0, seconds(automation.restart_at) || 0);
  const matched = [];
  let after = null;
  let truncated = false;
  try {
    for (let page = 1; ; page += 1) {
      const result = await meta.listComments(automation.media_id, after);
      let reachedStart = false;
      for (const comment of result.data) {
        const stamp = seconds(comment.timestamp);
        if (stamp !== null && stamp < start) { reachedStart = true; continue; }
        if (stamp !== null && ceiling && stamp > ceiling) continue;
        const verdict = matchComment(comment.text, automation.keywords, automation.match_mode);
        if (verdict.matched) matched.push({ ...comment, stamp: stamp ?? now, keyword: verdict.keyword });
      }
      if (reachedStart || !result.next) break;
      if (page >= MAX_PAGES) { truncated = true; break; }
      after = result.next;
    }
  } catch (error) {
    const { kind } = classifyFailure(error);
    if (error.network) { ctx.stop('offline'); return; }
    await db.prepare('UPDATE automations SET last_polled_at=?, last_poll_error=? WHERE id=?')
      .bind(iso(now), String(error.message).slice(0, 300), automation.id).run();
    if (kind === 'token') await blocked(ctx, error.message);
    else if (kind === 'rate') await throttled(ctx, error.message);
    return;
  }
  run.polled += 1;

  let fresh = [];
  if (matched.length) {
    const known = new Set((await db.prepare(
      'SELECT comment_id FROM events WHERE automation_id=? AND comment_id IN (SELECT value FROM json_each(?))',
    ).bind(automation.id, JSON.stringify(matched.map((c) => c.id))).all()).results.map((r) => r.comment_id));
    fresh = matched.filter((c) => !known.has(c.id));
  }
  if (fresh.length > MAX_NEW_PER_RUN) { truncated = true; fresh = fresh.slice(0, MAX_NEW_PER_RUN); }
  for (const comment of fresh) await consider(ctx, automation, comment);

  // Not advanced when something was left behind: the next run reads from the same point.
  await db.prepare('UPDATE automations SET last_polled_at=?, scan_from=COALESCE(?,scan_from), last_poll_error=NULL WHERE id=?')
    .bind(iso(now), truncated ? null : iso(now - SCAN_OVERLAP), automation.id).run();
}

async function consider(ctx, automation, comment) {
  const { env, run } = ctx;
  const username = String(comment.username || '').trim().toLowerCase();
  const expected = String(env.IG_EXPECTED_USERNAME || '').replace(/^@/, '').toLowerCase();
  const own = (comment.user_id && comment.user_id === String(env.IG_USER_ID)) || (username && expected && username === expected);
  const key = await userKey(comment);
  let reason = null;
  if (own) reason = 'SELF_COMMENT';
  else if (run.now - comment.stamp > REPLY_WINDOW - REPLY_WINDOW_MARGIN) reason = 'WINDOW_EXPIRED';
  else if (automation.dedupe_mode === 'ONCE_PER_USER' && !key) reason = 'MISSING_USER';
  const claim = reason ? null : automation.dedupe_mode === 'ONCE_PER_COMMENT' ? `c:${comment.id}` : `u:${key}`;

  const insert = async (why, dedupe) => {
    const skipped = why !== null;
    const wanted = Boolean(automation.reply_enabled);
    const result = await ctx.db.prepare(
      `INSERT OR IGNORE INTO events(automation_id,comment_id,media_id,user_key,dedupe_key,username,comment_text,comment_at,
         matched_keyword,state,reason,dm_state,reply_state,created_at,updated_at,seq)
       VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,${NEXT_SEQ})`,
    ).bind(automation.id, comment.id, automation.media_id, key, dedupe, comment.username, comment.text.slice(0, 600),
      iso(comment.stamp), comment.keyword, skipped ? 'skipped' : 'queued', why, skipped ? 'skipped' : 'pending',
      wanted ? (skipped ? 'skipped' : 'pending') : 'none', iso(run.now), iso(run.now)).run();
    return result.meta.changes === 1;
  };
  if (await insert(reason, claim)) {
    if (reason) run.skipped += 1; else run.new += 1;
    return;
  }
  // Refused by an index: either this comment is already there, or this person already has an answer.
  if (claim && (await insert('DUPLICATE_USER', null))) run.skipped += 1;
}

// --- answering ----------------------------------------------------------------------------------
async function answer(ctx, automations) {
  const { db, run } = ctx;
  const byId = new Map(automations.map((a) => [a.id, a]));
  const waiting = automations.filter((a) => ['paused', 'scheduled'].includes(displayStatus(a, run.now))).map((a) => a.id);
  const events = (await db.prepare(
    `SELECT * FROM events WHERE state='queued' AND (next_attempt_at IS NULL OR next_attempt_at<=?)
       AND automation_id NOT IN (SELECT value FROM json_each(?)) ORDER BY COALESCE(comment_at,created_at), id LIMIT ?`,
  ).bind(iso(run.now), JSON.stringify(waiting), MAX_WRITES_PER_RUN).all()).results;
  for (const event of events) {
    if (run.stopped || run.writes >= MAX_WRITES_PER_RUN) return;
    await handleEvent(ctx, event, byId.get(event.automation_id));
  }
}

async function skip(ctx, event, reason) {
  await updateEvent(ctx.db, event.id, ctx.run.now, {
    state: 'skipped', reason, dedupe_key: null, next_attempt_at: null,
    dm_state: event.dm_state === 'pending' ? 'skipped' : event.dm_state,
    reply_state: event.reply_state === 'pending' ? 'skipped' : event.reply_state,
  });
  ctx.run.skipped += 1;
}

async function handleEvent(ctx, event, automation) {
  const { run } = ctx;
  const status = automation ? displayStatus(automation, run.now) : 'draft';
  if (status === 'draft') return skip(ctx, event, 'AUTOMATION_INACTIVE');
  if (status === 'ended') return skip(ctx, event, 'AUTOMATION_ENDED');
  const comment = { id: event.comment_id, username: event.username, text: event.comment_text };
  const stamp = seconds(event.comment_at) || seconds(event.created_at) || run.now;
  let current = event;
  if (current.dm_state === 'pending') {
    if (run.now - stamp > REPLY_WINDOW - REPLY_WINDOW_MARGIN) return skip(ctx, current, 'WINDOW_EXPIRED');
    if (!(await sendDm(ctx, current, automation, comment))) return undefined;
    current = { ...current, dm_state: 'sent', attempts: 0 };
  }
  if (current.dm_state === 'sent' && current.reply_state === 'pending') await sendReply(ctx, current, automation, comment, stamp);
  return undefined;
}

async function sendDm(ctx, event, automation, comment) {
  const { db, run, meta } = ctx;
  if (ctx.capLeft <= 0) { ctx.stop('hourly_cap'); return false; }
  const rendered = renderDm(automation, comment, run.now, ctx.timeZone);
  if (!rendered.text) { await skip(ctx, event, rendered.reason); return false; }
  const attempts = event.attempts + 1;
  // Written BEFORE the call: if this run dies, the event stays "sending" and becomes uncertain.
  await updateEvent(db, event.id, run.now, { state: 'sending', dm_state: 'sending', dm_text: rendered.text, dm_at: iso(run.now), attempts });
  run.writes += 1;
  ctx.capLeft -= 1;
  let result;
  try {
    if (new TextEncoder().encode(rendered.text).length > DM_MAX_BYTES) throw Object.assign(new Error('troppo lungo'), { invalid: true });
    result = await meta.privateReply(event.comment_id, rendered.text);
  } catch (error) {
    await dmFailed(ctx, event, error, attempts);
    return false;
  }
  await updateEvent(db, event.id, run.now, {
    state: event.reply_state === 'pending' ? 'queued' : 'done', dm_state: 'sent', dm_message_id: result.message_id,
    attempts: 0, reason: null, detail: null, next_attempt_at: null,
  });
  run.sent += 1;
  run.refusals.length = 0;
  await db.prepare('UPDATE automations SET first_dm_at=? WHERE id=? AND first_dm_at IS NULL').bind(iso(run.now), automation.id).run();
  await ctx.sleep(SEND_GAP_SECONDS);
  return true;
}

async function dmFailed(ctx, event, error, attempts) {
  const { db, run } = ctx;
  const { kind, signature } = classifyFailure(error);
  const message = String(error.message).slice(0, 400);
  const keep = { state: 'queued', dm_state: 'pending', attempts: attempts - 1, reason: null, detail: null };
  if (kind === 'uncertain') {
    await updateEvent(db, event.id, run.now, { state: 'uncertain', dm_state: 'uncertain', reason: 'UNCERTAIN', detail: message, next_attempt_at: null });
    run.uncertain += 1;
  } else if (kind === 'rate') {
    await updateEvent(db, event.id, run.now, { ...keep, next_attempt_at: iso(run.now + RATE_PAUSE_SECONDS) });
    await throttled(ctx, message);
  } else if (kind === 'token') {
    await updateEvent(db, event.id, run.now, { ...keep, next_attempt_at: null });
    await blocked(ctx, message);
  } else if (kind === 'server' && attempts < MAX_ATTEMPTS) {
    await updateEvent(db, event.id, run.now, {
      state: 'queued', dm_state: 'pending', attempts, reason: null, detail: message,
      next_attempt_at: iso(run.now + RETRY_DELAYS[Math.min(attempts - 1, RETRY_DELAYS.length - 1)]),
    });
    breaker(ctx, 'server');
  } else {
    await updateEvent(db, event.id, run.now, {
      state: 'failed', dm_state: 'failed', reason: kind === 'server' ? 'RETRY_EXHAUSTED' : 'META_REFUSED', detail: message, next_attempt_at: null,
    });
    run.failed += 1;
    breaker(ctx, signature || 'server');
  }
}

async function sendReply(ctx, event, automation, comment, stamp) {
  const { db, run, meta } = ctx;
  const variants = automation.reply_variants || [];
  if (!automation.reply_enabled || !variants.length || run.now - stamp > REPLY_WINDOW) {
    await updateEvent(db, event.id, run.now, { state: 'done', reply_state: 'skipped', next_attempt_at: null });
    return;
  }
  const { index, state } = nextVariant(variants.length, automation.rotation, ctx.random);
  automation.rotation = state;
  await db.prepare('UPDATE automations SET rotation=? WHERE id=?').bind(JSON.stringify(state), automation.id).run();
  const text = renderReply(automation, variants[index], comment, run.now, ctx.timeZone);
  if (text === null) {
    await updateEvent(db, event.id, run.now, { state: 'done', reply_state: 'skipped', detail: 'La risposta pubblica non si può comporre con i dati di questo commento.' });
    return;
  }
  const attempts = event.attempts + 1;
  await updateEvent(db, event.id, run.now, { state: 'sending', reply_state: 'sending', reply_text: text, reply_at: iso(run.now), attempts });
  run.writes += 1;
  let result;
  try {
    result = await meta.postCommentReply(event.comment_id, text);
  } catch (error) {
    await replyFailed(ctx, event, error, attempts);
    return;
  }
  await updateEvent(db, event.id, run.now, { state: 'done', reply_state: 'sent', reply_comment_id: result?.id || null, attempts: 0, next_attempt_at: null });
  run.replied += 1;
  await ctx.sleep(SEND_GAP_SECONDS);
}

/** The private message is already delivered: a public reply that fails never makes it be sent again. */
async function replyFailed(ctx, event, error, attempts) {
  const { db, run } = ctx;
  const { kind } = classifyFailure(error);
  const message = String(error.message).slice(0, 400);
  const keep = { state: 'queued', reply_state: 'pending', attempts: attempts - 1 };
  if (kind === 'uncertain') {
    await updateEvent(db, event.id, run.now, { state: 'uncertain', reply_state: 'uncertain', reason: 'UNCERTAIN', detail: message, next_attempt_at: null });
    run.uncertain += 1;
  } else if (kind === 'rate') {
    await updateEvent(db, event.id, run.now, { ...keep, next_attempt_at: iso(run.now + RATE_PAUSE_SECONDS) });
    await throttled(ctx, message);
  } else if (kind === 'token') {
    await updateEvent(db, event.id, run.now, { ...keep, next_attempt_at: null });
    await blocked(ctx, message);
  } else if (kind === 'server' && attempts < MAX_ATTEMPTS) {
    await updateEvent(db, event.id, run.now, {
      state: 'queued', reply_state: 'pending', attempts,
      next_attempt_at: iso(run.now + RETRY_DELAYS[Math.min(attempts - 1, RETRY_DELAYS.length - 1)]),
    });
  } else {
    await updateEvent(db, event.id, run.now, {
      state: 'done', reply_state: 'failed', reason: kind === 'server' ? 'RETRY_EXHAUSTED' : 'META_REFUSED', detail: message, next_attempt_at: null,
    });
    run.failed += 1;
  }
}

function breaker(ctx, signature) {
  const list = ctx.run.refusals;
  list.push(signature);
  if (list.length >= BREAKER && new Set(list.slice(-BREAKER)).size === 1) {
    ctx.stop('breaker');
  }
}

async function blocked(ctx, message) {
  ctx.stop('token');
  await setState(ctx.db, 'blocked', { reason: 'token', message: String(message).slice(0, 300), since: iso(ctx.run.now), until: iso(ctx.run.now + BLOCK_SECONDS) });
}

async function throttled(ctx, message) {
  ctx.stop('rate_limited');
  await setState(ctx.db, 'throttled', { message: String(message).slice(0, 300), until: iso(ctx.run.now + RATE_PAUSE_SECONDS) });
}

// --- the PC's side ------------------------------------------------------------------------------
const isText = (v, max) => typeof v === 'string' && v.length > 0 && v.length <= max;

function checkAutomation(item) {
  const d = item?.definition;
  const ok = item && isText(item.id, 64) && isText(item.digest, 64) && ['active', 'paused'].includes(item.status)
    && d && isText(d.media_id, 64) && /^\d+$/.test(d.media_id) && Array.isArray(d.keywords) && d.keywords.length > 0
    && isText(d.dm_text, 4000) && Array.isArray(d.reply_variants);
  if (!ok) throw new Error('Automazione non valida');
}

const dropWaiting = (db, reason, now, where, value) => db.prepare(
  `UPDATE events SET state='skipped', reason=?, dedupe_key=NULL,
     dm_state=CASE WHEN dm_state='pending' THEN 'skipped' ELSE dm_state END,
     reply_state=CASE WHEN reply_state='pending' THEN 'skipped' ELSE reply_state END, updated_at=?, seq=${NEXT_SEQ}
   WHERE state='queued' AND ${where}`,
).bind(reason, iso(now), value).run();

/**
 * The PC sends every automation that is switched on or paused (anything else is switched off here), the general
 * switches, the owner's decisions on single comments and what was already answered before the cloud took over.
 * It gets back the history that changed since its last visit.
 */
export async function syncAutomations(env, body, now) {
  const db = env.DB;
  const list = Array.isArray(body.automations) ? body.automations : null;
  const answered = Array.isArray(body.answered) ? body.answered : [];
  const actions = Array.isArray(body.actions) ? body.actions : [];
  if (list && list.length > 10) throw new Error('Al massimo 10 automazioni attive o in pausa nel cloud');
  if (answered.length > 15 || actions.length > 5) throw new Error('Richiesta non valida');
  list?.forEach(checkAutomation);

  // What was already answered goes in first: a new automation must never run before its history is here.
  for (const row of answered) {
    if (!isText(row.automation_id, 64) || !isText(row.comment_id, 64)) throw new Error('Storico non valido');
    await db.prepare(
      `INSERT OR IGNORE INTO events(automation_id,comment_id,media_id,user_key,dedupe_key,state,dm_state,reply_state,created_at,updated_at,seq)
       VALUES(?,?,?,?,?,'done','sent','none',?,?,0)`,
    ).bind(row.automation_id, row.comment_id, String(row.media_id || ''), row.user_key || null, row.dedupe_key || null,
      row.created_at || iso(now), row.created_at || iso(now)).run();
  }

  if (list) {
    const before = new Map((await db.prepare('SELECT id,digest,status FROM automations').all()).results.map((r) => [r.id, r]));
    for (const item of list) {
      const old = before.get(item.id);
      const edited = old && old.digest !== item.digest;
      if (edited) await dropWaiting(db, 'AUTOMATION_EDITED', now, 'automation_id=?', item.id);
      await db.prepare(
        `INSERT INTO automations(id,definition,digest,status,activated_at,restart_at) VALUES(?1,?2,?3,?4,?5,?6)
         ON CONFLICT(id) DO UPDATE SET definition=?2, digest=?3, status=?4, activated_at=?5, restart_at=?6,
           scan_from=CASE WHEN automations.digest<>?3 OR automations.status='off' THEN NULL ELSE automations.scan_from END,
           rotation=CASE WHEN automations.digest<>?3 THEN NULL ELSE automations.rotation END`,
      ).bind(item.id, JSON.stringify(item.definition), item.digest, item.status, item.activated_at || null, item.restart_at || null).run();
    }
    const gone = [...before.values()].filter((r) => r.status !== 'off' && !list.some((i) => i.id === r.id)).map((r) => r.id);
    if (gone.length) {
      const ids = JSON.stringify(gone);
      await db.prepare("UPDATE automations SET status='off' WHERE id IN (SELECT value FROM json_each(?))").bind(ids).run();
      await dropWaiting(db, 'AUTOMATION_INACTIVE', now, 'automation_id IN (SELECT value FROM json_each(?))', ids);
    }
  }

  if (body.engine) {
    const cap = Number(body.engine.max_per_hour) || DEFAULT_MAX_PER_HOUR;
    await setState(db, 'engine', { paused: Boolean(body.engine.paused), max_per_hour: Math.max(1, Math.min(MAX_PER_HOUR_LIMIT, cap)) });
    if (body.engine.clear_alert) { await setState(db, 'blocked', null); await setState(db, 'throttled', null); }
  }

  for (const { automation_id: automation, comment_id: comment, action } of actions) {
    const row = await db.prepare('SELECT * FROM events WHERE automation_id=? AND comment_id=?').bind(automation, comment).first();
    if (!row || !['failed', 'uncertain', 'done'].includes(row.state)) continue;
    if (action === 'retry') {
      if (row.state !== 'done' && ['failed', 'uncertain'].includes(row.dm_state)) {
        await updateEvent(db, row.id, now, { state: 'queued', dm_state: 'pending', reason: null, detail: null, attempts: 0, next_attempt_at: null });
      } else if (row.dm_state === 'sent' && ['failed', 'uncertain'].includes(row.reply_state)) {
        await updateEvent(db, row.id, now, { state: 'queued', reply_state: 'pending', reason: null, detail: null, attempts: 0, next_attempt_at: null });
      }
    } else if (action === 'dismiss' && row.state !== 'done') {
      await updateEvent(db, row.id, now, { state: row.dm_state === 'sent' ? 'done' : 'skipped', reason: 'DISMISSED', next_attempt_at: null });
    }
  }

  const [seq, id] = Array.isArray(body.since) ? body.since.map(Number) : [0, 0];
  const events = (await db.prepare(
    'SELECT * FROM events WHERE seq>?1 OR (seq=?1 AND id>?2 AND seq>0) ORDER BY seq, id LIMIT ?3',
  ).bind(seq || 0, id || 0, REPORT_PAGE).all()).results;
  const last = events[events.length - 1];
  const automations = (await db.prepare('SELECT id,status,last_polled_at,last_poll_error,first_dm_at FROM automations').all()).results;
  const state = await readState(db);
  return {
    protocol: 1,
    events,
    cursor: last ? [last.seq, last.id] : [seq || 0, id || 0],
    more: events.length === REPORT_PAGE,
    automations,
    blocked: state.blocked || null,
    throttled: state.throttled || null,
    last_run: state.automations_last_run || null,
  };
}
