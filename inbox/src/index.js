// Cloudflare Worker: every five minutes it copies the Instagram chats into its database, and serves them to
//  - the owner's computer (/v1/..., with the key only that computer has), and
//  - the AI assistants the owner signed in (/mcp, OAuth).
// On its own it only reads Instagram. A reply goes out only when an assistant is asked to send one, and only if the
// owner switched sending on and accepted it for that assistant.
import { answer } from './mcp.js';
import { metaReader } from './meta.js';
import * as oauth from './oauth.js';
import { getChat, listChats, markChat, status } from './store.js';
import { syncChats, writeState } from './sync.js';

// Not exported: Cloudflare's local runtime refuses an entry file that exports anything but functions.
const PROTOCOL = 1;
const MAX_BODY = 20_000;

const json = (body, statusCode = 200) =>
  new Response(JSON.stringify(body), { status: statusCode, headers: { 'Content-Type': 'application/json', 'Cache-Control': 'no-store' } });

async function ownerAllowed(request, env) {
  const key = env.INBOX_KEY || '';
  if (key.length < 32) return false;
  return oauth.sameText(request.headers.get('Authorization') || '', `Bearer ${key}`);
}

async function owner(request, env, pathname, options, now) {
  const overview = async () => ({ protocol: PROTOCOL, assistants: await oauth.connected(env, now), ...await status(env, now) });
  if (request.method === 'GET' && pathname === '/v1/status') return json(await overview());
  if (request.method === 'GET' && pathname === '/v1/check') {
    const who = await metaReader(env, options).checkIdentity();
    return json({ protocol: PROTOCOL, account: who.username });
  }
  if (request.method !== 'POST') return json({ error: 'non trovato' }, 404);
  const text = await request.text();
  if (text.length > MAX_BODY) return json({ error: 'richiesta troppo grande' }, 413);
  const body = JSON.parse(text || '{}');
  if (pathname === '/v1/chats') return json({ protocol: PROTOCOL, ...await listChats(env, body, now) });
  if (pathname === '/v1/chat') return json({ protocol: PROTOCOL, chat: await getChat(env, body.id, now) });
  if (pathname === '/v1/mark') return json({ protocol: PROTOCOL, chat: await markChat(env, body.id, body, now) });
  if (pathname === '/v1/sync') {
    await syncChats(env, options);
    return json(await overview());
  }
  if (pathname === '/v1/revoke') {
    await oauth.revokeAll(env);
    return json(await overview());
  }
  if (pathname === '/v1/start') {
    await writeState(env.DB, 'stopped', false);
    return json(await overview());
  }
  if (pathname === '/v1/wipe') {
    // Before switching off: no more reading, and nothing of the chats stays behind.
    await writeState(env.DB, 'stopped', true);
    await oauth.revokeAll(env);
    for (const table of ['messages', 'chats', 'sends']) await env.DB.prepare(`DELETE FROM ${table}`).run();
    await env.DB.prepare("DELETE FROM state WHERE key='sync'").run();
    return json({ protocol: PROTOCOL, wiped: true });
  }
  return json({ error: 'non trovato' }, 404);
}

async function assistant(request, env, url, options, now) {
  const who = await oauth.signedIn(env, request, now);
  if (!who) {
    return new Response(JSON.stringify({ error: 'invalid_token' }), {
      status: 401,
      headers: {
        'Content-Type': 'application/json',
        'WWW-Authenticate': `Bearer resource_metadata="${url.origin}/.well-known/oauth-protected-resource/mcp", scope="${oauth.SCOPE}"`,
      },
    });
  }
  if (request.method !== 'POST') return new Response(null, { status: 405, headers: { Allow: 'POST' } });
  const text = await request.text();
  if (text.length > MAX_BODY) return json({ error: 'richiesta troppo grande' }, 413);
  let message;
  try {
    message = JSON.parse(text);
  } catch {
    return json({ jsonrpc: '2.0', id: null, error: { code: -32700, message: 'Parse error' } }, 400);
  }
  // An assistant is answered from the copy, never made to wait for a reading of Instagram: it can take more than a
  // minute, longer than an assistant waits. The five-minute schedule keeps the copy fresh. Sending reads one chat only.
  const reply = await answer(env, message, now, { ...options, send: who.send });
  return reply ? json(reply) : new Response(null, { status: 202 });
}

export async function handle(request, env, options = {}) {
  const now = (options.now || (() => Math.floor(Date.now() / 1000)))();
  const url = new URL(request.url);
  const { pathname } = url;
  const get = request.method === 'GET';
  const post = request.method === 'POST';
  try {
    if (pathname === '/mcp') return await assistant(request, env, url, options, now);
    if (pathname.startsWith('/v1/')) {
      if (!(await ownerAllowed(request, env))) return json({ error: 'non autorizzato' }, 401);
      return await owner(request, env, pathname, options, now);
    }
    if (get && (pathname === '/.well-known/oauth-protected-resource' || pathname === '/.well-known/oauth-protected-resource/mcp')) {
      return oauth.protectedResource(url.origin);
    }
    if (get && pathname === '/.well-known/oauth-authorization-server') return oauth.authorizationServer(url.origin);
    if (get && pathname === '/authorize') return await oauth.authorizePage(env, url);
    if (post && ['/authorize', '/register', '/token'].includes(pathname)) {
      const text = await request.text();
      if (text.length > MAX_BODY) return json({ error: 'invalid_request' }, 413);
      if (pathname === '/register') return await oauth.register(env, text, now);
      if (pathname === '/token') return await oauth.token(env, text, now);
      return await oauth.authorizeSubmit(env, url, text, now);
    }
  } catch (error) {
    // Only the owner gets the reason; a stranger learns nothing about the inside.
    if (pathname.startsWith('/v1/')) return json({ error: String(error.message || error).slice(0, 500) }, 400);
    return json({ error: 'server_error' }, 500);
  }
  return json({ error: 'non trovato' }, 404);
}

export default {
  fetch: (request, env) => handle(request, env),
  scheduled: async (_event, env) => { await syncChats(env); },
};
