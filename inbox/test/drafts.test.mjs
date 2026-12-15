import test from 'node:test';
import assert from 'node:assert/strict';
import { handle } from '../src/index.js';
import { hash } from '../src/oauth.js';
import { syncChats } from '../src/sync.js';
import { KEY, NOW, chat, environment, fakeInstagram, message } from './support.mjs';

async function setup() {
  const env = environment(undefined, { INBOX_SEND: 'on' });
  const src = chat('quote', [message('them', 'Mi dai informazioni?', 300)]);
  const ig = fakeInstagram({ chats: [src] });
  const sent = [];
  let failure = '';
  let clock = NOW;
  const options = { now: () => clock, fetcher: async (url, opts) => {
    if (opts.method !== 'POST') return ig.fetcher(url, opts);
    sent.push(JSON.parse(opts.body));
    if (failure === 'network') throw new TypeError();
    if (failure === 'refused') return Response.json({ error: { code: 10 } }, { status: 400 });
    return Response.json(failure === 'empty' ? {} : { message_id: 'out' });
  } };
  const db = env.DB;
  await db.prepare("INSERT INTO oauth_tokens VALUES(?1,'access','app',?2)").bind(await hash('assistant'), NOW + 100000).run();
  await db.prepare("INSERT INTO oauth_send VALUES('app')").run();
  const post = (path, body, key = KEY) => handle(new Request('https://inbox.example' + path,
    { method: 'POST', headers: { Authorization: 'Bearer ' + key }, body: JSON.stringify(body) }), env, options);
  const owner = async (path, body = {}) => (await post('/v1/' + path, body)).json();
  const rpc = async (method, params = {}) => (await post('/mcp',
    { jsonrpc: '2.0', id: 1, method, params }, 'assistant')).json();
  const tool = async (name, args = {}) => {
    const { error, result } = await rpc('tools/call', { name, arguments: args });
    if (error) return { error: error.message };
    const text = result.content[0].text;
    return result.isError ? { error: text } : JSON.parse(text);
  };
  const sync = () => syncChats(env, options);
  await sync();
  const instructions = 'Non indicare prezzi senza conferma.';
  const edit = (revision = '', text = instructions) => owner('reply-settings', { instructions: text, revision, review_only: true });
  const draft = async () => {
    await edit();
    const { revision } = await tool('instagram_reply_settings');
    const { last_message_id } = await tool('instagram_chat', { chat_id: 'quote' });
    const data = { chat_id: 'quote', last_message_id, revision, text: 'Quale formato preferisci?' };
    const answer = await tool('instagram_save_reply_draft', data);
    assert.ok(answer.saved && !answer.sent, JSON.stringify(answer));
    return { ...data, draft_id: answer.draft_id };
  };
  return { owner, tool, post, rpc, src, sent, sync, db, edit, draft, instructions, fail: v => { failure = v; },
    later: v => { clock = NOW + v; } };
}

test('ChatGPT reads guidance and proposes once. Even an old sending token cannot approve or edit settings in review mode', async () => {
  const a = await setup();
  const d = await a.draft();
  assert.equal((await a.tool('instagram_reply_settings')).instructions, a.instructions);
  assert.equal((await a.tool('instagram_chats', { filter: 'to_draft' })).total, 0);
  assert.equal((await a.tool('instagram_chats', { filter: 'drafts' })).chats[0].draft.text, d.text);
  assert.equal((await a.tool('instagram_save_reply_draft', d)).draft_id, d.draft_id);
  assert.ok((await a.tool('instagram_save_reply_draft', { ...d, text: 'altro', owner: true })).error);
  assert.equal((await a.tool('instagram_reply', d)).error, 'Unknown tool');
  for (const path of ['reply-settings', 'draft', 'discard', 'send-draft', 'clear-messenger']) {
    assert.equal((await a.post('/v1/' + path, d, 'assistant')).status, 401);
  }
  assert.equal(a.sent.length, 0);
  const mine = await a.owner('draft', { ...d, text: 'Testo corretto' });
  assert.ok(mine.saved);
  assert.ok((await a.owner('send-draft', d)).error);
  assert.ok((await a.owner('send-draft', { ...d, draft_id: mine.draft_id })).error);
  assert.equal(a.sent.length, 0);
  const args = { ...d, draft_id: mine.draft_id, text: 'Testo corretto' };
  const results = await Promise.all([a.owner('send-draft', args), a.owner('send-draft', args)]);
  assert.equal(results.filter(r => r.sent).length, 1);
  assert.deepEqual(a.sent, [{ recipient: { id: 'p-quote' }, message: { text: 'Testo corretto' } }]);
  assert.equal((await a.owner('chats', { filter: 'drafts' })).total, 0);
});

test('rejects missing or stale guidance, new messages and stale owner confirmations', async () => {
  const a = await setup();
  assert.ok((await a.tool('instagram_save_reply_draft', { chat_id: 'quote', text: 'X' })).error);
  const d = await a.draft();
  assert.ok((await a.edit('', 'vecchio')).error);
  assert.ok((await a.edit(d.revision, 'x'.repeat(6001))).error);
  const cfg = (await a.edit(d.revision, 'Nuovo tono')).settings;
  assert.equal((await a.owner('chat', { id: 'quote' })).chat.draft.stale, true);
  assert.ok((await a.owner('send-draft', d)).error);
  assert.ok((await a.owner('discard', { ...d, regenerate: true })).discarded);
  assert.ok((await a.tool('instagram_save_reply_draft', d)).error);
  const next = { ...d, revision: cfg.revision };
  const fresh = await a.tool('instagram_save_reply_draft', next);
  assert.ok(fresh.saved);
  a.src.messages.push(message('them', 'Aspetta', 10));
  assert.match((await a.owner('send-draft', { ...next, draft_id: fresh.draft_id })).error, /cambiata/);
  assert.equal(a.sent.length, 0);
  assert.equal((await a.owner('chat', { id: 'quote' })).chat.draft.stale, true);
});

test('a dismissal sticks across runs until they write again. Expired and ignored chats are excluded', async () => {
  const a = await setup();
  const d = await a.draft();
  assert.ok((await a.owner('discard', d)).discarded);
  await a.sync();
  const eligible = async () => (await a.tool('instagram_chats', { filter: 'to_draft' })).total;
  assert.equal(await eligible(), 0);
  assert.ok((await a.tool('instagram_save_reply_draft', d)).error);
  const newer = message('them', 'Ci sei?', 60);
  a.src.messages.push(newer);
  await a.sync();
  assert.equal(await eligible(), 1);
  await a.owner('mark', { id: 'quote', label: 'ignore' });
  assert.equal(await eligible(), 0);
  assert.ok((await a.tool('instagram_save_reply_draft', { ...d, last_message_id: newer.id })).error);
  await a.owner('mark', { id: 'quote', label: 'none' });
  a.later(86400);
  assert.equal(await eligible(), 0);
  assert.ok((await a.tool('instagram_save_reply_draft', { ...d, last_message_id: newer.id })).error);
});

test('definite rejection unlocks the draft, uncertain delivery locks it. The cron never retries', async () => {
  for (const failure of ['network', 'empty']) {
    const a = await setup();
    const d = await a.draft();
    a.fail('refused');
    assert.match((await a.owner('send-draft', d)).error, /rifiutato/);
    a.fail(failure);
    assert.match((await a.owner('send-draft', d)).error, /Non so/);
    await a.sync();
    assert.equal((await a.owner('chat', { id: 'quote' })).chat.draft.status, 'unknown');
    assert.ok((await a.owner('send-draft', d)).error);
    assert.ok((await a.owner('discard', { ...d, regenerate: true })).error);
    assert.equal(a.sent.length, 2);
  }
});

test('draft retention and wipe include instructions and drafts', async () => {
  const a = await setup();
  await a.draft();
  a.later(91 * 86400);
  await a.sync();
  assert.equal(a.db.sqlite.prepare('SELECT COUNT(*) AS n FROM reply_drafts').get().n, 0);
  await a.owner('wipe');
  assert.equal(a.db.sqlite.prepare('SELECT COUNT(*) AS n FROM reply_settings').get().n, 0);
});
