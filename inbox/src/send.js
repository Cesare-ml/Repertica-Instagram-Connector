// Sending a reply, in the owner's name. A message cannot be taken back, so everything is checked first: only in a chat
// that exists, only within 24 hours of their last message, only if nothing happened since the assistant read it, never
// the same text twice, and no more than a handful an hour.
import { MetaError, metaReader } from './meta.js';
import { hash, sendingOn } from './oauth.js';
import { REPLY_WINDOW, localTime, zoneOf } from './store.js';
import { save, stored } from './sync.js';

export const TEXT_BYTES = 1000;
export const PER_HOUR = 20;
export const PER_DAY = 60;

/** Meta answered in a way that does not say whether the message left. */
const unsure = (error) => error.network || error.status >= 500 || error.code === 1 || error.code === 2;

export async function sendReply(env, { chat_id: chatId, text, last_message_id: seenId } = {}, now, options = {}) {
  if (!sendingOn(env)) throw new Error("L'invio è spento: non ho inviato nulla.");
  const body = typeof text === 'string' ? text.trim() : '';
  if (!body) throw new Error('Il messaggio è vuoto: non ho inviato nulla.');
  if (new TextEncoder().encode(body).length > TEXT_BYTES) {
    throw new Error(`Il messaggio supera i ${TEXT_BYTES} byte di Instagram: accorcialo. Non ho inviato nulla.`);
  }
  const chat = await env.DB.prepare('SELECT id,peer,updated_time FROM chats WHERE id=?1').bind(String(chatId)).first();
  if (!chat) throw new Error('Chat non trovata: non ho inviato nulla.');

  // Not the copy: what Instagram holds now.
  const meta = metaReader(env, options);
  let raw;
  try {
    raw = await meta.readChat(chat.id);
  } catch (error) {
    if (!(error instanceof MetaError)) throw error;
    throw new Error(`Non riesco a rileggere la chat, quindi non invio. ${error.message}`);
  }
  const messages = raw.map((item) => stored(meta, chat.id, item));
  await save(env.DB, [{ chat, messages, unreadable: false }]);   // a refusal below is then explained by the copy too

  const seen = messages.find((message) => message.id === seenId);
  if (!seen || messages.some((message) => message.sent_at > seen.sent_at)) {
    throw new Error('La chat è cambiata da quando l\'hai letta: non ho inviato nulla. Rileggila con instagram_chat, '
      + 'mostra di nuovo la risposta al proprietario e poi invia.');
  }
  const theirs = raw.filter((item) => !meta.isOwn(item.from))
    .map((item) => ({ id: String(item.from?.id ?? ''), at: stored(meta, chat.id, item).sent_at }))
    .sort((a, b) => b.at - a.at);
  if (new Set(theirs.map((item) => item.id)).size > 1) {
    throw new Error('È una conversazione con più persone: non invio. Il proprietario può rispondere da Instagram.');
  }
  const last = theirs[0];
  if (!last?.id || now - last.at >= REPLY_WINDOW) {
    throw new Error('Sono passate più di 24 ore dal suo ultimo messaggio: Instagram non permette di inviare da qui. '
      + 'Il proprietario può rispondere dall\'app di Instagram.');
  }

  // One statement claims the send, so that two calls at once cannot both go out.
  const digest = await hash(body);
  const claim = await env.DB.prepare(
    `INSERT INTO sends(chat_id,text_hash,at,status)
     SELECT ?1,?2,?3,'sending'
     WHERE NOT EXISTS (SELECT 1 FROM sends WHERE chat_id=?1 AND text_hash=?2 AND at>?3-86400 AND status<>'failed')
       AND (SELECT COUNT(*) FROM sends WHERE at>?3-3600 AND status<>'failed')<?4
       AND (SELECT COUNT(*) FROM sends WHERE at>?3-86400 AND status<>'failed')<?5
     RETURNING id`,
  ).bind(chat.id, digest, now, PER_HOUR, PER_DAY).first();
  if (!claim) {
    const same = await env.DB.prepare("SELECT 1 AS ok FROM sends WHERE chat_id=?1 AND text_hash=?2 AND at>?3 AND status<>'failed'")
      .bind(chat.id, digest, now - 86400).first();
    throw new Error(same ? 'Questo stesso testo è già partito in questa chat nelle ultime 24 ore: non lo ripeto.'
      : `Limite di sicurezza raggiunto (${PER_HOUR} invii l'ora, ${PER_DAY} al giorno): non ho inviato nulla.`);
  }
  const close = (status) => env.DB.prepare('UPDATE sends SET status=?2 WHERE id=?1').bind(claim.id, status).run();

  let answer;
  try {
    answer = await meta.sendText(last.id, body);
  } catch (error) {
    if (!(error instanceof MetaError)) throw error;           // the claim stays: better refused than sent twice
    await close(unsure(error) ? 'unknown' : 'failed');
    throw new Error(unsure(error)
      ? `Non so se il messaggio è partito: non riprovare, fai controllare la chat su Instagram. ${error.message}`
      : `Meta ha rifiutato: non è partito nulla. ${error.message}`);
  }
  await close('sent');
  // In the copy at once, so the chat leaves the list of those to answer; the next reading confirms it.
  const mine = { id: String(answer?.message_id || `sent-${claim.id}`), chat_id: chat.id, sent_at: now, from_me: 1, kind: 'text', text: body };
  await save(env.DB, [{ chat, messages: [...messages, mine], unreadable: false }]);
  return { sent: true, to: chat.peer || null, text: body, at: localTime(now, zoneOf(env)) };
}
