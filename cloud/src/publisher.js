// One run of the cloud publisher (every minute). The same promises as the PC's `run_due`:
//   - a post later than its grace window is closed as 'missed', never published stale;
//   - a failure that certainly sent nothing to Instagram is retried after 5 and 15 minutes;
//   - anything uncertain becomes 'needs_review' and is NEVER retried by itself.
import { PrePublishError, metaClient } from './meta.js';

const RETRY_DELAYS_MINUTES = [5, 15];
const MAX_ATTEMPTS = 3;
const STALE_RUNNING_MINUTES = 15;
/** 'missed' posts closed in one run (they need no call to Meta). The free plan allows 50 database queries per run. */
const MAX_PER_RUN = 10;

export async function runDue(env, options = {}) {
  const clock = options.now || (() => Math.floor(Date.now() / 1000));
  const now = clock();
  const db = env.DB;
  const results = [];

  await db.prepare('INSERT INTO state(key,value) VALUES(?1,?2) ON CONFLICT(key) DO UPDATE SET value=?2')
    .bind('last_run', String(now)).run();

  // A run that died half way through a publication: the outcome is unknown.
  await db.prepare(
    "UPDATE jobs SET status='needs_review', finished_at=?1, updated_at=?1, last_error=?2 WHERE status='running' AND claimed_at<?3",
  ).bind(now, 'Interrotto durante la pubblicazione: controlla il profilo prima di qualsiasi nuovo tentativo',
    now - STALE_RUNNING_MINUTES * 60).run();

  for (let handled = 0; handled < MAX_PER_RUN; handled += 1) {
    const job = await db.prepare(
      "SELECT * FROM jobs WHERE status='scheduled' AND publish_at<=?1 AND (not_before IS NULL OR not_before<=?1) ORDER BY publish_at LIMIT 1",
    ).bind(now).first();
    if (!job) break;

    // Atomic claim: two runs can never take the same post.
    const claim = await db.prepare("UPDATE jobs SET status='running', claimed_at=?1, updated_at=?1 WHERE id=?2 AND status='scheduled'")
      .bind(now, job.id).run();
    if (claim.meta.changes !== 1) continue;

    const late = Math.floor((now - job.publish_at) / 60);
    if (now - job.publish_at > job.grace_minutes * 60) {
      const message = `In ritardo di ${late} minuti (limite ${job.grace_minutes}): non pubblicato. Dagli un nuovo orario.`;
      await finish(db, job.id, 'missed', clock(), { error: message });
      results.push({ id: job.id, status: 'missed' });
      continue;
    }

    const meta = metaClient(env, options);
    let container;
    try {
      container = await meta.preparePost(JSON.parse(job.urls), job.caption, JSON.parse(job.user_tags));
    } catch (error) {
      const message = `Nulla è stato pubblicato: ${error.message}`.slice(0, 1000);
      const attempts = job.attempts + 1;
      const retryAt = now + RETRY_DELAYS_MINUTES[Math.min(attempts - 1, RETRY_DELAYS_MINUTES.length - 1)] * 60;
      if (error instanceof PrePublishError && attempts < MAX_ATTEMPTS && retryAt - job.publish_at <= job.grace_minutes * 60) {
        await db.prepare(
          "UPDATE jobs SET status='scheduled', attempts=?1, not_before=?2, last_error=?3, claimed_at=NULL, updated_at=?4 WHERE id=?5",
        ).bind(attempts, retryAt, message, clock(), job.id).run();
        results.push({ id: job.id, status: 'retry_scheduled' });
      } else {
        await finish(db, job.id, 'failed', clock(), { error: message });
        results.push({ id: job.id, status: 'failed' });
      }
      break;                                  // one conversation with Meta per run
    }

    try {
      const mediaId = await meta.publishContainer(container);
      await finish(db, job.id, 'published', clock(), { mediaId });
      // Its numbers are read from here too. A failure to note it never turns a published post into a doubt.
      // A story has no text; its numbers vanish with it after a day, so they are not read.
      if (job.caption !== '') {
        await db.prepare('INSERT OR IGNORE INTO media(media_id,published_at) VALUES(?,?)').bind(mediaId, clock()).run().catch(() => {});
      }
      results.push({ id: job.id, status: 'published', media_id: mediaId });
    } catch (error) {
      await finish(db, job.id, 'needs_review', clock(), { error: `Pubblicazione incerta, controlla il profilo. ${error.message}` });
      results.push({ id: job.id, status: 'needs_review' });
    }
    break;
  }
  return results;
}

async function finish(db, id, status, at, { mediaId = null, error = null } = {}) {
  await db.prepare('UPDATE jobs SET status=?1, finished_at=?2, updated_at=?2, media_id=?3, last_error=?4 WHERE id=?5')
    .bind(status, at, mediaId, error ? error.slice(0, 1000) : null, id).run();
}
