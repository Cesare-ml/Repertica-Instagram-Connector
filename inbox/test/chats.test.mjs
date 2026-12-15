import test from 'node:test';
import assert from 'node:assert/strict';
import { MetaError, metaReader } from '../src/meta.js';
import { classify } from '../src/classify.js';
import { getChat, listChats, markChat } from '../src/store.js';
import { readState, syncChats, writeState } from '../src/sync.js';
import { NOW, TOKEN, chat, environment, fakeInstagram, message } from './support.mjs';

const HOUR = 3600;
const rows = (env, table) => env.DB.sqlite.prepare(`SELECT * FROM ${table} ORDER BY rowid`).all();
const ids = (list) => list.chats.map((item) => item.id).sort();
const run = (env, insta) => syncChats(env, insta);

async function setup(chats) {
  const env = environment();
  const insta = fakeInstagram({ chats });
  await run(env, insta);
  return { env, insta, world: insta.world };
}

test('the kinds of message: words, emoji, mentions, story reactions, cards and media', () => {
  assert.deepEqual(classify({ message: 'Quanto costa? 😊' }), { kind: 'text', text: 'Quanto costa? 😊' });
  assert.equal(classify({ message: '🔥🔥❤️' }).kind, 'reaction');
  assert.equal(classify({ message: '??' }).kind, 'text');
  assert.equal(classify({ message: '150' }).kind, 'text');
  assert.equal(classify({ message: '', story: { mention: { id: '1' } } }).kind, 'mention');
  assert.equal(classify({ story: { reply_to: { id: '1' } } }).kind, 'story_reply');
  assert.deepEqual(classify({ attachments: { data: [{ generic_template: { title: 'Offerta' } }] } }), { kind: 'card', text: 'Offerta' });
  assert.deepEqual(classify({ attachments: { data: [{ image_data: { url: 'https://x' } }, { mime_type: 'audio/mp4' }] } }),
    { kind: 'media', text: 'foto, audio' });
  assert.equal(classify({ shares: { data: [{ link: 'https://x' }] } }).kind, 'share');
  assert.equal(classify({ is_unsupported: true }).kind, 'other');
});

test('the first run copies the chats, without media links and without ever writing to Instagram', async () => {
  const { env, world } = await setup([
    chat('a', [message('them', 'Ciao, quanto costa il quadro?', 2 * HOUR),
      message('them', '', HOUR, { attachments: { data: [{ image_data: { url: 'https://cdn.example/secret.jpg' } }] } })]),
    chat('b', [message('them', 'Grazie!', 30 * HOUR), message('me', 'Prego', 29 * HOUR)]),
  ]);
  assert.deepEqual(world.calls.map((c) => c.method), ['GET', 'GET', 'GET']);
  assert.equal(rows(env, 'chats').length, 2);
  assert.equal(rows(env, 'messages').length, 4);
  assert.doesNotMatch(JSON.stringify(rows(env, 'messages')), /cdn\.example/);
  const a = await getChat(env, 'a', NOW);
  assert.equal(a.user, 'user_a');
  assert.equal(a.waiting, true);
  assert.equal(a.needs_reply, true);
  assert.equal(a.waiting_hours, 2);
  assert.deepEqual(a.messages.map((m) => [m.from, m.kind]), [['them', 'text'], ['them', 'media']]);
  assert.ok(a.reply_window_until);
  const b = await getChat(env, 'b', NOW);
  assert.equal(b.waiting, false);
  assert.equal(b.reply_window_until, null);
});

test('Workers use manual redirects for both channels and never forward credentials or retry a redirected send', async () => {
  const env = environment(undefined, { FB_PAGE_ID: '123', FB_PAGE_TOKEN: 'example-page-token' });
  for (const messenger of [false, true]) {
    const calls = [];
    const fetcher = async (_url, init) => {
      calls.push([init.method, init.redirect]);
      return Response.redirect('https://other.invalid/', 307);
    };
    const meta = metaReader(env, { fetcher }, messenger);
    const rejected = (error) => error instanceof MetaError && error.status === 307 && error.network
      && !error.message.includes('other.invalid');
    await assert.rejects(meta.listChats(), rejected);
    await assert.rejects(meta.sendText('1234', 'example'), rejected);
    assert.deepEqual(calls, [['GET', 'manual'], ['POST', 'manual']]);
  }
});

test('a later run reads only what changed', async () => {
  const { env, insta, world } = await setup([
    chat('a', [message('them', 'uno', HOUR)]), chat('b', [message('them', 'due', HOUR)]),
  ]);
  world.calls.length = 0;
  await run(env, insta);
  assert.deepEqual(world.calls.map((c) => c.path), ['1789/conversations']);
  world.chats[1].messages.push(message('me', 'risposta', 60));
  world.calls.length = 0;
  await run(env, insta);
  assert.deepEqual(world.calls.map((c) => c.path), ['1789/conversations', 'b']);
  assert.equal((await getChat(env, 'b', NOW)).waiting, false);
});

test('many chats are copied over several runs, each within the limits of the free plan', async () => {
  const chats = Array.from({ length: 90 }, (_, i) => chat(`c${String(i).padStart(2, '0')}`, [message('them', `ciao ${i}`, (i + 1) * 60)]));
  const env = environment();
  const insta = fakeInstagram({ chats });
  let runs = 0;
  let last;
  do {
    insta.world.calls.length = 0;
    env.DB.counter.queries = 0;
    last = await run(env, insta);
    runs += 1;
    assert.ok(insta.world.calls.length <= 45, `calls ${insta.world.calls.length}`);
    assert.ok(env.DB.counter.queries <= 45, `queries ${env.DB.counter.queries}`);
  } while (!last.complete && runs < 20);
  assert.equal(rows(env, 'chats').length, 90);
  assert.ok(runs <= 6, `runs ${runs}`);
});

test('conversations are read two at a time, and one failure keeps what was read beside it', async () => {
  const chats = Array.from({ length: 6 }, (_, i) => chat(`p${i}`, [message('them', `ciao ${i}`, (i + 1) * 60)]));
  const env = environment();
  const insta = fakeInstagram({ chats });
  let open = 0;
  let most = 0;
  const fetcher = async (url, options) => {
    if (!new URL(url).pathname.endsWith('/conversations')) {
      open += 1;
      most = Math.max(most, open);
      await new Promise((resolve) => setTimeout(resolve, 5));
      open -= 1;
      if (new URL(url).pathname.endsWith('/p3')) throw new TypeError('network down');
    }
    return insta.fetcher(url, options);
  };
  const outcome = await syncChats(env, { ...insta, fetcher });
  assert.equal(most, 2);
  assert.match(outcome.error, /Connessione a Meta/);
  assert.deepEqual(rows(env, 'chats').map((row) => row.id).sort(), ['p0', 'p1', 'p2']);
});

test('more new chats than one run can read are picked up by the next ones', async () => {
  const { env, insta, world } = await setup([chat('old', [message('them', 'vecchio', 5 * HOUR)])]);
  for (let i = 0; i < 60; i += 1) world.chats.push(chat(`n${i}`, [message('them', 'nuovo', 600 + i)]));
  for (let i = 0; i < 6; i += 1) await run(env, insta);
  assert.equal(rows(env, 'chats').length, 61);
  assert.equal((await readState(env.DB, 'sync')).complete, true);
});

test('a conversation Meta refuses does not stop the others and is not asked again', async () => {
  const { env, insta, world } = await setup([
    chat('locked', [message('them', 'x', HOUR)], { unreadable: true }), chat('ok', [message('them', 'ciao', 2 * HOUR)]),
  ]);
  assert.equal((await readState(env.DB, 'sync')).error, null);
  const list = await listChats(env, {}, NOW);
  assert.deepEqual(ids(list), ['locked', 'ok']);
  assert.equal(list.chats.find((c) => c.id === 'locked').unreadable, true);
  world.calls.length = 0;
  await run(env, insta);
  assert.equal(world.calls.length, 1);
});

test('a refused token is written down without the token, and the copy stays', async () => {
  const { env, insta, world } = await setup([chat('a', [message('them', 'ciao', HOUR)])]);
  world.fail = 'token';
  world.clock = NOW + 600;
  const outcome = await run(env, insta);
  assert.match(outcome.error, /code 190/);
  assert.doesNotMatch(JSON.stringify(rows(env, 'state')), new RegExp(TOKEN));
  const list = await listChats(env, {}, NOW + 600);
  assert.match(list.error, /code 190/);
  assert.equal(list.chats.length, 1);
  assert.ok(list.updated_at, 'the last good reading is still shown');
});

test('messages taken back by their author are forgotten, and old ones too', async () => {
  const kept = message('them', 'resta', 3 * HOUR);
  const taken = message('them', 'ritirato', 2 * HOUR);
  const { env, insta, world } = await setup([chat('a', [kept, taken]),
    chat('b', [message('them', 'antico', 100 * 24 * HOUR), message('them', 'recente', HOUR)])]);
  assert.equal(rows(env, 'messages').filter((m) => m.text === 'antico').length, 0);
  world.chats[0].messages = [kept, message('them', 'nuovo', 60)];
  await run(env, insta);
  assert.deepEqual((await getChat(env, 'a', NOW)).messages.map((m) => m.text), ['resta', 'nuovo']);
});

test('the lists: to answer, reactions only, clients, ignored', async () => {
  const { env, insta, world } = await setup([
    chat('question', [message('them', 'Fate commissioni?', HOUR)]),
    chat('heart', [message('them', '❤️', HOUR)]),
    chat('mention', [message('them', '', HOUR, { story: { mention: { id: '1' } } })]),
    chat('done', [message('them', 'info?', 3 * HOUR), message('me', 'eccole', 2 * HOUR)]),
    chat('spam', [message('them', 'Guadagna subito', HOUR)]),
    chat('then-emoji', [message('them', 'Quanto costa?', 2 * HOUR), message('them', '🙏', HOUR)]),
  ]);
  assert.deepEqual(ids(await listChats(env, {}, NOW)), ['question', 'spam', 'then-emoji']);
  assert.deepEqual(ids(await listChats(env, { filter: 'reactions' }, NOW)), ['heart', 'mention']);

  await markChat(env, 'spam', { label: 'ignore' }, NOW);
  await markChat(env, 'question', { label: 'quote', note: ' tela 50x70 ' }, NOW);
  assert.deepEqual(ids(await listChats(env, {}, NOW)), ['question', 'then-emoji']);
  assert.deepEqual(ids(await listChats(env, { filter: 'ignored' }, NOW)), ['spam']);
  const clients = await listChats(env, { filter: 'clients' }, NOW);
  assert.deepEqual([clients.chats[0].id, clients.chats[0].label, clients.chats[0].note], ['question', 'quote', 'tela 50x70']);
  assert.deepEqual(clients.counts, { to_reply: 2, to_draft: 2, drafts: 0, reactions: 2, clients: 1, all: 5, ignored: 1 });
  assert.equal((await listChats(env, {}, NOW)).chats[0].id, 'question', 'quotes come first');

  const handled = await markChat(env, 'question', { handled: true }, NOW);
  assert.deepEqual([handled.handled, handled.waiting], [true, false]);
  assert.deepEqual(ids(await listChats(env, {}, NOW)), ['then-emoji']);
  assert.equal((await listChats(env, { filter: 'clients' }, NOW)).chats.length, 1, 'a client stays a client');

  world.chats[0].messages.push(message('them', 'Ci sei?', -60));
  world.clock = NOW + 120;
  await run(env, insta);
  const back = await getChat(env, 'question', NOW + 120);
  assert.deepEqual([back.waiting, back.needs_reply, back.label], [true, true, 'quote']);
});

test('marks are checked before being written', async () => {
  const { env } = await setup([chat('a', [message('them', 'ciao', HOUR)])]);
  await assert.rejects(markChat(env, 'a', { label: 'vip' }, NOW), /label/);
  await assert.rejects(markChat(env, 'a', {}, NOW), /label, note o handled/);
  await assert.rejects(markChat(env, 'a', { note: 'x'.repeat(501) }, NOW), /500/);
  await assert.rejects(markChat(env, 'zz', { handled: true }, NOW), /non trovata/);
  await assert.rejects(listChats(env, { filter: 'boh' }, NOW), /filter/);
});

test('once stopped, nothing is read', async () => {
  const env = environment();
  const insta = fakeInstagram({ chats: [chat('a', [message('them', 'ciao', HOUR)])] });
  await writeState(env.DB, 'stopped', true);
  assert.deepEqual(await run(env, insta), { stopped: true });
  assert.equal(insta.world.calls.length, 0);
});
