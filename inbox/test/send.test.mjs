// Sending a reply: only when the owner switched it on and accepted it for that assistant, and only when nothing is off.
import test from 'node:test';
import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';
import { handle } from '../src/index.js';
import { PER_HOUR } from '../src/send.js';
import { syncChats } from '../src/sync.js';
import { KEY, NOW, PASSWORD, chat, environment, fakeInstagram, message } from './support.mjs';

const HOST = 'https://inbox.example';
const CALLBACK = 'https://claude.ai/api/mcp/auth_callback';
const VERIFIER = 'v'.repeat(64);
const CHALLENGE = createHash('sha256').update(VERIFIER).digest('base64url');

const form = (values) => ({
  method: 'POST', body: new URLSearchParams(values).toString(), headers: { 'Content-Type': 'application/x-www-form-urlencoded' },
});

/** The fake Instagram, plus the one call that writes: what it receives, and how it can fail. */
function world(chats, extra = { INBOX_SEND: 'on' }) {
  const env = environment(undefined, extra);
  const insta = fakeInstagram({ chats });
  const posts = [];
  const fetcher = async (url, options) => {
    if (options.method !== 'POST') return insta.fetcher(url, options);
    const sent = JSON.parse(options.body);
    posts.push({ path: new URL(url).pathname, ...sent });
    if (insta.world.send === 'network') throw new TypeError('network down');
    if (insta.world.send === 'refused') {
      return { ok: false, status: 400, json: async () => ({ error: { message: 'No permission for this recipient', code: 10 } }) };
    }
    const found = insta.world.chats.find((item) => `p-${item.id}` === sent.recipient.id);
    found.messages.push(message('me', sent.message.text, 0));
    return { ok: true, status: 200, json: async () => ({ recipient_id: sent.recipient.id, message_id: `out-${posts.length}` }) };
  };
  const options = { fetcher, now: () => NOW };
  const call = (path, init = {}) => handle(new Request(HOST + path, init), env, options);
  const sync = () => syncChats(env, options);
  return { env, insta, posts, call, sync };
}

/** Sign an assistant in; returns the MCP caller and the text of the page the owner accepted. */
async function signIn({ call }) {
  const { client_id: clientId } = await (await call('/register', {
    method: 'POST', body: JSON.stringify({ redirect_uris: [CALLBACK], client_name: 'Claude' }),
  })).json();
  const request = {
    response_type: 'code', client_id: clientId, redirect_uri: CALLBACK, state: 's', code_challenge: CHALLENGE,
    code_challenge_method: 'S256',
  };
  const page = await (await call(`/authorize?${new URLSearchParams(request)}`)).text();
  const accepted = await call('/authorize', form({ ...request, access_code: PASSWORD }));
  const code = new URL(accepted.headers.get('Location')).searchParams.get('code');
  const tokens = await (await call('/token', form({
    grant_type: 'authorization_code', client_id: clientId, redirect_uri: CALLBACK, code, code_verifier: VERIFIER,
  }))).json();
  const rpc = async (method, params = {}) => (await call('/mcp', {
    method: 'POST', headers: { Authorization: `Bearer ${tokens.access_token}` },
    body: JSON.stringify({ jsonrpc: '2.0', id: 1, method, params }),
  })).json();
  const tool = async (name, args) => {
    const { result, error } = await rpc('tools/call', { name, arguments: args });
    if (error) return { unknown: error.message };
    const text = result.content[0].text;
    return result.isError ? { refused: text } : JSON.parse(text);
  };
  return { rpc, tool, page };
}

const names = async (assistant) => (await assistant.rpc('tools/list')).result.tools.map((item) => item.name);
const lastId = async (assistant, id = 'a') => (await assistant.tool('instagram_chat', { chat_id: id })).last_message_id;
const reply = async (assistant, text, id = 'a') => assistant.tool('instagram_reply',
  { chat_id: id, text, last_message_id: await lastId(assistant, id) });
const asked = (ago = 3600, id = 'a') => chat(id, [message('them', 'Quanto costa?', ago)]);

test('off: no such tool, and the page says it cannot send', async () => {
  const { posts, call, sync } = world([asked()], {});
  await sync();
  const assistant = await signIn({ call });
  assert.match(assistant.page, /Non può inviare messaggi/);
  assert.ok(!(await names(assistant)).includes('instagram_reply'));
  assert.ok((await assistant.tool('instagram_reply', { chat_id: 'a', text: 'ciao', last_message_id: 'x' })).unknown);
  assert.equal(posts.length, 0);
});

test('switched on later: an assistant signed in before must be connected again', async () => {
  const { env, call, sync } = world([asked()], {});
  await sync();
  const before = await signIn({ call });
  env.INBOX_SEND = 'on';
  assert.ok(!(await names(before)).includes('instagram_reply'));
  const start = await before.rpc('initialize');
  assert.match(start.result.instructions, /connect it again/);
  const after = await signIn({ call });
  assert.match(after.page, /inviare risposte a tuo nome/);
  assert.ok((await names(after)).includes('instagram_reply'));
  env.INBOX_SEND = 'off';
  assert.ok(!(await names(after)).includes('instagram_reply'), 'switching off stops it at once');
});

test('a reply goes to who wrote, once, and the chat leaves the list', async () => {
  const { posts, call, sync } = world([asked()]);
  await sync();
  const assistant = await signIn({ call });
  const listed = (await assistant.rpc('tools/list')).result.tools.find((item) => item.name === 'instagram_reply');
  assert.deepEqual([listed.annotations.readOnlyHint, listed.annotations.destructiveHint], [false, true]);
  const seen = await lastId(assistant);
  const sent = await assistant.tool('instagram_reply', { chat_id: 'a', text: ' Ciao! ', last_message_id: seen });
  assert.deepEqual([sent.sent, sent.to, sent.text], [true, 'user_a', 'Ciao!']);
  assert.deepEqual(posts, [{ path: '/v27.0/1789/messages', recipient: { id: 'p-a' }, message: { text: 'Ciao!' } }]);
  assert.equal((await assistant.tool('instagram_chats', {})).counts.to_reply, 0);
  // The same call again, as after a lost answer: nothing leaves.
  assert.match((await assistant.tool('instagram_reply', { chat_id: 'a', text: 'Ciao!', last_message_id: seen })).refused, /cambiata/);
  assert.match((await reply(assistant, 'Ciao!')).refused, /già partito/);
  assert.equal(posts.length, 1);
  assert.equal((await reply(assistant, 'Ti mando le foto')).sent, true, 'a second, different message is fine');
});

test('nothing is sent when something new arrived, after 24 hours, or for an empty or long text', async () => {
  const { insta, posts, call, sync } = world([asked(), asked(25 * 3600, 'old')]);
  await sync();
  const assistant = await signIn({ call });
  const seen = await lastId(assistant);
  insta.world.chats[0].messages.push(message('them', 'Aspetta, altra domanda', 10));
  assert.match((await assistant.tool('instagram_reply', { chat_id: 'a', text: 'Ciao', last_message_id: seen })).refused, /cambiata/);
  assert.notEqual(await lastId(assistant), seen, 'the copy already has the new message');
  assert.match((await reply(assistant, 'Ciao', 'old')).refused, /24 ore/);
  assert.match((await reply(assistant, '   ')).refused, /vuoto/);
  assert.match((await reply(assistant, 'è'.repeat(501))).refused, /1000 byte/);
  assert.match((await assistant.tool('instagram_reply', { chat_id: 'zz', text: 'Ciao', last_message_id: 'x' })).refused, /non trovata/);
  assert.equal(posts.length, 0);
});

test('a refusal by Meta can be tried again; a lost answer cannot', async () => {
  const { insta, posts, call, sync } = world([asked()]);
  await sync();
  const assistant = await signIn({ call });
  insta.world.send = 'refused';
  assert.match((await reply(assistant, 'Ciao')).refused, /Meta ha rifiutato: non è partito nulla.*No permission/);
  assert.match((await reply(assistant, 'Ciao')).refused, /Meta ha rifiutato/);
  insta.world.send = 'network';
  assert.match((await reply(assistant, 'Ciao')).refused, /Non so se il messaggio è partito/);
  insta.world.send = null;
  assert.match((await reply(assistant, 'Ciao')).refused, /già partito/);
  assert.equal(posts.length, 3);
});

test('no more than a handful an hour', async () => {
  const many = Array.from({ length: PER_HOUR + 1 }, (_, n) => asked(3600, `c${n}`));
  const { posts, call, sync } = world(many);
  await sync();
  await sync();
  const assistant = await signIn({ call });
  for (let n = 0; n < PER_HOUR; n += 1) assert.equal((await reply(assistant, 'Ciao', `c${n}`)).sent, true, `c${n}`);
  assert.match((await reply(assistant, 'Ciao', `c${PER_HOUR}`)).refused, /Limite di sicurezza/);
  assert.equal(posts.length, PER_HOUR);
});

test('wiping forgets what was sent and who could send', async () => {
  const { env, call, sync } = world([asked()]);
  await sync();
  await reply(await signIn({ call }), 'Ciao');
  await call('/v1/wipe', { method: 'POST', body: '{}', headers: { Authorization: `Bearer ${KEY}` } });
  for (const table of ['sends', 'oauth_send']) {
    assert.equal(env.DB.sqlite.prepare(`SELECT COUNT(*) AS n FROM ${table}`).get().n, 0, table);
  }
});
