// For tests and for looking at the app's screen: the real Worker code on a local port, with the in-memory database
// and a fake Instagram holding invented chats. POST /_chats replaces them; GET /_world says what was asked.
import { createServer } from 'node:http';
import { handle } from '../src/index.js';
import { chat, environment, fakeInstagram, message } from './support.mjs';

const HOUR = 3600;
const env = environment();
const now = Math.floor(Date.now() / 1000);
// The fake's messages are placed relative to a fixed instant: shift them to the present.
const shifted = (chats) => chats.map((item) => ({
  ...item, messages: item.messages.map(({ ago, ...m }) => ({ ...m, at: now - ago })),
}));
const said = (from, text, ago, extra = {}) => ({ ...message(from, text, 0, extra), ago });

const invented = [
  chat('quote', [said('them', 'Ciao! Ho visto la tela blu, quanto costa?', 26 * HOUR), said('me', 'Ciao, ti preparo un preventivo', 25 * HOUR),
    said('them', 'Perfetto, mi serve 50x70. Riesci entro Natale?', 3 * HOUR)], { peer: 'giulia.esempio' }),
  chat('show', [said('them', 'Dove posso vedere i quadri dal vivo?', 5 * HOUR)], { peer: 'marco.prova' }),
  chat('voice', [said('them', '', 9 * HOUR, { attachments: { data: [{ mime_type: 'audio/mp4' }] } })], { peer: 'sara.demo' }),
  chat('heart', [said('them', '🔥🔥', 2 * HOUR)], { peer: 'fan.inventato' }),
  chat('tag', [said('them', '', 7 * HOUR, { story: { mention: { id: '1' } } })], { peer: 'galleria.finta' }),
  chat('promo', [said('them', '', 30 * HOUR, { attachments: { data: [{ generic_template: { title: 'Guadagna follower subito!' } }] } })], { peer: 'offerte.bot' }),
  chat('old', [said('them', 'Grazie mille', 50 * HOUR), said('me', 'A presto!', 49 * HOUR)], { peer: 'luca.esempio' }),
  chat('closed', [said('them', 'x', 40 * HOUR)], { peer: 'non.leggibile', unreadable: true }),
];
const world = { chats: shifted(invented) };
const insta = fakeInstagram(world);
let clock = now;

const server = createServer(async (request, response) => {
  const chunks = [];
  for await (const chunk of request) chunks.push(chunk);
  const body = Buffer.concat(chunks).toString('utf8');
  const answer = (status, value, headers = {}) => {
    response.writeHead(status, { 'Content-Type': 'application/json', ...headers });
    response.end(typeof value === 'string' ? value : JSON.stringify(value));
  };
  const url = new URL(request.url, 'http://localhost');
  if (url.pathname === '/_chats') {
    world.chats = shifted(JSON.parse(body));
    return answer(200, {});
  }
  if (url.pathname === '/_clock') {
    clock = now + Number(url.searchParams.get('later'));
    return answer(200, {});
  }
  if (url.pathname === '/_world') return answer(200, { calls: world.calls });
  const result = await handle(
    new Request(`https://chats.example${request.url}`, { method: request.method, headers: request.headers, body: body || undefined }),
    env, { fetcher: insta.fetcher, now: () => clock },
  );
  return answer(result.status, await result.text(), Object.fromEntries(result.headers));
});

server.listen(0, '127.0.0.1', () => process.stdout.write(`${server.address().port}\n`));
process.stdin.on('end', () => process.exit(0));
process.stdin.resume();
