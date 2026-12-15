// Reading is all GET. Never reuse Instagram credentials or ids for a Facebook Page.

export class MetaError extends Error {
  constructor(message, { status = null, code = null, network = false } = {}) {
    super(message);
    this.status = status;
    this.code = code;
    this.network = network;
  }
}

export const PAGE_SIZE = 25;
/** Meta only gives the 20 most recent messages of a conversation. */
export const MESSAGE_LIMIT = 20;
const MESSAGE_FIELDS = `messages.limit(${MESSAGE_LIMIT}){id,created_time,from,message,attachments,shares,story,is_unsupported}`;
const PAGE_FIELDS = `messages.limit(${MESSAGE_LIMIT}){id,created_time,from,message,attachments}`;

export const messengerPage = (env) => /^\d{1,32}$/.test(env.FB_PAGE_ID || '') && env.FB_PAGE_TOKEN && env.FB_PAGE_TOKEN !== 'spento'
  ? String(env.FB_PAGE_ID) : null;
export const isMessenger = (id) => String(id).startsWith('fb:');
export const pagePrefix = (env) => messengerPage(env) ? `fb:${messengerPage(env)}:` : null;
export const visible = (env, id) => !isMessenger(id) || Boolean(pagePrefix(env) && String(id).startsWith(pagePrefix(env)));

export function metaReader(env, { fetcher = fetch } = {}, messenger = false) {
  const mode = messenger ? 'messenger' : (env.IG_API_MODE || 'instagram').toLowerCase();
  const host = messenger || mode === 'unified' ? 'graph.facebook.com' : 'graph.instagram.com';
  const version = env.IG_GRAPH_VERSION || 'v27.0';
  const token = (messenger ? env.FB_PAGE_TOKEN : env.IG_ACCESS_TOKEN) || '';
  const account = messenger ? messengerPage(env) : String(env.IG_USER_ID || '');
  const expected = messenger ? '' : String(env.IG_EXPECTED_USERNAME || '').replace(/^@/, '').toLowerCase();
  const prefix = messenger ? pagePrefix(env) : '';
  const messageId = (id) => prefix + String(id);

  const clean = (text) => (token ? String(text).split(token).join('[REDACTED]') : String(text));

  async function request(method, path, params = {}, body = null) {
    if (!token || !account) throw new MetaError(messenger ? 'Messenger non è collegato.' : 'Nel cloud mancano IG_ACCESS_TOKEN o IG_USER_ID');
    const query = new URLSearchParams(params).toString();
    const url = `https://${host}/${version}/${path}${query ? `?${query}` : ''}`;
    let response;
    let value;
    try {
      response = await fetcher(url, {
        // Workers only supports manual or follow. Never forward the bearer token to a redirect.
        method, redirect: 'manual',
        headers: { Authorization: `Bearer ${token}`, Accept: 'application/json', ...(body ? { 'Content-Type': 'application/json' } : {}) },
        ...(body ? { body: JSON.stringify(body) } : {}),
        signal: AbortSignal.timeout(30_000),
      });
      if (response.status >= 300 && response.status < 400) {
        throw new MetaError('Reindirizzamento inatteso da Meta.', { status: response.status, network: true });
      }
      value = await response.json();
    } catch (error) {
      if (error instanceof MetaError) throw error;
      throw new MetaError(`Connessione a Meta non riuscita: ${error?.name || 'errore di rete'}`, { network: true });
    }
    const problem = value && typeof value === 'object' ? value.error : null;
    if (!response.ok || problem) {
      throw new MetaError(
        clean(`Meta API HTTP ${response.status}: ${problem?.message || 'errore sconosciuto'} (code ${problem?.code ?? '?'})`),
        { status: response.status, code: problem?.code ?? null },
      );
    }
    return value;
  }
  const get = (path, params) => request('GET', path, params);

  /** Refuses to go on unless the token gives access to the very account the owner connected. */
  async function checkIdentity() {
    if (messenger) {
      const page = await get('me', { fields: 'id,name' });
      if (String(page.id) !== account) throw new MetaError('Il token appartiene a un’altra Pagina Facebook.');
      return { id: account, username: page.name || '' };
    }
    let id;
    let username;
    if (mode === 'unified') {
      const rows = (await get('me/assigned_instagram_accounts', { fields: 'id,username', limit: '100' })).data || [];
      const match = rows.find((row) => String(row.id) === account);
      if (!match) throw new MetaError("Il token non dà accesso all'account IG_USER_ID");
      id = String(match.id);
      username = match.username || (await get(account, { fields: 'username' })).username || '';
    } else {
      const answer = await get('me', { fields: 'user_id,username' });
      const profile = Array.isArray(answer.data) ? answer.data[0] || {} : answer;
      id = String(profile.user_id);
      username = profile.username || '';
      if (id !== account) throw new MetaError('ID account Meta differente da IG_USER_ID');
    }
    if (expected && username.toLowerCase() !== expected) {
      throw new MetaError(`Account @${username || '?'} diverso da IG_EXPECTED_USERNAME`);
    }
    return { id, username };
  }

  const isOwn = (person) => String(person?.id ?? '') === account
    || (Boolean(expected) && String(person?.username ?? '').toLowerCase() === expected);

  /** One page of conversations, newest first. `after` is the cursor of the previous page. */
  async function listChats(after = null) {
    const response = await get(messenger || mode === 'unified' ? `${account}/conversations` : 'me/conversations', {
      platform: messenger ? 'messenger' : 'instagram', fields: 'updated_time,participants',
      limit: String(PAGE_SIZE), ...(after ? { after } : {}),
    });
    const chats = (response.data || []).filter((item) => item?.id).map((item) => {
      const other = (item.participants?.data || []).find((person) => !isOwn(person));
      return { id: prefix + item.id, updated_time: String(item.updated_time || ''),
        peer: String((messenger ? other?.name : other?.username) || '') };
    });
    return { chats, after: response.paging?.next ? response.paging?.cursors?.after || null : null };
  }

  /** The last messages of one conversation, as Meta gives them. */
  async function readChat(chatId) {
    if (!visible(env, chatId) || isMessenger(chatId) !== messenger) throw new MetaError('Conversazione non disponibile.');
    const response = await get(encodeURIComponent(chatId.slice(prefix.length)), { fields: messenger ? PAGE_FIELDS : MESSAGE_FIELDS });
    return (response.messages?.data || []).filter((item) => item?.id).map((item) => ({ ...item, id: messageId(item.id) }));
  }

  /** One text message. `recipient` is the id that person's own messages carry. */
  async function sendText(recipient, text) {
    if (messenger) return request('POST', `${account}/messages`, {},
      { messaging_type: 'RESPONSE', recipient: { id: recipient }, message: { text } });
    return request('POST', mode === 'unified' ? `${account}/messages` : 'me/messages', {},
      { recipient: { id: recipient }, message: { text } });
  }

  return { checkIdentity, listChats, readChat, sendText, isOwn, messageId };
}
