// A stand-in for Cloudflare's database (on Node's own SQLite) and for Instagram's conversations. No network.
import { readFileSync } from 'node:fs';
import { DatabaseSync } from 'node:sqlite';

export function fakeD1() {
  const sqlite = new DatabaseSync(':memory:');
  sqlite.exec(readFileSync(new URL('../schema.sql', import.meta.url), 'utf8'));
  const counter = { queries: 0 };
  const prepare = (sql) => {
    const order = [];
    const plain = sql.replace(/\?(\d+)/g, (_, n) => { order.push(Number(n) - 1); return '?'; });
    const make = (args) => {
      const values = () => (order.length ? order.map((i) => args[i]) : args);
      const counted = (work) => async () => { counter.queries += 1; return work(); };
      return {
        bind: (...next) => make(next),
        run: counted(() => ({ meta: { changes: Number(sqlite.prepare(plain).run(...values()).changes) } })),
        first: counted(() => sqlite.prepare(plain).get(...values()) ?? null),
        all: counted(() => ({ results: sqlite.prepare(plain).all(...values()) })),
      };
    };
    return make([]);
  };
  return { prepare, sqlite, counter };
}

export const TOKEN = 'SECRET-TOKEN-0123456789';
export const KEY = 'k'.repeat(40);
export const PASSWORD = 'codice-di-prova-molto-lungo-123';
export const NOW = 1_800_000_000;
export const ME = { id: '1789', username: 'repertica_demo' };

export function environment(db = fakeD1(), extra = {}) {
  return {
    DB: db, INBOX_KEY: KEY, INBOX_PASSWORD: PASSWORD, IG_ACCESS_TOKEN: TOKEN, IG_USER_ID: ME.id,
    IG_EXPECTED_USERNAME: ME.username, IG_API_MODE: 'unified', TIMEZONE: 'Europe/Rome', ...extra,
  };
}

const stamp = (seconds) => new Date(seconds * 1000).toISOString().replace(/\.\d+Z$/, '+0000');
let serial = 0;

/** A message `ago` seconds before NOW. `from` is 'them' or 'me'; `extra` carries story, attachments... */
export function message(from, text, ago, extra = {}) {
  serial += 1;
  return { id: `m${serial}`, at: NOW - ago, from, text, extra };
}

export function chat(id, messages, extra = {}) {
  return { id, peer: `user_${id}`, messages, ...extra };
}

/** `world.chats` is what Instagram holds; `world.calls` what was asked; `world.fail` breaks every call. */
export function fakeInstagram(world = {}) {
  world.chats ||= [];
  world.calls = [];
  const reply = (body, status = 200) => ({ ok: status < 400, status, json: async () => body });
  const updated = (item) => Math.max(...item.messages.map((m) => m.at), item.touched || 0);
  const fetcher = async (url, options) => {
    const address = new URL(url);
    const path = address.pathname.split('/').slice(2).join('/');
    world.calls.push({ method: options.method, path, after: address.searchParams.get('after') });
    if (world.fail === 'network') throw new TypeError('network down');
    if (world.fail === 'token') return reply({ error: { message: `bad token ${TOKEN}`, code: 190 } }, 401);
    if (path === 'me/assigned_instagram_accounts') return reply({ data: [ME] });
    if (path.endsWith('/conversations')) {
      const limit = Number(address.searchParams.get('limit'));
      const from = Number(address.searchParams.get('after') || 0);
      const sorted = [...world.chats].sort((a, b) => updated(b) - updated(a));
      const data = sorted.slice(from, from + limit).map((item) => ({
        id: item.id, updated_time: stamp(updated(item)),
        participants: { data: [ME, { id: `p-${item.id}`, username: item.peer }] },
      }));
      const next = from + limit < sorted.length;
      return reply({ data, paging: next ? { cursors: { after: String(from + limit) }, next: 'https://graph.example/next' } : {} });
    }
    const found = world.chats.find((item) => item.id === path);
    if (!found || found.unreadable) return reply({ error: { message: 'Unsupported request - method type: get', code: 100 } }, 400);
    const data = [...found.messages].sort((a, b) => b.at - a.at).slice(0, 20).map((m) => ({
      id: m.id, created_time: stamp(m.at), message: m.text,
      from: m.from === 'me' ? ME : { id: `p-${found.id}`, username: found.peer }, ...m.extra,
    }));
    return reply({ messages: { data } });
  };
  return { world, fetcher, now: () => world.clock || NOW };
}
