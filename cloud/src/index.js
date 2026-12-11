// Cloudflare Worker: every minute publishes the queued posts and answers comments; talks to the PC over a private address.
// Every request needs the key only this PC has (CLOUD_KEY); there is nothing public here.
import { runAutomations, syncAutomations } from './automations.js';
import { runInsights, syncInsights } from './insights.js';
import { isVideo, metaClient } from './meta.js';
import { runDue } from './publisher.js';

export const PROTOCOL = 1;
/** What this cloud can publish besides carousels: the PC sends a post of these kinds only if it is listed. */
export const FEATURES = ['photo', 'reel', 'story'];
/** How far back the PC is told what happened: longer than any realistic absence. */
const HISTORY_SECONDS = 90 * 24 * 3600;
const MAX_BODY = 2_000_000;

const json = (body, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json', 'Cache-Control': 'no-store' } });

async function sameText(a, b) {
  const encoder = new TextEncoder();
  const [x, y] = await Promise.all([a, b].map((v) => crypto.subtle.digest('SHA-256', encoder.encode(v))));
  const left = new Uint8Array(x);
  const right = new Uint8Array(y);
  let difference = 0;
  for (let i = 0; i < left.length; i += 1) difference |= left[i] ^ right[i];
  return difference === 0;
}

async function allowed(request, env) {
  const key = env.CLOUD_KEY || '';
  if (key.length < 32) return false;
  return sameText(request.headers.get('Authorization') || '', `Bearer ${key}`);
}

const isText = (v, max) => typeof v === 'string' && v.length > 0 && v.length <= max;

function checkJob(job) {
  const ok = job && isText(job.id, 64) && isText(job.draft_id, 64) && Number.isInteger(job.publish_at)
    && Number.isInteger(job.grace_minutes) && job.grace_minutes >= 5 && job.grace_minutes <= 1440
    // Only a story (one file) has no text.
    && typeof job.caption === 'string' && job.caption.length <= 2200 * 4 && Array.isArray(job.urls)
    && (job.caption.length > 0 || job.urls.length === 1) && job.urls.length >= 1 && job.urls.length <= 20
    && job.urls.every((u) => isText(u, 2048) && u.startsWith('https://')) && Array.isArray(job.user_tags)
    && (!isVideo(job.urls[0]) || job.urls.length <= 2);
  if (!ok) throw new Error('Post non valido');
}

/**
 * The PC sends the posts to copy (`jobs`) and the ids of everything it still has in its queue (`keep`).
 * A post the cloud already started, finished or published is never changed by what the PC sends.
 */
export async function sync(env, body, now) {
  const db = env.DB;
  const jobs = Array.isArray(body.jobs) ? body.jobs : [];
  const keep = Array.isArray(body.keep) ? body.keep.filter((id) => isText(id, 64)) : null;
  if (!keep || jobs.length > 20 || keep.length > 5000) throw new Error('Richiesta non valida');
  jobs.forEach(checkJob);

  for (const job of jobs) {
    await db.prepare(
      `INSERT INTO jobs(id,draft_id,publish_at,grace_minutes,caption,urls,user_tags,label,status,updated_at)
       VALUES(?1,?2,?3,?4,?5,?6,?7,?8,'scheduled',?9)
       ON CONFLICT(id) DO UPDATE SET
         attempts=CASE WHEN jobs.publish_at<>?3 THEN 0 ELSE jobs.attempts END,
         not_before=CASE WHEN jobs.publish_at<>?3 THEN NULL ELSE jobs.not_before END,
         publish_at=?3, grace_minutes=?4, caption=?5, urls=?6, user_tags=?7, label=?8, status='scheduled', updated_at=?9
       WHERE jobs.status IN ('scheduled','cancelled')`,
    ).bind(job.id, job.draft_id, job.publish_at, job.grace_minutes, job.caption, JSON.stringify(job.urls),
      JSON.stringify(job.user_tags), String(job.label || '').slice(0, 120), now).run();
  }

  // Whatever the PC no longer has in its queue was cancelled there.
  await db.prepare(
    "UPDATE jobs SET status='cancelled', updated_at=?1 WHERE status='scheduled' AND id NOT IN (SELECT value FROM json_each(?2))",
  ).bind(now, JSON.stringify(keep)).run();

  return report(env, now);
}

async function report(env, now) {
  const rows = (await env.DB.prepare(
    "SELECT id,draft_id,status,attempts,media_id,finished_at,last_error,publish_at FROM jobs WHERE status='scheduled' OR status='running' OR updated_at>?1",
  ).bind(now - HISTORY_SECONDS).all()).results;
  const last = await env.DB.prepare("SELECT value FROM state WHERE key='last_run'").first();
  return { protocol: PROTOCOL, features: FEATURES, now, last_run: last ? Number(last.value) : null, jobs: rows };
}

export async function handle(request, env, options = {}) {
  const now = (options.now || (() => Math.floor(Date.now() / 1000)))();
  if (!(await allowed(request, env))) return json({ error: 'non autorizzato' }, 401);
  const { pathname } = new URL(request.url);
  try {
    if (request.method === 'GET' && pathname === '/v1/status') return json(await report(env, now));
    if (request.method === 'GET' && pathname === '/v1/check') {
      // Read-only on Meta: does the token the cloud holds open the right account?
      const who = await metaClient(env, options).checkIdentity();
      return json({ protocol: PROTOCOL, account: who.username });
    }
    const posted = { '/v1/sync': sync, '/v1/automations': syncAutomations, '/v1/insights': syncInsights };
    if (request.method === 'POST' && Object.hasOwn(posted, pathname)) {
      const text = await request.text();
      if (text.length > MAX_BODY) return json({ error: 'richiesta troppo grande' }, 413);
      return json(await posted[pathname](env, JSON.parse(text), now));
    }
  } catch (error) {
    return json({ error: String(error.message || error).slice(0, 500) }, 400);
  }
  return json({ error: 'non trovato' }, 404);
}

/** One minute of the cloud: posts first; then a reading of numbers if one is due, otherwise the comments. */
export async function everyMinute(env, options = {}) {
  const posts = await runDue(env, options);
  if (posts.some((r) => r.status !== 'missed')) return { posts, insights: null, automations: null };
  // Readings are a handful a day: the comments just wait for the next minute.
  const insights = await runInsights(env, options).catch(() => null);
  if (insights) return { posts, insights, automations: null };
  return { posts, insights, automations: await runAutomations(env, options) };
}

export default {
  fetch: (request, env) => handle(request, env),
  // Awaited by the runtime: preparing a video can take several minutes.
  scheduled: async (_event, env) => { await everyMinute(env); },
};
