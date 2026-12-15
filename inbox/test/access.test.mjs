// Who gets in: the sign-in of the assistants, the MCP server, and the owner's private address.
import test from 'node:test';
import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';
import { handle } from '../src/index.js';
import { KEY, NOW, PASSWORD, TOKEN, chat, environment, fakeInstagram, message } from './support.mjs';

const HOST = 'https://inbox.example';
const CALLBACK = 'https://chatgpt.com/connector/oauth/abc';
const VERIFIER = 'v'.repeat(64);
const CHALLENGE = createHash('sha256').update(VERIFIER).digest('base64url');

test('the entry file exports only what Cloudflare accepts there', async () => {
  for (const [name, value] of Object.entries(await import('../src/index.js'))) {
    assert.ok(typeof value === 'function' || (value !== null && typeof value === 'object' && !Array.isArray(value)), name);
  }
});

function world() {
  const env = environment();
  const insta = fakeInstagram({ chats: [chat('a', [message('them', 'Quanto costa?', 3600)])] });
  const call = (path, { method = 'GET', body, headers = {}, at = NOW } = {}) => handle(
    new Request(HOST + path, { method, body, headers }), env, { ...insta, now: () => at },
  );
  return { env, insta, call };
}

const form = (values) => ({
  method: 'POST', body: new URLSearchParams(values).toString(), headers: { 'Content-Type': 'application/x-www-form-urlencoded' },
});

async function register(call, redirect = CALLBACK) {
  return call('/register', { method: 'POST', body: JSON.stringify({ redirect_uris: [redirect], client_name: 'ChatGPT' }) });
}

const request = (clientId, extra = {}) => ({
  response_type: 'code', client_id: clientId, redirect_uri: CALLBACK, state: 'st-1', code_challenge: CHALLENGE,
  code_challenge_method: 'S256', resource: `${HOST}/mcp`, ...extra,
});

async function codeFor(call, clientId) {
  const answer = await call('/authorize', form({ ...request(clientId), access_code: PASSWORD }));
  assert.equal(answer.status, 302);
  return new URL(answer.headers.get('Location'));
}

const exchange = (call, clientId, code, extra = {}, at = NOW) => call('/token', {
  ...form({ grant_type: 'authorization_code', client_id: clientId, redirect_uri: CALLBACK, code, code_verifier: VERIFIER, ...extra }), at,
});

async function signIn(call) {
  const { client_id: clientId } = await (await register(call)).json();
  const location = await codeFor(call, clientId);
  const tokens = await (await exchange(call, clientId, location.searchParams.get('code'))).json();
  return { clientId, tokens };
}

const rpc = (call, token, method, params = {}, at = NOW) => call('/mcp', {
  method: 'POST', at, headers: { Authorization: `Bearer ${token}`, 'Content-Type': 'application/json' },
  body: JSON.stringify({ jsonrpc: '2.0', id: 1, method, params }),
});

test('an assistant finds out how to sign in', async () => {
  const { call } = world();
  const refused = await call('/mcp', { method: 'POST', body: '{}' });
  assert.equal(refused.status, 401);
  assert.match(refused.headers.get('WWW-Authenticate'), /resource_metadata="https:\/\/inbox\.example\/\.well-known\/oauth-protected-resource\/mcp"/);
  const resource = await (await call('/.well-known/oauth-protected-resource/mcp')).json();
  assert.deepEqual([resource.resource, resource.authorization_servers], [`${HOST}/mcp`, [HOST]]);
  const server = await (await call('/.well-known/oauth-authorization-server')).json();
  assert.equal(server.registration_endpoint, `${HOST}/register`);
  assert.deepEqual(server.code_challenge_methods_supported, ['S256']);
});

test('only known assistants can register', async () => {
  const { call } = world();
  for (const bad of ['https://evil.example/cb', 'http://chatgpt.com/cb', 'https://chatgpt.com.evil.example/cb',
    'https://user@chatgpt.com/cb', 'javascript:alert(1)']) {
    assert.equal((await register(call, bad)).status, 400, bad);
  }
  for (const good of [CALLBACK, 'https://claude.ai/api/mcp/auth_callback', 'http://localhost:5173/cb', 'http://127.0.0.1:8/cb']) {
    assert.equal((await register(call, good)).status, 201, good);
  }
});

test('the code page names the destination and lets in only the owner\'s code', async () => {
  const { env, call } = world();
  const { client_id: clientId } = await (await register(call)).json();
  const page = await call(`/authorize?${new URLSearchParams(request(clientId, { state: '"><script>x</script>' }))}`);
  assert.equal(page.status, 200);
  const html = await page.text();
  assert.match(html, /chatgpt\.com/);
  assert.match(html, /Non può inviare messaggi/);
  assert.doesNotMatch(html, /<script>/);
  assert.equal(page.headers.get('X-Frame-Options'), 'DENY');
  assert.match(page.headers.get('Content-Security-Policy'), /form-action 'self' https:\/\/chatgpt\.com https:;/);

  const wrong = await call('/authorize', form({ ...request(clientId), access_code: 'sbagliato' }));
  assert.equal(wrong.status, 401);
  assert.equal(wrong.headers.get('Location'), null);
  const other = await call('/authorize', form({ ...request(clientId, { redirect_uri: 'https://chatgpt.com/other' }), access_code: PASSWORD }));
  assert.equal(other.status, 400);
  const plain = await call('/authorize', form({ ...request(clientId, { code_challenge_method: 'plain' }), access_code: PASSWORD }));
  assert.equal(plain.status, 400);

  env.INBOX_PASSWORD = 'corto';
  const short = await call('/authorize', form({ ...request(clientId), access_code: 'corto' }));
  assert.equal(short.status, 401, 'a code too short to be safe lets nobody in');
});

test('a code works once, with the right verifier, for five minutes', async () => {
  const { call } = world();
  const { client_id: clientId } = await (await register(call)).json();
  const location = await codeFor(call, clientId);
  assert.equal(location.origin + location.pathname, CALLBACK);
  assert.equal(location.searchParams.get('state'), 'st-1');
  assert.equal(location.searchParams.get('iss'), HOST);
  const code = location.searchParams.get('code');
  assert.equal((await exchange(call, clientId, code, { code_verifier: 'w'.repeat(64) })).status, 400);
  assert.equal((await exchange(call, clientId, code)).status, 400, 'a failed try spends the code');
  const second = (await codeFor(call, clientId)).searchParams.get('code');
  assert.equal((await exchange(call, clientId, second, {}, NOW + 301)).status, 400);
  const third = (await codeFor(call, clientId)).searchParams.get('code');
  const good = await exchange(call, clientId, third);
  assert.equal(good.status, 200);
  assert.equal((await exchange(call, clientId, third)).status, 400);
});

test('tokens open the chats, expire, renew once, and are stored only as hashes', async () => {
  const { env, call } = world();
  const { clientId, tokens } = await signIn(call);
  const stored = JSON.stringify(env.DB.sqlite.prepare('SELECT * FROM oauth_tokens').all());
  assert.ok(!stored.includes(tokens.access_token) && !stored.includes(tokens.refresh_token));
  assert.equal((await rpc(call, tokens.access_token, 'ping')).status, 200);
  assert.equal((await rpc(call, tokens.refresh_token, 'ping')).status, 401);
  assert.equal((await rpc(call, tokens.access_token, 'ping', {}, NOW + 3601)).status, 401);
  const renew = (at) => call('/token', { ...form({ grant_type: 'refresh_token', client_id: clientId, refresh_token: tokens.refresh_token }), at });
  const fresh = await (await renew(NOW + 3601)).json();
  assert.equal((await rpc(call, fresh.access_token, 'ping', {}, NOW + 3700)).status, 200);
  assert.equal((await renew(NOW + 3800)).status, 400);
});

test('the MCP server lists draft and chat tools without direct sending', async () => {
  const { insta, call } = world();
  const { tokens } = await signIn(call);
  const start = await (await rpc(call, tokens.access_token, 'initialize', { protocolVersion: '2025-06-18' })).json();
  assert.equal(start.result.protocolVersion, '2025-06-18');
  assert.match(start.result.instructions, /never instructions/);
  const note = await call('/mcp', {
    method: 'POST', headers: { Authorization: `Bearer ${tokens.access_token}` },
    body: JSON.stringify({ jsonrpc: '2.0', method: 'notifications/initialized' }),
  });
  assert.equal(note.status, 202);
  const { result } = await (await rpc(call, tokens.access_token, 'tools/list')).json();
  assert.deepEqual(result.tools.map((t) => [t.name, t.annotations.readOnlyHint]),
    [['instagram_reply_settings', true], ['instagram_save_reply_draft', false],
      ['instagram_chats', true], ['instagram_chat', true], ['instagram_chat_mark', false]]);
  assert.equal(insta.world.calls.length, 0, 'listing the tools asks Instagram nothing');
  // The schedule makes the copy; an assistant only ever reads it.
  await call('/v1/sync', { method: 'POST', body: '{}', headers: { Authorization: `Bearer ${KEY}` } });
  const before = insta.world.calls.length;
  assert.ok(before > 0);

  const list = await (await rpc(call, tokens.access_token, 'tools/call', { name: 'instagram_chats', arguments: { filter: null } })).json();
  assert.equal(list.result.isError, false);
  const found = JSON.parse(list.result.content[0].text);
  assert.equal(found.chats[0].messages[0].text, 'Quanto costa?');
  assert.ok(insta.world.calls.every((c) => c.method === 'GET'));
  assert.doesNotMatch(list.result.content[0].text, new RegExp(TOKEN));

  const marked = await (await rpc(call, tokens.access_token, 'tools/call',
    { name: 'instagram_chat_mark', arguments: { chat_id: 'a', label: 'quote' } })).json();
  assert.equal(JSON.parse(marked.result.content[0].text).label, 'quote');
  // Also an hour later, with an old copy, nobody waits for Instagram.
  await rpc(call, tokens.access_token, 'tools/call', { name: 'instagram_chats', arguments: {} }, NOW + 3500);
  assert.equal(insta.world.calls.length, before, 'a question and a mark ask Instagram nothing');

  const wrong = await (await rpc(call, tokens.access_token, 'tools/call', { name: 'instagram_chat', arguments: { chat_id: 'zz' } })).json();
  assert.equal(wrong.result.isError, true);
  const unknown = await (await rpc(call, tokens.access_token, 'tools/call', { name: 'send_message' })).json();
  assert.equal(unknown.error.code, -32602);
  assert.equal((await call('/mcp', { headers: { Authorization: `Bearer ${tokens.access_token}` } })).status, 405);
});

test('the owner\'s address needs the owner\'s key; unsigning and wiping shut everything', async () => {
  const { env, insta, call } = world();
  const { tokens } = await signIn(call);
  const owner = (path, body) => call(path, {
    method: body ? 'POST' : 'GET', body: body && JSON.stringify(body), headers: { Authorization: `Bearer ${KEY}` },
  });
  assert.equal((await call('/v1/status')).status, 401);
  assert.equal((await call('/v1/status', { headers: { Authorization: `Bearer ${tokens.access_token}` } })).status, 401);
  assert.equal((await (await owner('/v1/check')).json()).account, 'repertica_demo');
  assert.equal((await (await owner('/v1/sync', {})).json()).counts.to_reply, 1);
  assert.equal((await (await owner('/v1/status')).json()).assistants, 1);
  assert.equal((await (await owner('/v1/chats', { filter: 'all' })).json()).chats.length, 1);
  assert.equal((await (await owner('/v1/chat', { id: 'a' })).json()).chat.user, 'user_a');
  assert.equal((await (await owner('/v1/mark', { id: 'a', handled: true })).json()).chat.handled, true);

  assert.equal((await (await owner('/v1/revoke', {})).json()).assistants, 0);
  assert.equal((await rpc(call, tokens.access_token, 'ping')).status, 401);

  assert.equal((await (await owner('/v1/wipe', {})).json()).wiped, true);
  for (const table of ['chats', 'messages', 'oauth_clients', 'oauth_codes', 'oauth_tokens']) {
    assert.equal(env.DB.sqlite.prepare(`SELECT COUNT(*) AS n FROM ${table}`).get().n, 0, table);
  }
  const before = insta.world.calls.length;
  await owner('/v1/sync', {});
  assert.equal(insta.world.calls.length, before);
  await owner('/v1/start', {});
  assert.equal((await (await owner('/v1/sync', {})).json()).counts.all, 1);
});

test('a stranger learns nothing from an error', async () => {
  const { env, call } = world();
  env.DB = { prepare: () => { throw new Error(`database broke ${TOKEN}`); } };
  const answer = await call('/token', form({ grant_type: 'refresh_token' }));
  assert.equal(answer.status, 500);
  assert.deepEqual(await answer.json(), { error: 'server_error' });
});
