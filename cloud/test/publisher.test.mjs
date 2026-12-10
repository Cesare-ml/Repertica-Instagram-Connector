import test from 'node:test';
import assert from 'node:assert/strict';
import { handle, sync } from '../src/index.js';
import { runDue } from '../src/publisher.js';
import { KEY, TOKEN, environment, fakeInstagram, post } from './support.mjs';

const NOW = 1_800_000_000;
const row = (env, id) => env.DB.sqlite.prepare('SELECT * FROM jobs WHERE id=?').get(id);
const queue = (env, ...jobs) => sync(env, { jobs, keep: jobs.map((j) => j.id) }, NOW - 60);
const run = (env, insta, at = NOW) => runDue(env, { ...insta, now: () => at });

test('a due post is published once, slide by slide', async () => {
  const env = environment();
  const insta = fakeInstagram();
  await queue(env, post('a', NOW - 30, { user_tags: [{ slide: 2, username: 'artista', x: 0.5, y: 0.5 }] }));
  assert.deepEqual((await run(env, insta)).map((r) => r.status), ['published']);
  assert.equal(row(env, 'a').status, 'published');
  assert.equal(row(env, 'a').media_id, '90001');
  const children = insta.world.calls.filter((c) => c.params.is_carousel_item);
  assert.equal(children.length, 2);
  assert.equal(children[0].params.user_tags, undefined);
  assert.match(children[1].params.user_tags, /artista/);
  await run(env, insta, NOW + 60);
  assert.equal(insta.world.published.length, 1);
});

test('nothing happens before the time', async () => {
  const env = environment();
  const insta = fakeInstagram();
  await queue(env, post('a', NOW + 600));
  assert.deepEqual(await run(env, insta), []);
  assert.equal(insta.world.calls.length, 0);
});

test('a post later than its grace window is missed, never published stale', async () => {
  const env = environment();
  const insta = fakeInstagram();
  await queue(env, post('old', NOW - 121 * 60), post('fresh', NOW - 60));
  assert.deepEqual((await run(env, insta)).map((r) => r.status), ['missed', 'published']);
  assert.equal(row(env, 'old').status, 'missed');
  assert.equal(insta.world.published.length, 1);
});

test('a failure before publishing is retried after 5 and 15 minutes, then given up', async () => {
  const env = environment();
  const insta = fakeInstagram({ fail: { child: 'error' } });
  await queue(env, post('a', NOW));
  await run(env, insta, NOW);
  assert.equal(row(env, 'a').status, 'scheduled');
  assert.equal(row(env, 'a').not_before, NOW + 300);
  assert.ok(!row(env, 'a').last_error.includes(TOKEN), 'the token never ends up in the database');
  await run(env, insta, NOW + 60);
  assert.equal(row(env, 'a').attempts, 1, 'not before the pause is over');
  await run(env, insta, NOW + 300);
  assert.equal(row(env, 'a').not_before, NOW + 300 + 900);
  await run(env, insta, NOW + 1200);
  assert.equal(row(env, 'a').status, 'failed');
  assert.equal(insta.world.published.length, 0);
});

for (const how of ['error', 'network']) {
  test(`an uncertain publication (${how}) is never tried again`, async () => {
    const env = environment();
    const insta = fakeInstagram({ fail: { media_publish: how } });
    await queue(env, post('a', NOW));
    assert.deepEqual((await run(env, insta)).map((r) => r.status), ['needs_review']);
    const calls = insta.world.calls.length;
    await run(env, insta, NOW + 600);
    assert.equal(insta.world.calls.length, calls);
    assert.equal(row(env, 'a').status, 'needs_review');
  });
}

test('the wrong account publishes nothing', async () => {
  const env = environment();
  const insta = fakeInstagram({ username: 'someone_else' });
  await queue(env, post('a', NOW));
  await run(env, insta);
  assert.equal(insta.world.calls.filter((c) => c.method === 'POST').length, 0);
  assert.match(row(env, 'a').last_error, /someone_else/);
});

test('a run that died half way leaves the post for the owner to check', async () => {
  const env = environment();
  const insta = fakeInstagram();
  await queue(env, post('a', NOW));
  env.DB.sqlite.prepare("UPDATE jobs SET status='running', claimed_at=?").run(NOW - 16 * 60);
  await run(env, insta);
  assert.equal(row(env, 'a').status, 'needs_review');
  assert.equal(insta.world.calls.length, 0);
});

test('two runs at the same moment publish the post only once', async () => {
  const env = environment();
  const insta = fakeInstagram();
  await queue(env, post('a', NOW));
  await Promise.all([run(env, insta), run(env, insta)]);
  assert.equal(insta.world.published.length, 1);
});

test('a twenty-slide carousel fits in the free plan limit of 50 calls', async () => {
  const env = environment();
  const insta = fakeInstagram();
  const urls = Array.from({ length: 20 }, (_, i) => `https://img.example/${i}.jpg`);
  await queue(env, post('a', NOW, { urls }));
  await run(env, insta);
  assert.equal(row(env, 'a').status, 'published');
  assert.ok(insta.world.calls.length <= 50, `${insta.world.calls.length} calls`);
});

test('the PC decides the queue: changes and cancellations follow, what already happened does not change', async () => {
  const env = environment();
  const insta = fakeInstagram();
  await queue(env, post('a', NOW), post('b', NOW + 600), post('c', NOW + 900));
  await run(env, insta);                                                        // 'a' goes out
  const answer = await sync(env, {
    jobs: [post('a', NOW + 5000), post('b', NOW + 1200, { caption: 'Nuova' })], keep: ['a', 'b'],
  }, NOW + 10);
  assert.equal(row(env, 'a').status, 'published');
  assert.equal(row(env, 'a').publish_at, NOW);
  assert.equal(row(env, 'b').publish_at, NOW + 1200);
  assert.equal(row(env, 'b').caption, 'Nuova');
  assert.equal(row(env, 'c').status, 'cancelled');
  assert.equal(answer.jobs.find((j) => j.id === 'a').media_id, '90001');
  await sync(env, { jobs: [post('c', NOW + 900)], keep: ['b', 'c'] }, NOW + 20);
  assert.equal(row(env, 'c').status, 'scheduled', 'a post queued again comes back');
});

test('an empty queue on the PC cancels everything still waiting', async () => {
  const env = environment();
  await queue(env, post('a', NOW + 600));
  await sync(env, { jobs: [], keep: [] }, NOW);
  assert.equal(row(env, 'a').status, 'cancelled');
});

const ask = (env, path, { key = KEY, body } = {}) => handle(new Request(`https://cloud.example${path}`, {
  method: body ? 'POST' : 'GET', headers: key ? { Authorization: `Bearer ${key}` } : {}, body: body && JSON.stringify(body),
}), env, { ...fakeInstagram(), now: () => NOW });

test('without the key nothing answers', async () => {
  const env = environment();
  assert.equal((await ask(env, '/v1/status', { key: null })).status, 401);
  assert.equal((await ask(env, '/v1/status', { key: 'x'.repeat(40) })).status, 401);
  assert.equal((await ask(environment(undefined, { CLOUD_KEY: '' }), '/v1/status', { key: '' })).status, 401);
});

test('the PC can send posts, ask how it is going and check the account', async () => {
  const env = environment();
  const sent = await (await ask(env, '/v1/sync', { body: { jobs: [post('a', NOW + 60)], keep: ['a'] } })).json();
  assert.equal(sent.jobs[0].status, 'scheduled');
  assert.equal((await (await ask(env, '/v1/status')).json()).jobs.length, 1);
  assert.equal((await (await ask(env, '/v1/check')).json()).account, 'repertica_demo');
  const bad = await ask(env, '/v1/sync', { body: { jobs: [post('b', NOW, { urls: ['http://x/1.jpg'] })], keep: ['b'] } });
  assert.equal(bad.status, 400);
  assert.equal(row(env, 'b'), undefined);
});

test('one picture is published as a photo post', async () => {
  const env = environment();
  const instagram = fakeInstagram();
  await sync(env, { jobs: [post('p', 1000, { urls: ['https://img.example/1.jpg'], user_tags: [{ slide: 1, username: 'a', x: 0.5, y: 0.5 }] })], keep: ['p'] }, 900);
  const results = await runDue(env, { ...instagram, now: () => 1001 });
  assert.equal(results[0].status, 'published');
  const created = instagram.world.calls.filter((c) => c.path === '1789/media');
  assert.equal(created.length, 1);
  assert.deepEqual(created[0].params, { image_url: 'https://img.example/1.jpg', caption: 'Una didascalia #arte', user_tags: '[{"username":"a","x":0.5,"y":0.5}]' });
});

test('a video is published as a reel, with its cover', async () => {
  const env = environment();
  const instagram = fakeInstagram();
  await sync(env, { jobs: [post('r', 1000, { urls: ['https://img.example/v.mp4', 'https://img.example/cover.jpg'] })], keep: ['r'] }, 900);
  const results = await runDue(env, { ...instagram, now: () => 1001 });
  assert.equal(results[0].status, 'published');
  const created = instagram.world.calls.filter((c) => c.path === '1789/media');
  assert.deepEqual(created.map((c) => c.params), [{ media_type: 'REELS', video_url: 'https://img.example/v.mp4',
    caption: 'Una didascalia #arte', share_to_feed: 'true', cover_url: 'https://img.example/cover.jpg' }]);
});

test('the cloud says it can publish photos and reels, and refuses a video among pictures', async () => {
  const env = environment();
  const answer = await sync(env, { jobs: [], keep: [] }, 900);
  assert.deepEqual(answer.features, ['photo', 'reel', 'story']);
  const mixed = post('x', 1000, { urls: ['https://img.example/v.mp4', 'https://img.example/1.jpg', 'https://img.example/2.jpg'] });
  await assert.rejects(sync(env, { jobs: [mixed], keep: ['x'] }, 900), /Post non valido/);
});

test('a file with no text is published as a story, picture or video, and its numbers are not read', async () => {
  for (const [url, field] of [['https://img.example/story.jpg', 'image_url'], ['https://img.example/video.mp4', 'video_url']]) {
    const env = environment();
    const instagram = fakeInstagram();
    await sync(env, { jobs: [post('s', 1000, { caption: '', urls: [url] })], keep: ['s'] }, 900);
    const results = await runDue(env, { ...instagram, now: () => 1001 });
    assert.equal(results[0].status, 'published');
    const created = instagram.world.calls.filter((c) => c.path === '1789/media');
    assert.deepEqual(created.map((c) => c.params), [{ media_type: 'STORIES', [field]: url }]);
    assert.equal(env.DB.sqlite.prepare('SELECT COUNT(*) AS n FROM media').get().n, 0);
  }
});

test('only a story may come without text', async () => {
  const env = environment();
  await assert.rejects(sync(env, { jobs: [post('x', 1000, { caption: '' })], keep: ['x'] }, 900), /Post non valido/);
});
