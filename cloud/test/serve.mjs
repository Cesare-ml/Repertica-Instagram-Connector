// For tests only: the real Worker code on a local port, with the in-memory database and the fake Instagram.
// POST /_run?now=<seconds> plays one minute of the cloud's clock; GET /_world says what "Instagram" received.
import { createServer } from 'node:http';
import { everyMinute, handle } from '../src/index.js';
import { environment, fakeInstagram } from './support.mjs';

const env = environment();
const world = {};
const insta = fakeInstagram(world);
let clock = Math.floor(Date.now() / 1000);

const server = createServer(async (request, response) => {
  const url = new URL(request.url, 'http://localhost');
  const chunks = [];
  for await (const chunk of request) chunks.push(chunk);
  const body = Buffer.concat(chunks).toString('utf8');
  const answer = (status, value) => {
    response.writeHead(status, { 'Content-Type': 'application/json' });
    response.end(typeof value === 'string' ? value : JSON.stringify(value));
  };
  if (url.pathname === '/_run') {
    clock = Number(url.searchParams.get('now'));
    const ran = await everyMinute(env, { ...insta, now: () => clock });
    return answer(200, ran.posts);
  }
  if (url.pathname === '/_fail') {
    world.fail = JSON.parse(body);
    return answer(200, {});
  }
  if (url.pathname === '/_comment') {
    (world.comments ||= []).unshift(JSON.parse(body));
    return answer(200, {});
  }
  if (url.pathname === '/_world') {
    return answer(200, { published: world.published.length, calls: world.calls, dms: world.dms || [], replies: world.replies || [] });
  }
  const result = await handle(
    new Request(`https://cloud.example${request.url}`, { method: request.method, headers: request.headers, body: body || undefined }),
    env, { ...insta, now: () => clock },
  );
  return answer(result.status, await result.text());
});

server.listen(0, '127.0.0.1', () => process.stdout.write(`${server.address().port}\n`));
process.stdin.on('end', () => process.exit(0));
process.stdin.resume();
