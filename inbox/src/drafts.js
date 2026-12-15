// The assistant may only propose a new text. The owner's private API edits, dismisses and approves it.
import { visible } from './meta.js';
import { sendingOn } from './oauth.js';
import { REPLY_WINDOW } from './store.js';

export const TEXT_BYTES = 1000;
const CHANGED = 'La chat, la bozza o le istruzioni sono cambiate. Aggiorna e rileggi prima di continuare.';

export function replyText(text) {
  const body = typeof text === 'string' ? text.trim() : '';
  if (!body) throw new Error('Il messaggio è vuoto. Non ho inviato nulla.');
  if (new TextEncoder().encode(body).length > TEXT_BYTES) {
    throw new Error(`Il messaggio supera i ${TEXT_BYTES} byte. Accorcialo prima di continuare.`);
  }
  return body;
}

export async function settings(env) {
  const row = await env.DB.prepare('SELECT * FROM reply_settings WHERE id=1').first();
  return { instructions: row?.instructions || '', revision: row?.revision || '',
    review_only: !sendingOn(env) || Boolean(row?.review_only), direct_configured: sendingOn(env) };
}

export async function changeSettings(env, { instructions, revision, review_only: reviewOnly }) {
  if (typeof instructions !== 'string' || instructions.length > 6000 || typeof reviewOnly !== 'boolean'
    || typeof revision !== 'string') throw new Error('Istruzioni non valide. Puoi usare al massimo 6000 caratteri.');
  const result = await env.DB.prepare(
    `INSERT INTO reply_settings(id,instructions,revision,review_only)
     SELECT 1,?1,?2,?3 WHERE COALESCE((SELECT revision FROM reply_settings WHERE id=1),'')=?4
     ON CONFLICT(id) DO UPDATE SET instructions=excluded.instructions,revision=excluded.revision,review_only=excluded.review_only`,
  ).bind(instructions.trim(), crypto.randomUUID(), reviewOnly || !sendingOn(env) ? 1 : 0, revision).run();
  if (!result.meta.changes) throw new Error(CHANGED);
  return settings(env);
}

// Same constraints at creation, editing and the final atomic claim. The chat may have changed during the live read.
const CURRENT = `EXISTS (SELECT 1 FROM chats c WHERE c.id=?1 AND c.unreadable=0 AND c.label<>'ignore'
    AND c.last_in_at>MAX(COALESCE(c.last_out_at,0),COALESCE(c.done_at,0),?2-${REPLY_WINDOW})
    AND ?3=(SELECT id FROM messages WHERE chat_id=c.id ORDER BY sent_at DESC,id DESC LIMIT 1))
  AND ?4=COALESCE((SELECT revision FROM reply_settings WHERE id=1),'')
  AND NOT EXISTS (SELECT 1 FROM state WHERE key='stopped' AND value='true')`;

export async function saveDraft(env, input, now, owner = false) {
  const { chat_id: chat, last_message_id: message, revision, text } = input;
  const previous = owner ? input.draft_id || '' : '';
  if (!chat || !visible(env, chat) || !message || typeof revision !== 'string' || (!owner && !revision)) {
    throw new Error('Leggi prima instagram_reply_settings e la chat. Il proprietario deve salvare le istruzioni nell’app.');
  }
  const id = crypto.randomUUID();
  const body = replyText(text);
  const result = await env.DB.prepare(
    `INSERT INTO reply_drafts(chat_id,id,message_id,revision,text,author,updated_at,status)
     SELECT ?1,?5,?3,?4,?6,?7,?2,'pending' WHERE ${CURRENT}
       AND (?8='' OR EXISTS (SELECT 1 FROM reply_drafts WHERE chat_id=?1 AND id=?8))
     ON CONFLICT(chat_id) DO UPDATE SET id=excluded.id,message_id=excluded.message_id,revision=excluded.revision,
       text=excluded.text,author=excluded.author,updated_at=excluded.updated_at,status='pending'
     WHERE (?8='' AND reply_drafts.status IN ('discarded','sent') AND (reply_drafts.message_id<>?3 OR ?7='owner'))
        OR (?7='owner' AND reply_drafts.id=?8 AND reply_drafts.status='pending')`,
  ).bind(chat, now, message, revision, id, body, owner ? 'owner' : 'assistant', previous).run();
  if (!result.meta.changes) {
    const existing = await env.DB.prepare('SELECT * FROM reply_drafts WHERE chat_id=?1').bind(chat).first();
    if (!owner && existing?.status === 'pending' && existing.message_id === message && existing.revision === revision
      && existing.text === body) return { saved: true, sent: false, draft_id: existing.id };
    throw new Error('Bozza non salvata. Potrebbe già esserci una risposta, oppure sono scadute le 24 ore. ' + CHANGED);
  }
  return { saved: true, sent: false, draft_id: id };
}

export async function discardDraft(env, { chat_id: chat, draft_id: id, regenerate }, now) {
  if (!visible(env, chat) || !id) throw new Error(CHANGED);
  // Only an explicit request to regenerate releases the slot for the same incoming message.
  const result = regenerate === true
    ? await env.DB.prepare("DELETE FROM reply_drafts WHERE chat_id=?1 AND id=?2 AND status='pending'").bind(chat, id).run()
    : await env.DB.prepare(
      `UPDATE reply_drafts SET status='discarded',text='',updated_at=?3 WHERE chat_id=?1 AND id=?2
        AND (status IN ('pending','unknown') OR (status='sending' AND updated_at<?3-180))`,
    ).bind(chat, id, now).run();
  if (!result.meta.changes) throw new Error(CHANGED);
  return { discarded: true };
}

export async function claimDraft(env, input, now, body) {
  const { chat_id: chat, last_message_id: message, draft_id: id, revision } = input;
  if (!id || !message || typeof revision !== 'string') throw new Error(CHANGED);
  const result = await env.DB.prepare(
    `UPDATE reply_drafts SET status='sending',updated_at=?2
     WHERE chat_id=?1 AND id=?5 AND message_id=?3 AND revision=?4 AND text=?6 AND status='pending' AND ${CURRENT}`,
  ).bind(chat, now, message, revision, id, body).run();
  if (!result.meta.changes) throw new Error(CHANGED);
  return (status) => env.DB.prepare(
    `UPDATE reply_drafts SET status=?2,text=CASE WHEN ?2='sent' THEN '' ELSE text END
     WHERE id=?1 AND status='sending'`,
  ).bind(id, status).run();
}
