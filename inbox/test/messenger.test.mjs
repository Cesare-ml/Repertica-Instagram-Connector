import test from 'node:test';
import assert from 'node:assert/strict';
import { handle } from '../src/index.js';
import { answer } from '../src/mcp.js';
import { syncChats } from '../src/sync.js';
import { environment, fakeInstagram, chat, message, NOW, KEY } from './support.mjs';

const PAGE = '72345678901234567';
const SECRET = 'PAGE-TEST-KEY-000';
const PHONE = '90234567890123456';
const id = `fb:${PAGE}:thread`;

function setup(count = 1) {
  const env = environment(undefined, { FB_PAGE_ID: PAGE, FB_PAGE_TOKEN: SECRET, FB_PAGE_NAME: 'Studio demo' });
  const chats = Array.from({ length: count }, (_, n) =>
    chat(n ? 'thread' + n : 'thread', [message('them', 'Ciao', 600 + n)]));
  const ig = fakeInstagram({ chats });
  const calls = [];
  let issue = '';
  const options = { now: () => NOW, fetcher: async (url, opts) => {
    if (opts.headers.Authorization !== 'Bearer ' + SECRET) return ig.fetcher(url, opts);
    const { hostname, pathname, searchParams } = new URL(url);
    calls.push({ path: pathname, method: opts.method, body: opts.body && JSON.parse(opts.body),
      fields: searchParams.get('fields'), platform: searchParams.get('platform'), hostname });
    if (issue === 'expired') return Response.json({ error: { code: 190, message: 'Expired ' + SECRET } }, { status: 401 });
    if (pathname.endsWith('/me')) return Response.json({ id: issue === 'wrong' ? '123' : PAGE, name: 'Studio demo' });
    if (opts.method === 'POST') return Response.json({ message_id: 'outgoing' });
    if (pathname.endsWith('/conversations')) return Response.json({ data: chats.map(c => ({
      id: c.id, updated_time: new Date((NOW - 600) * 1000).toISOString(),
      participants: { data: [{ id: PAGE, name: 'Studio demo' }, { id: PHONE, name: 'Giulia Esempio' }] },
    })) });
    const c = chats.find(c => pathname.endsWith('/' + c.id));
    return Response.json({ messages: { data: [
      { id: c.messages[0].id, created_time: new Date((NOW - 600) * 1000).toISOString(), from: { id: PHONE }, message: 'Su Facebook' },
      { id: 'old-' + c.id, created_time: new Date((NOW - 900) * 1000).toISOString(), from: { id: PAGE }, message: 'Salve' },
    ] } });
  } };
  const sync = () => syncChats(env, options);
  const post = async (path, body = {}) => (await handle(new Request('https://inbox.example/v1/' + path,
    { method: 'POST', headers: { Authorization: 'Bearer ' + KEY }, body: JSON.stringify(body) }), env, options)).json();
  const assistant = async (name, args = {}) => {
    const { result } = await answer(env, { id: 1, method: 'tools/call', jsonrpc: '2.0',
      params: { name, arguments: args } }, NOW, { ...options, send: true });
    const value = result.content[0].text;
    return result.isError ? { error: value } : JSON.parse(value);
  };
  return { env, post, assistant, sync, calls, ig, issue: v => { issue = v; } };
}

test('overlapping ids stay separate, right Page and PSID, no Instagram-only fields or direct MCP sends', async () => {
  const a = setup();
  await a.sync();
  const list = await a.assistant('instagram_chats', { channel: 'messenger', filter: 'to_draft' });
  assert.equal(list.total, 1);
  assert.equal(list.chats[0].id, id);
  const fb = await a.assistant('instagram_chat', { chat_id: id });
  assert.deepEqual([fb.channel, fb.user, fb.profile_url], ['messenger', 'Giulia Esempio', null]);
  assert.deepEqual(fb.messages.map(m => m.from), ['me', 'them']);
  const ig = (await a.post('chats', { channel: 'instagram' })).chats[0];
  assert.equal(ig.messages[0].text, 'Ciao');
  assert.equal(fb.last_message_id, `fb:${PAGE}:${ig.last_message_id}`);
  assert.equal((await a.post('chats')).counts.all, 2);
  assert.ok(a.calls.every(c => c.hostname === 'graph.facebook.com' && c.method === 'GET'));
  assert.equal(a.calls.find(c => c.path.endsWith('/conversations')).platform, 'messenger');
  assert.doesNotMatch(a.calls.find(c => c.path.endsWith('/thread')).fields, /story|shares|is_unsupported/);
  const data = { chat_id: id, text: 'Buongiorno', last_message_id: fb.last_message_id };
  assert.ok((await a.assistant('instagram_reply', data)).error);
  const cfg = (await a.post('reply-settings', { instructions: 'Gentile', revision: '', review_only: true })).settings;
  const input = { ...data, revision: cfg.revision };
  const draft = await a.assistant('instagram_save_reply_draft', input);
  assert.ok(draft.saved);
  assert.equal((await a.post('chats', { filter: 'drafts', channel: 'instagram' })).total, 0);
  assert.equal(a.calls.filter(c => c.method === 'POST').length, 0);
  const result = await a.post('send-draft', { ...input, draft_id: draft.draft_id });
  assert.ok(result.sent, JSON.stringify(result));
  assert.deepEqual(a.calls.filter(c => c.method === 'POST').map(c => [c.path, c.body]), [
    [`/v27.0/${PAGE}/messages`, { messaging_type: 'RESPONSE', recipient: { id: PHONE }, message: { text: 'Buongiorno' } }],
  ]);
  assert.equal((await a.post('chat', { id })).chat.waiting, false);
  assert.equal((await a.post('chat', { id: 'thread' })).chat.waiting, true);
});

test('wrong Page or expired token only affects Messenger, hides secrets, and cannot send', async () => {
  const a = setup();
  await a.sync();
  const fb = (await a.post('chat', { id })).chat;
  const input = { chat_id: id, last_message_id: fb.last_message_id, revision: '', text: 'Risposta' };
  const d = await a.post('draft', input);
  a.issue('wrong');
  assert.match((await a.post('send-draft', { ...input, draft_id: d.draft_id })).error, /altra Pagina/);
  a.issue('expired');
  const status = await a.post('sync');
  assert.match(status.messenger.error, /190/);
  assert.equal(status.error, null);
  assert.ok(!JSON.stringify(status).includes(SECRET));
  assert.equal(a.calls.filter(c => c.method === 'POST').length, 0);
  a.env.FB_PAGE_ID = '123';
  assert.equal((await a.post('chats')).counts.all, 1);
  assert.ok((await a.post('chat', { id })).error);
  assert.ok((await a.post('mark', { id, label: 'client' })).error);
  assert.ok((await a.post('clear-messenger')).error);
  delete a.env.FB_PAGE_TOKEN;
  assert.ok((await a.post('clear-messenger')).cleared);
  assert.equal(a.env.DB.sqlite.prepare('SELECT COUNT(*) AS n FROM reply_drafts').get().n, 0);
  assert.equal((await a.post('chats')).counts.all, 1);
});

test('two full inboxes share the run budget and keep independent progress', async () => {
  const a = setup(24);
  for (let run = 0; run < 3; run++) {
    a.env.DB.counter.queries = a.calls.length = a.ig.world.calls.length = 0;
    await a.sync();
    assert.ok(a.calls.length + a.ig.world.calls.length <= 45);
    assert.ok(a.env.DB.counter.queries <= 45);
  }
  assert.equal((await a.post('chats')).counts.all, 48);
});
