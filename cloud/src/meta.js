// The few official Instagram API calls the cloud needs to publish a post and to answer comments. Same paths, same rules as
// src/repertica_instagram/meta.py: everything before media_publish only builds private containers.

export class MetaError extends Error {
  constructor(message, { status = null, code = null, subcode = null, network = false } = {}) {
    super(message);
    this.status = status;
    this.code = code;
    this.subcode = subcode;
    this.network = network;       // no readable answer: a write may or may not have reached Meta
  }
}

/** Raised before the final media_publish call: nothing can be on Instagram, so trying again later is safe. */
export class PrePublishError extends Error {}

const CONTAINER_WAITS = [2, 4, 8, 15, 30, 45, 60, 60, 60];
/** A video takes minutes to be processed: ask less often and for longer. */
const REEL_WAITS = [5, 10, 20, 30, 60, 60, 60, 60, 60, 60, 60];
export const isVideo = (url) => /\.(mp4|mov)$/i.test(String(url).split('?')[0]);
/** Cloudflare's free plan allows 50 outgoing calls per run: stop well before, while nothing is published yet. */
const MAX_CALLS = 46;

export function metaClient(env, { fetcher = fetch, sleep = (s) => new Promise((r) => setTimeout(r, s * 1000)) } = {}) {
  const mode = (env.IG_API_MODE || 'instagram').toLowerCase();
  const host = mode === 'unified' ? 'graph.facebook.com' : 'graph.instagram.com';
  const version = env.IG_GRAPH_VERSION || 'v27.0';
  const token = env.IG_ACCESS_TOKEN || '';
  const account = String(env.IG_USER_ID || '');
  const expected = String(env.IG_EXPECTED_USERNAME || '').replace(/^@/, '').toLowerCase();
  let calls = 0;

  const clean = (text) => (token ? String(text).split(token).join('[REDACTED]') : String(text));

  async function request(method, path, params = {}, { asJson = false } = {}) {
    if (!token || !account) throw new MetaError('Nel cloud mancano IG_ACCESS_TOKEN o IG_USER_ID');
    calls += 1;
    let url = `https://${host}/${version}/${path}`;
    const options = { method, headers: { Authorization: `Bearer ${token}`, Accept: 'application/json' } };
    if (method === 'GET') {
      const query = new URLSearchParams(params).toString();
      if (query) url += `?${query}`;
    } else if (asJson) {
      options.headers['Content-Type'] = 'application/json';
      options.body = JSON.stringify(params);
    } else {
      options.headers['Content-Type'] = 'application/x-www-form-urlencoded';
      options.body = new URLSearchParams(params).toString();
    }
    let response;
    let value;
    try {
      options.signal = AbortSignal.timeout(30_000);
      response = await fetcher(url, options);
      value = await response.json();
    } catch (error) {
      throw new MetaError(`Connessione a Meta non riuscita: ${error?.name || 'errore di rete'}`, { network: true });
    }
    const problem = value && typeof value === 'object' ? value.error : null;
    if (!response.ok || problem) {
      throw new MetaError(
        clean(`Meta API HTTP ${response.status}: ${problem?.message || 'errore sconosciuto'} (code ${problem?.code ?? '?'})`),
        { status: response.status, code: problem?.code ?? null, subcode: problem?.error_subcode ?? null },
      );
    }
    return value;
  }

  /** Refuses to go on unless the token still gives access to the very account the owner connected. */
  async function checkIdentity() {
    let id;
    let username;
    if (mode === 'unified') {
      const rows = (await request('GET', 'me/assigned_instagram_accounts', { fields: 'id,username', limit: '100' })).data || [];
      const match = rows.find((row) => String(row.id) === account);
      if (!match) throw new MetaError("Il token non dà accesso all'account IG_USER_ID: pubblicazione bloccata");
      id = String(match.id);
      username = match.username || (await request('GET', account, { fields: 'username' })).username || '';
    } else {
      const answer = await request('GET', 'me', { fields: 'user_id,username' });
      const profile = Array.isArray(answer.data) ? answer.data[0] || {} : answer;
      id = String(profile.user_id);
      username = profile.username || '';
      if (id !== account) throw new MetaError('ID account Meta differente da IG_USER_ID: pubblicazione bloccata');
    }
    if (expected && username.toLowerCase() !== expected) {
      throw new MetaError(`Account @${username || '?'} diverso da IG_EXPECTED_USERNAME: pubblicazione bloccata`);
    }
    return { id, username };
  }

  async function awaitContainer(id, waits = CONTAINER_WAITS) {
    for (const wait of [...waits, null]) {
      if (calls >= MAX_CALLS) throw new MetaError('Troppe richieste in un solo giro: si riprova tra poco');
      const result = await request('GET', String(id), { fields: 'status_code' });
      const status = result.status_code || '';
      if (status === 'FINISHED' || status === 'PUBLISHED') return;
      if (status !== 'IN_PROGRESS' && status !== '') throw new MetaError(`Container ${id}: ${status}`);
      if (wait !== null) await sleep(wait);
    }
    throw new MetaError('Instagram non ha finito di preparare il contenuto in tempo: nessun post è stato pubblicato.');
  }

  const tagsOf = (userTags, slide) => userTags.filter((t) => t.slide === slide).map(({ username, x, y }) => ({ username, x, y }));

  async function create(params, waits) {
    const container = (await request('POST', `${account}/media`, params)).id;
    await awaitContainer(container, waits);
    return container;
  }

  /**
   * Builds the private containers and returns the id to publish. Throws PrePublishError: safe to retry.
   * One picture is a photo post, several are a carousel; a video (with an optional cover after it) is a reel.
   * A single file with no text is a story: every other kind of post has a description.
   */
  async function preparePost(urls, caption, userTags = []) {
    try {
      await checkIdentity();
      if (!Array.isArray(urls) || urls.length < 1 || urls.length > 20) throw new MetaError('Un post richiede da 1 a 20 file');
      if (caption === '' && urls.length === 1) {
        const moving = isVideo(urls[0]);
        return await create({ media_type: 'STORIES', [moving ? 'video_url' : 'image_url']: urls[0] }, moving ? REEL_WAITS : undefined);
      }
      if (isVideo(urls[0])) {
        const reel = { media_type: 'REELS', video_url: urls[0], caption, share_to_feed: 'true' };
        if (urls[1]) reel.cover_url = urls[1];
        return await create(reel, REEL_WAITS);
      }
      if (urls.length === 1) {
        const photo = { image_url: urls[0], caption };
        const tags = tagsOf(userTags, 1);
        if (tags.length) photo.user_tags = JSON.stringify(tags);
        return await create(photo);
      }
      const children = [];
      for (const [index, url] of urls.entries()) {
        const params = { image_url: url, is_carousel_item: 'true' };
        const tags = tagsOf(userTags, index + 1);
        if (tags.length) params.user_tags = JSON.stringify(tags);
        children.push(await create(params));
      }
      return await create({ media_type: 'CAROUSEL', children: children.join(','), caption });
    } catch (error) {
      throw new PrePublishError(error.message);
    }
  }

  /** The one irreversible call. Any failure here is uncertain: the post may be online. */
  async function publishContainer(container) {
    const published = await request('POST', `${account}/media_publish`, { creation_id: container });
    if (!published.id) throw new MetaError('Pubblicazione senza ID: verifica lo stato prima di ritentare');
    return String(published.id);
  }

  /** One page of the top-level comments of a post, newest first. */
  async function listComments(mediaId, after = null) {
    const base = { limit: '50', ...(after ? { after } : {}) };
    let response;
    try {
      response = await request('GET', `${mediaId}/comments`, { ...base, fields: 'id,text,timestamp,username,from{id,username}' });
    } catch (error) {
      if (error.code !== 100) throw error;          // only "no such field" is worth a plainer request
      response = await request('GET', `${mediaId}/comments`, { ...base, fields: 'id,text,timestamp,username' });
    }
    const data = (response.data || []).filter((item) => item?.id).map((item) => ({
      id: String(item.id),
      text: String(item.text || ''),
      timestamp: item.timestamp || null,
      username: String(item.username || item.from?.username || '') || null,
      user_id: item.from?.id ? String(item.from.id) : null,
    }));
    return { data, next: response.paging?.next ? response.paging?.cursors?.after || null : null };
  }

  /** The private message that answers a comment. */
  async function privateReply(commentId, text) {
    const result = await request('POST', `${account}/messages`,
      { recipient: { comment_id: commentId }, message: { text } }, { asJson: true });
    return { message_id: result.message_id || null };
  }

  /** A public reply under a comment. */
  async function postCommentReply(commentId, message) {
    return request('POST', `${commentId}/replies`, { message });
  }

  const METRICS = ['reach', 'views', 'saved', 'shares', 'likes', 'comments', 'total_interactions', 'follows', 'profile_visits'];

  /** {metric: integer}. Meta returns an empty list, not zeros, when there is no data. */
  const numbers = (response) => {
    const values = {};
    for (const item of response.data || []) {
      const found = item?.values?.[0]?.value ?? item?.total_value?.value;
      if (item?.name && Number.isInteger(found)) values[item.name] = found;
    }
    return values;
  };

  /** Like MetaAPI.media_insights: all at once, else one by one. A connection problem is thrown to the caller. */
  async function mediaInsights(mediaId) {
    let values = {};
    let last = null;
    try {
      values = numbers(await request('GET', `${mediaId}/insights`, { metric: METRICS.join(',') }));
      return { values, unavailable: METRICS.filter((m) => !(m in values)), error: null };
    } catch (error) {
      if (error.network || (error.status || 0) >= 500) throw error;
      last = String(error.message);
    }
    let failures = 0;
    for (const metric of METRICS) {
      try {
        Object.assign(values, numbers(await request('GET', `${mediaId}/insights`, { metric })));
        failures = 0;
      } catch (error) {
        if (error.network) throw error;
        last = String(error.message);
        failures += 1;
        if (failures >= 3 && !Object.keys(values).length) break;
      }
    }
    return { values, unavailable: METRICS.filter((m) => !(m in values)), error: Object.keys(values).length ? null : last };
  }

  async function mediaCounters(mediaId) {
    try {
      const found = await request('GET', String(mediaId), { fields: 'like_count,comments_count' });
      return Object.fromEntries(Object.entries(found).filter(([k]) => k === 'like_count' || k === 'comments_count'));
    } catch (error) {
      if (error.network) throw error;
      return {};
    }
  }

  async function profileCounts() {
    const response = await request('GET', mode === 'unified' ? account : 'me', { fields: 'followers_count,media_count' });
    return Array.isArray(response.data) ? response.data[0] || {} : response;
  }

  return {
    checkIdentity, preparePost, publishContainer, listComments, privateReply, postCommentReply,
    mediaInsights, mediaCounters, profileCounts,
  };
}
