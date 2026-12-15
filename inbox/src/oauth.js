// The sign-in of the AI assistants: a small OAuth 2.1 server for one person. An assistant registers itself, the
// owner types their access code on the page below, and the assistant gets tokens that open the MCP server and nothing
// else. Registration alone gives no access; codes and tokens are stored only as hashes.
export const SCOPE = 'inbox';
/** Off unless the owner switched sending on when activating (inbox-setup). */
export const sendingOn = (env) => env.INBOX_SEND === 'on';
const CODE_SECONDS = 300;
const ACCESS_SECONDS = 3600;
const REFRESH_SECONDS = 90 * 86400;       // renewed at every use: unused for this long, the owner signs in again
const KEPT_CLIENTS = 20;
/** Where the answer of a sign-in may be sent. Anything else is refused, so a link cannot send it to a stranger. */
const ALLOWED_HOSTS = ['chatgpt.com', 'chat.openai.com', 'claude.ai', 'claude.com'];
const MIN_CODE_LENGTH = 20;

const encoder = new TextEncoder();
const base64url = (bytes) => btoa(String.fromCharCode(...bytes)).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '');
export const random = (size = 32) => base64url(crypto.getRandomValues(new Uint8Array(size)));
const sha256 = async (text) => new Uint8Array(await crypto.subtle.digest('SHA-256', encoder.encode(text)));
export const hash = async (text) => base64url(await sha256(text));

export async function sameText(a, b) {
  const [left, right] = await Promise.all([sha256(a), sha256(b)]);
  let difference = 0;
  for (let i = 0; i < left.length; i += 1) difference |= left[i] ^ right[i];
  return difference === 0;
}

export function redirectAllowed(uri, env) {
  let url;
  try {
    url = new URL(uri);
  } catch {
    return false;
  }
  if (url.username || url.password || url.hash) return false;
  // An assistant that runs on the owner's own computer (Claude Code, Codex) listens on the loopback address.
  if (url.hostname === 'localhost' || url.hostname === '127.0.0.1') return url.protocol === 'http:' || url.protocol === 'https:';
  const extra = String(env.EXTRA_REDIRECT_HOSTS || '').split(',').map((host) => host.trim()).filter(Boolean);
  return url.protocol === 'https:' && [...ALLOWED_HOSTS, ...extra].includes(url.hostname);
}

const json = (body, status = 200) => new Response(JSON.stringify(body), {
  status, headers: { 'Content-Type': 'application/json', 'Cache-Control': 'no-store', 'Access-Control-Allow-Origin': '*' },
});
const refuse = (error, description, status = 400) => json({ error, error_description: description }, status);

export function protectedResource(origin) {
  return json({
    resource: `${origin}/mcp`, authorization_servers: [origin], bearer_methods_supported: ['header'],
    scopes_supported: [SCOPE], resource_name: 'Repertica Instagram: le tue chat',
  });
}

export function authorizationServer(origin) {
  return json({
    issuer: origin,
    authorization_endpoint: `${origin}/authorize`,
    token_endpoint: `${origin}/token`,
    registration_endpoint: `${origin}/register`,
    response_types_supported: ['code'],
    grant_types_supported: ['authorization_code', 'refresh_token'],
    code_challenge_methods_supported: ['S256'],
    token_endpoint_auth_methods_supported: ['none'],
    scopes_supported: [SCOPE, 'offline_access'],
    authorization_response_iss_parameter_supported: true,
  });
}

export async function register(env, text, now) {
  let body;
  try {
    body = JSON.parse(text);
  } catch {
    return refuse('invalid_client_metadata', 'JSON non valido');
  }
  const uris = body?.redirect_uris;
  if (!Array.isArray(uris) || !uris.length || uris.length > 5
    || !uris.every((uri) => typeof uri === 'string' && uri.length <= 500 && redirectAllowed(uri, env))) {
    return refuse('invalid_redirect_uri', 'Questo assistente non è tra quelli ammessi');
  }
  const id = random(18);
  const name = String(body.client_name || '').slice(0, 80);
  await env.DB.prepare('INSERT INTO oauth_clients(id,name,redirect_uris,created_at) VALUES(?1,?2,?3,?4)')
    .bind(id, name, JSON.stringify(uris), now).run();
  // Registrations that never signed in do not pile up.
  await env.DB.prepare(
    `DELETE FROM oauth_clients WHERE id NOT IN (SELECT client_id FROM oauth_tokens)
       AND id NOT IN (SELECT id FROM oauth_clients ORDER BY created_at DESC, rowid DESC LIMIT ?1)`,
  ).bind(KEPT_CLIENTS).run();
  return json({
    client_id: id, client_id_issued_at: now, client_name: name, redirect_uris: uris,
    grant_types: ['authorization_code', 'refresh_token'], response_types: ['code'], token_endpoint_auth_method: 'none',
  }, 201);
}

const escape = (text) => String(text).replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const FIELDS = ['response_type', 'client_id', 'redirect_uri', 'state', 'code_challenge', 'code_challenge_method', 'scope', 'resource'];

function page(body, { status = 200, target = null } = {}) {
  // The browser applies form-action to every redirect that follows the form too: the assistant's own address, and
  // wherever it sends the browser next (https only).
  const forms = target ? `'self' ${new URL(target).origin} https:` : "'none'";
  return new Response(
    `<!DOCTYPE html><html lang="it"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Repertica Instagram: collega un assistente</title><style>
body{font:16px/1.5 system-ui,sans-serif;background:#f4efe6;color:#14252a;margin:0;padding:24px;display:grid;justify-content:center}
main{background:#fff;border-radius:14px;padding:24px;max-width:440px}h1{font-size:20px;margin-top:0}
input[type=password]{width:100%;box-sizing:border-box;padding:10px;font-size:16px;border:1px solid #bbb;border-radius:8px}
button{margin-top:14px;padding:11px 18px;font-size:16px;border:0;border-radius:8px;background:#5a234f;color:#fff;cursor:pointer}
.bad{color:#9b2c2c}</style></head><body><main>${body}</main></body></html>`,
    {
      status,
      headers: {
        'Content-Type': 'text/html; charset=utf-8', 'Cache-Control': 'no-store', 'Referrer-Policy': 'no-referrer',
        'X-Frame-Options': 'DENY',
        'Content-Security-Policy': `default-src 'none'; style-src 'unsafe-inline'; form-action ${forms}; frame-ancestors 'none'; base-uri 'none'`,
      },
    },
  );
}

/** The request of a sign-in, checked; or the page that says why not. */
async function checkRequest(env, params, origin) {
  const client = params.client_id
    ? await env.DB.prepare('SELECT * FROM oauth_clients WHERE id=?1').bind(params.client_id).first() : null;
  const uris = client ? JSON.parse(client.redirect_uris) : [];
  if (!client || !uris.includes(params.redirect_uri) || !redirectAllowed(params.redirect_uri, env)) {
    return { problem: 'Questa richiesta di accesso non è valida. Ripeti il collegamento dall\'assistente.' };
  }
  if (params.response_type !== 'code' || params.code_challenge_method !== 'S256'
    || !/^[A-Za-z0-9_-]{43,128}$/.test(params.code_challenge || '')) {
    return { problem: 'L\'assistente ha chiesto l\'accesso in un modo che non è ammesso.' };
  }
  const resource = (params.resource || '').replace(/\/$/, '');
  if (resource && resource !== origin && resource !== `${origin}/mcp`) return { problem: 'Richiesta per un altro servizio.' };
  return { client };
}

async function form(env, params, client, message = '') {
  const sends = sendingOn(env) && !(await env.DB.prepare('SELECT review_only FROM reply_settings WHERE id=1').first())?.review_only;
  const host = new URL(params.redirect_uri).host;
  const hidden = FIELDS.filter((name) => params[name] != null)
    .map((name) => `<input type="hidden" name="${name}" value="${escape(params[name])}">`).join('');
  return page(`<h1>Collegare un assistente alle tue chat</h1>
<p>Stai per dare a <b>${escape(host)}</b>${client.name ? ` (si presenta come «${escape(client.name)}»)` : ''} l'accesso alle chat di
<b>@${escape(env.IG_EXPECTED_USERNAME || '')}</b> e alla Pagina Messenger che colleghi. Può leggere le istruzioni e preparare
bozze da controllare nell’app. ${sends
    ? 'Può <b>leggerle</b>, mettere le tue etichette e <b>inviare risposte a tuo nome</b> su Instagram. Un messaggio inviato non si ritira.'
    : 'Può <b>leggerle</b> e mettere le tue etichette. Non può inviare messaggi.'}</p>
<p>Continua solo se hai avviato tu questo collegamento adesso.</p>
${message ? `<p class="bad">${escape(message)}</p>` : ''}
<form method="post" action="/authorize">${hidden}
<label>Codice di accesso (lo trovi nell'app, in Chat)<input type="password" name="access_code" autocomplete="off" required></label>
<button type="submit">Consenti</button></form>`, { status: message ? 401 : 200, target: params.redirect_uri });
}

export async function authorizePage(env, url) {
  const params = Object.fromEntries(FIELDS.filter((name) => url.searchParams.has(name)).map((name) => [name, url.searchParams.get(name)]));
  const { client, problem } = await checkRequest(env, params, url.origin);
  if (problem) return page(`<h1>Accesso non possibile</h1><p>${escape(problem)}</p>`, { status: 400 });
  return form(env, params, client);
}

export async function authorizeSubmit(env, url, text, now) {
  const sent = new URLSearchParams(text);
  const params = Object.fromEntries(FIELDS.filter((name) => sent.has(name)).map((name) => [name, sent.get(name)]));
  const { client, problem } = await checkRequest(env, params, url.origin);
  if (problem) return page(`<h1>Accesso non possibile</h1><p>${escape(problem)}</p>`, { status: 400 });
  const expected = env.INBOX_PASSWORD || '';
  if (expected.length < MIN_CODE_LENGTH || !(await sameText(String(sent.get('access_code') || '').trim(), expected))) {
    return form(env, params, client, 'Codice non corretto.');
  }
  const code = random();
  await env.DB.prepare('INSERT INTO oauth_codes(hash,client_id,redirect_uri,challenge,expires_at) VALUES(?1,?2,?3,?4,?5)')
    .bind(await hash(code), client.id, params.redirect_uri, params.code_challenge, now + CODE_SECONDS).run();
  // The owner just accepted a page that says this assistant may send: remember it for this assistant only.
  if (sendingOn(env) && !(await env.DB.prepare('SELECT review_only FROM reply_settings WHERE id=1').first())?.review_only) {
    await env.DB.prepare('INSERT OR IGNORE INTO oauth_send(client_id) VALUES(?1)').bind(client.id).run();
  }
  const back = new URL(params.redirect_uri);
  back.searchParams.set('code', code);
  if (params.state != null) back.searchParams.set('state', params.state);
  back.searchParams.set('iss', url.origin);
  return new Response(null, { status: 302, headers: { Location: back.toString(), 'Cache-Control': 'no-store', 'Referrer-Policy': 'no-referrer' } });
}

async function issue(env, clientId, now) {
  const access = random();
  const refresh = random();
  await env.DB.prepare('DELETE FROM oauth_tokens WHERE expires_at<?1').bind(now).run();
  await env.DB.prepare('DELETE FROM oauth_codes WHERE expires_at<?1').bind(now).run();
  await env.DB.prepare('INSERT INTO oauth_tokens(hash,kind,client_id,expires_at) VALUES(?1,?2,?3,?4),(?5,?6,?3,?7)')
    .bind(await hash(access), 'access', clientId, now + ACCESS_SECONDS, await hash(refresh), 'refresh', now + REFRESH_SECONDS).run();
  return json({ access_token: access, token_type: 'Bearer', expires_in: ACCESS_SECONDS, refresh_token: refresh, scope: SCOPE });
}

export async function token(env, text, now) {
  const sent = new URLSearchParams(text);
  const grant = sent.get('grant_type');
  if (grant === 'authorization_code') {
    // Deleted as it is read: a code works once.
    const row = await env.DB.prepare('DELETE FROM oauth_codes WHERE hash=?1 RETURNING client_id,redirect_uri,challenge,expires_at')
      .bind(await hash(sent.get('code') || '')).first();
    const verifier = sent.get('code_verifier') || '';
    if (!row || row.expires_at < now || row.client_id !== sent.get('client_id') || row.redirect_uri !== sent.get('redirect_uri')
      || verifier.length < 43 || (await hash(verifier)) !== row.challenge) {
      return refuse('invalid_grant', 'Codice scaduto o non valido');
    }
    return issue(env, row.client_id, now);
  }
  if (grant === 'refresh_token') {
    const row = await env.DB.prepare("DELETE FROM oauth_tokens WHERE hash=?1 AND kind='refresh' AND client_id=?2 RETURNING client_id,expires_at")
      .bind(await hash(sent.get('refresh_token') || ''), sent.get('client_id') || '').first();
    if (!row || row.expires_at < now) return refuse('invalid_grant', 'Accesso scaduto: ricollega l\'assistente');
    return issue(env, row.client_id, now);
  }
  return refuse('unsupported_grant_type', 'Tipo di richiesta non ammesso');
}

/** Who is asking: null when not signed in; `send` only if sending is on and was accepted for this assistant. */
export async function signedIn(env, request, now) {
  const header = request.headers.get('Authorization') || '';
  if (!header.startsWith('Bearer ')) return null;
  const row = await env.DB.prepare("SELECT client_id FROM oauth_tokens WHERE hash=?1 AND kind='access' AND expires_at>?2")
    .bind(await hash(header.slice(7)), now).first();
  if (!row) return null;
  const send = sendingOn(env)
    && Boolean(await env.DB.prepare('SELECT 1 AS ok FROM oauth_send WHERE client_id=?1').bind(row.client_id).first());
  return { client: row.client_id, send };
}

export async function revokeAll(env) {
  for (const table of ['oauth_tokens', 'oauth_codes', 'oauth_clients', 'oauth_send']) await env.DB.prepare(`DELETE FROM ${table}`).run();
}

/** How many assistants can still get in. */
export async function connected(env, now) {
  const row = await env.DB.prepare("SELECT COUNT(DISTINCT client_id) AS n FROM oauth_tokens WHERE kind='refresh' AND expires_at>?1")
    .bind(now).first();
  return Number(row?.n || 0);
}
