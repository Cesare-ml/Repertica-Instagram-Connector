// A stand-in for Cloudflare's database (on Node's own SQLite) and for Instagram. No network.
import { readFileSync } from 'node:fs';
import { DatabaseSync } from 'node:sqlite';

export function fakeD1() {
  const sqlite = new DatabaseSync(':memory:');
  sqlite.exec(readFileSync(new URL('../schema.sql', import.meta.url), 'utf8'));
  const prepare = (sql) => {
    const order = [];
    const plain = sql.replace(/\?(\d+)/g, (_, n) => { order.push(Number(n) - 1); return '?'; });
    const make = (args) => {
      const values = () => (order.length ? order.map((i) => args[i]) : args);
      return {
        bind: (...next) => make(next),
        run: async () => ({ meta: { changes: Number(sqlite.prepare(plain).run(...values()).changes) } }),
        first: async () => sqlite.prepare(plain).get(...values()) ?? null,
        all: async () => ({ results: sqlite.prepare(plain).all(...values()) }),
      };
    };
    return make([]);
  };
  return { prepare, sqlite };
}

export const TOKEN = 'SECRET-TOKEN-0123456789';
export const KEY = 'k'.repeat(40);

export function environment(db = fakeD1(), extra = {}) {
  return {
    DB: db, CLOUD_KEY: KEY, IG_ACCESS_TOKEN: TOKEN, IG_USER_ID: '1789', IG_EXPECTED_USERNAME: 'repertica_demo',
    IG_API_MODE: 'unified', ...extra,
  };
}

/** `world.calls` lists what was asked; `world.fail` makes a step go wrong: {'media_publish': 'error' | 'network'}. */
export function fakeInstagram(world = {}) {
  world.calls = [];
  world.published = [];
  world.comments ||= [];
  world.dms = [];
  world.replies = [];
  world.fail ||= {};
  let next = 100;
  const reply = (body, status = 200) => ({ ok: status < 400, status, json: async () => body });
  const fetcher = async (url, options) => {
    const { pathname } = new URL(url);
    const path = pathname.split('/').slice(2).join('/');
    const isJson = options.headers?.['Content-Type'] === 'application/json';
    const params = !options.body ? {} : isJson ? JSON.parse(options.body) : Object.fromEntries(new URLSearchParams(options.body));
    world.calls.push({ method: options.method, path, params });
    let step = 'status';
    if (path === 'me/assigned_instagram_accounts') step = 'identity';
    else if (path === '1789/media') step = params.media_type === 'CAROUSEL' ? 'carousel' : 'child';
    else if (path === '1789/media_publish') step = 'media_publish';
    else if (path === '1789/messages') step = 'dm';
    else if (path.endsWith('/comments')) step = 'comments';
    else if (path.endsWith('/replies')) step = 'reply';
    else if (path.endsWith('/insights')) step = 'insights';
    else if (new URL(url).searchParams.get('fields') === 'followers_count,media_count') step = 'profile';
    else if (new URL(url).searchParams.get('fields') === 'like_count,comments_count') step = 'counters';
    if (world.fail[step] === 'network') throw new TypeError('network down');
    if (world.fail[step] === 'error') return reply({ error: { message: `no way ${TOKEN}`, code: 9004 } }, 400);
    if (world.fail[step] === 'rate') return reply({ error: { message: 'slow down', code: 613 } }, 400);
    if (world.fail[step] === 'token') return reply({ error: { message: 'bad token', code: 190 } }, 401);
    if (world.fail[step] === 'server') return reply({ error: { message: 'oops', code: 1 } }, 500);
    if (step === 'comments') return reply({ data: world.comments });
    if (step === 'insights') {
      const asked = new URL(url).searchParams.get('metric').split(',');
      return reply({ data: asked.map((name, i) => ({ name, values: [{ value: 100 + i }] })) });
    }
    if (step === 'profile') return reply({ followers_count: world.followers || 112, media_count: 5 });
    if (step === 'counters') return reply({ like_count: 7, comments_count: 2 });
    if (step === 'dm') { world.dms.push({ to: params.recipient.comment_id, text: params.message.text }); return reply({ message_id: `m${world.dms.length}` }); }
    if (step === 'reply') { world.replies.push({ to: path.split('/')[0], text: params.message }); return reply({ id: `r${world.replies.length}` }); }
    if (step === 'identity') return reply({ data: [{ id: '1789', username: world.username || 'repertica_demo' }] });
    if (step === 'child' || step === 'carousel') { next += 1; return reply({ id: String(next) }); }
    if (step === 'media_publish') { world.published.push(params.creation_id); return reply({ id: `9000${world.published.length}` }); }
    return reply({ status_code: 'FINISHED' });
  };
  return { world, fetcher, sleep: async () => {} };
}

export function post(id, publishAt, extra = {}) {
  return {
    id, draft_id: `draft-${id}`, publish_at: publishAt, grace_minutes: 120, caption: 'Una didascalia #arte',
    urls: ['https://img.example/1.jpg', 'https://img.example/2.jpg'], user_tags: [], label: `Post ${id}`, ...extra,
  };
}
