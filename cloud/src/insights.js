// The numbers of the published posts, read by the cloud so the PC can stay off. Read-only on Instagram, and the
// same schedule as Service.sync_insights on the PC: one reading per post at 24 h, 3, 7, 14 and 30 days.
import { metaClient } from './meta.js';
import { iso } from './rules.js';

export const MILESTONES = [24, 72, 168, 336, 720];
const FOLLOWERS_EVERY = 20 * 3600;
const RETRY_AFTER = 3600;
const PAGE = 100;

/** The reading a post of this age should have by now, as SQL: the largest milestone it has passed. */
const DUE = `CASE ${[...MILESTONES].reverse().map((m) => `WHEN ?1 - published_at >= ${m * 3600} THEN ${m}`).join(' ')} ELSE 0 END`;

/** At most one thing per run: the daily follower count, or one post that is due. Returns what it did, or null. */
export async function runInsights(env, options = {}) {
  const now = (options.now || (() => Math.floor(Date.now() / 1000)))();
  const db = env.DB;
  const due = await db.prepare(
    `SELECT * FROM media WHERE done < ${DUE} AND (next_try IS NULL OR next_try <= ?1) ORDER BY published_at DESC LIMIT 1`,
  ).bind(now).first();
  if (due) return readPost(env, options, due, now);

  const any = await db.prepare('SELECT 1 AS x FROM media LIMIT 1').first();
  if (!any) return null;
  const last = await db.prepare("SELECT value FROM state WHERE key='followers_at'").first();
  if (last && Number(last.value) > now - FOLLOWERS_EVERY) return null;
  // Written first: a refusal is not asked again every minute.
  await db.prepare('INSERT INTO state(key,value) VALUES(?1,?2) ON CONFLICT(key) DO UPDATE SET value=?2')
    .bind('followers_at', String(now)).run();
  try {
    const profile = await metaClient(env, options).profileCounts();
    if (!Number.isInteger(profile.followers_count)) return null;
    await db.prepare('INSERT OR REPLACE INTO followers(taken_at,followers,media_count) VALUES(?,?,?)')
      .bind(iso(now), profile.followers_count, Number.isInteger(profile.media_count) ? profile.media_count : null).run();
    return { followers: true };
  } catch {
    return null;
  }
}

async function readPost(env, options, post, now) {
  const db = env.DB;
  const meta = metaClient(env, options);
  const age = (now - post.published_at) / 3600;
  const milestone = Math.max(...MILESTONES.filter((m) => m <= age));
  let insights;
  let fields = {};
  try {
    insights = await meta.mediaInsights(post.media_id);
    fields = await meta.mediaCounters(post.media_id);
  } catch (error) {
    // Nothing readable came back (no connection, Meta down): try again in an hour. A refusal is stored below.
    await db.prepare('UPDATE media SET next_try=? WHERE media_id=?').bind(now + RETRY_AFTER, post.media_id).run();
    return { retry: post.media_id, error: String(error.message).slice(0, 200) };
  }
  await db.prepare(
    'INSERT INTO readings(media_id,taken_at,milestone,age_hours,metrics,unavailable,fields,error) VALUES(?,?,?,?,?,?,?,?)',
  ).bind(post.media_id, iso(now), milestone, Math.round(age * 100) / 100, JSON.stringify(insights.values),
    JSON.stringify(insights.unavailable), JSON.stringify(fields), insights.error ? insights.error.slice(0, 500) : null).run();
  await db.prepare('UPDATE media SET done=?, next_try=NULL WHERE media_id=?').bind(milestone, post.media_id).run();
  return { read: post.media_id, milestone };
}

/** The PC says which posts exist (including those it published itself) and gets the readings it does not have. */
export async function syncInsights(env, body) {
  const db = env.DB;
  const media = Array.isArray(body.media) ? body.media : [];
  if (media.length > 20) throw new Error('Richiesta non valida');
  for (const item of media) {
    if (!/^\d{5,40}$/.test(String(item.media_id)) || !Number.isInteger(item.published_at) || !Number.isInteger(item.done)) {
      throw new Error('Post non valido');
    }
    await db.prepare(
      `INSERT INTO media(media_id,published_at,done) VALUES(?1,?2,?3)
       ON CONFLICT(media_id) DO UPDATE SET published_at=?2, done=MAX(media.done,?3)`,
    ).bind(String(item.media_id), item.published_at, item.done).run();
  }
  const since = Number(body.since) || 0;
  const readings = (await db.prepare('SELECT * FROM readings WHERE id>? ORDER BY id LIMIT ?').bind(since, PAGE).all()).results;
  const followers = (await db.prepare('SELECT * FROM followers WHERE taken_at>? ORDER BY taken_at LIMIT ?')
    .bind(String(body.followers_since || ''), PAGE).all()).results;
  return {
    protocol: 1,
    readings,
    followers,
    cursor: readings.length ? readings[readings.length - 1].id : since,
    more: readings.length === PAGE,
  };
}
