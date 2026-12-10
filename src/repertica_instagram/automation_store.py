"""Persistence of the comment automations: definitions, the comments they answered, and the engine's small state.

Everything lives in the same SQLite file as the posts (``Store``), created additively: see automation_schema.py.
"""
from __future__ import annotations

import json
import sqlite3
import uuid

from .automations import definition_digest
from .store import Store

DEFINITION_COLUMNS = ('name', 'media_id', 'media_label', 'media_permalink', 'match_mode', 'keywords', 'dm_text',
                      'destination_url', 'destination_title', 'reply_enabled', 'reply_variants', 'dedupe_mode',
                      'starts_at', 'ends_at', 'include_existing')
EVENT_COLUMNS = frozenset({
    'state', 'reason', 'detail', 'dm_state', 'dm_text', 'dm_message_id', 'dm_at', 'reply_state', 'reply_text',
    'reply_comment_id', 'reply_at', 'attempts', 'next_attempt_at', 'dedupe_key'})


def _decode(row: sqlite3.Row | None) -> dict | None:
    if row is None:
        return None
    item = dict(row)
    item['keywords'] = json.loads(item['keywords'] or '[]')
    item['reply_variants'] = json.loads(item['reply_variants'] or '[]')
    item['reply_rotation'] = json.loads(item['reply_rotation']) if item.get('reply_rotation') else None
    for key in ('reply_enabled', 'include_existing'):
        item[key] = bool(item[key])
    return item


def _encode(definition: dict) -> dict:
    values = {key: definition.get(key) for key in DEFINITION_COLUMNS}
    values['keywords'] = json.dumps(values['keywords'] or [], ensure_ascii=False)
    values['reply_variants'] = json.dumps(values['reply_variants'] or [], ensure_ascii=False)
    values['reply_enabled'] = int(bool(values['reply_enabled']))
    values['include_existing'] = int(bool(values['include_existing']))
    return values


class AutomationStore:
    def __init__(self, store: Store):
        self.store = store

    # --- definitions --------------------------------------------------------------------------
    def list(self) -> list[dict]:
        with self.store.connect() as con:
            return [_decode(row) for row in con.execute('SELECT * FROM automations ORDER BY created_at, id')]

    def get(self, automation_id: str) -> dict:
        with self.store.connect() as con:
            row = con.execute('SELECT * FROM automations WHERE id=?', (str(automation_id),)).fetchone()
        if row is None:
            raise ValueError('Automazione non trovata: forse è stata eliminata. Aggiorna l\'elenco.')
        return _decode(row)

    def find(self, automation_id: str) -> dict | None:
        try:
            return self.get(automation_id)
        except ValueError:
            return None

    def create(self, definition: dict, now_iso: str) -> dict:
        automation_id = uuid.uuid4().hex[:12]
        values = _encode(definition)
        with self.store.connect() as con:
            con.execute(
                f'INSERT INTO automations(id,{",".join(DEFINITION_COLUMNS)},status,created_at,updated_at) '
                f'VALUES(?,{",".join("?" * len(DEFINITION_COLUMNS))},?,?,?)',
                (automation_id, *(values[key] for key in DEFINITION_COLUMNS), 'draft', now_iso, now_iso))
        return self.get(automation_id)

    def update(self, automation_id: str, definition: dict, now_iso: str) -> dict:
        """Save new content. When what the owner confirmed at activation changes, the automation goes back to draft
        (to be confirmed again) and the comments still waiting are dropped: they matched the old text."""
        old = self.get(automation_id)
        values = _encode(definition)
        changed = definition_digest(old) != definition_digest(definition)
        reset = changed and old['status'] != 'draft'
        rotation = old['reply_rotation'] if old['reply_variants'] == definition['reply_variants'] else None
        with self.store.connect() as con:
            assignments = ','.join(f'{key}=?' for key in DEFINITION_COLUMNS)
            con.execute(f'UPDATE automations SET {assignments},reply_rotation=?,updated_at=? WHERE id=?',
                        (*(values[key] for key in DEFINITION_COLUMNS), json.dumps(rotation) if rotation else None,
                         now_iso, automation_id))
            if reset:
                con.execute("UPDATE automations SET status='draft',activated_digest=NULL,activated_at=NULL,scan_from=NULL "
                            'WHERE id=?', (automation_id,))
            if changed:
                self._drop_waiting(con, automation_id, 'AUTOMATION_EDITED', now_iso)
        return self.get(automation_id)

    @staticmethod
    def _drop_waiting(con, automation_id: str, reason: str, now_iso: str):
        con.execute("UPDATE automation_events SET state='skipped',reason=?,dedupe_key=NULL,"
                    "dm_state=CASE WHEN dm_state='pending' THEN 'skipped' ELSE dm_state END,"
                    "reply_state=CASE WHEN reply_state='pending' THEN 'skipped' ELSE reply_state END,updated_at=? "
                    "WHERE automation_id=? AND state='queued'", (reason, now_iso, automation_id))

    def activate(self, automation_id: str, digest: str, now_iso: str) -> dict:
        with self.store.connect() as con:
            con.execute("UPDATE automations SET status='active',activated_digest=?,activated_at=?,scan_from=NULL,"
                        'last_poll_error=NULL,updated_at=? WHERE id=?', (digest, now_iso, now_iso, automation_id))
        return self.get(automation_id)

    def set_status(self, automation_id: str, status: str, now_iso: str) -> dict:
        with self.store.connect() as con:
            con.execute('UPDATE automations SET status=?,updated_at=? WHERE id=?', (status, now_iso, automation_id))
        return self.get(automation_id)

    def resume(self, automation_id: str, now_iso: str) -> dict:
        """Running again after a pause. Comments written during the pause are not answered: reading restarts now."""
        with self.store.connect() as con:
            con.execute("UPDATE automations SET status='active',scan_from=?,updated_at=? WHERE id=?",
                        (now_iso, now_iso, automation_id))
        return self.get(automation_id)

    def restart_reading(self, now_iso: str):
        """The global pause ended: every running automation starts reading from now."""
        with self.store.connect() as con:
            con.execute("UPDATE automations SET scan_from=? WHERE status='active'", (now_iso,))

    def delete(self, automation_id: str):
        with self.store.connect() as con:
            con.execute('DELETE FROM automation_events WHERE automation_id=?', (automation_id,))
            con.execute('DELETE FROM automations WHERE id=?', (automation_id,))

    def others_on_media(self, media_id: str, exclude_id: str) -> list[dict]:
        """Automations (not drafts) already listening to this post: only one at a time may."""
        with self.store.connect() as con:
            return [_decode(row) for row in con.execute(
                "SELECT * FROM automations WHERE media_id=? AND id<>? AND status IN ('active','paused')", (media_id, exclude_id))]

    def record_poll(self, automation_id: str, *, polled_at: str, scan_from: str | None, error: str | None):
        with self.store.connect() as con:
            con.execute('UPDATE automations SET last_polled_at=?,scan_from=COALESCE(?,scan_from),last_poll_error=? WHERE id=?',
                        (polled_at, scan_from, error, automation_id))

    def set_rotation(self, automation_id: str, state: dict):
        with self.store.connect() as con:
            con.execute('UPDATE automations SET reply_rotation=? WHERE id=?', (json.dumps(state), automation_id))

    def mark_first_dm(self, automation_id: str, at: str) -> bool:
        """True the first time only: the runner tells the owner when an automation answers for the first time."""
        with self.store.connect() as con:
            changed = con.execute('UPDATE automations SET first_dm_at=? WHERE id=? AND first_dm_at IS NULL',
                                  (at, automation_id)).rowcount
        return bool(changed)

    # --- the comments an automation answered -----------------------------------------------------
    def record_comment(self, automation: dict, comment: dict, *, state: str, now_iso: str, user_key: str | None = None,
                       claim: str | None = None, reason: str | None = None, detail: str | None = None,
                       keyword: str | None = None, reply_wanted: bool = False) -> str:
        """Remember a comment that matched. Returns 'known' (seen before), 'new', or 'duplicate' (the same person
        was already answered by this automation: recorded as skipped, nothing will be sent)."""
        def insert(con, chosen_state, chosen_claim, chosen_reason, chosen_detail):
            skipped = chosen_state == 'skipped'
            con.execute(
                'INSERT INTO automation_events(automation_id,comment_id,media_id,user_key,dedupe_key,username,comment_text,'
                'comment_at,matched_keyword,state,reason,detail,dm_state,reply_state,created_at,updated_at) '
                'VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
                (automation['id'], comment['id'], automation['media_id'], user_key, chosen_claim, comment.get('username'),
                 (comment.get('text') or '')[:600], comment.get('timestamp'), keyword, chosen_state, chosen_reason,
                 chosen_detail, 'skipped' if skipped else 'pending',
                 'skipped' if skipped and reply_wanted else ('pending' if reply_wanted else 'none'), now_iso, now_iso))

        with self.store.connect() as con:
            def known() -> bool:
                return con.execute('SELECT 1 FROM automation_events WHERE automation_id=? AND comment_id=?',
                                   (automation['id'], comment['id'])).fetchone() is not None
            if known():
                return 'known'
            try:
                insert(con, state, claim if state != 'skipped' else None, reason, detail)
                return 'new'
            except sqlite3.IntegrityError:
                if known():                      # another run recorded this very comment a moment ago
                    return 'known'
                insert(con, 'skipped', None, 'DUPLICATE_USER', None)
                return 'duplicate'

    def open_events(self, now_iso: str, limit: int) -> list[dict]:
        with self.store.connect() as con:
            return [dict(row) for row in con.execute(
                "SELECT * FROM automation_events WHERE state='queued' AND (next_attempt_at IS NULL OR next_attempt_at<=?) "
                'ORDER BY COALESCE(comment_at,created_at), id LIMIT ?', (now_iso, int(limit)))]

    def event(self, event_id: int) -> dict:
        with self.store.connect() as con:
            row = con.execute('SELECT * FROM automation_events WHERE id=?', (int(event_id),)).fetchone()
        if row is None:
            raise ValueError('Voce di storico non trovata')
        return dict(row)

    def update_event(self, event_id: int, now_iso: str, **fields):
        unknown = set(fields) - EVENT_COLUMNS
        if unknown:
            raise ValueError(f'Campi non modificabili: {sorted(unknown)}')
        if not fields:
            return
        assignments = ','.join(f'{key}=?' for key in fields)
        with self.store.connect() as con:
            con.execute(f'UPDATE automation_events SET {assignments},updated_at=? WHERE id=?',
                        (*fields.values(), now_iso, int(event_id)))

    def events_for(self, automation_id: str, limit: int = 100, state: str | None = None) -> list[dict]:
        where, args = 'automation_id=?', [automation_id]
        if state:
            where += ' AND state=?'
            args.append(state)
        with self.store.connect() as con:
            return [dict(row) for row in con.execute(
                f'SELECT * FROM automation_events WHERE {where} ORDER BY id DESC LIMIT ?', (*args, int(limit)))]

    def counts(self) -> dict[str, dict]:
        """Per automation: how many comments in each state, DMs sent, public replies sent and the last answer."""
        out: dict[str, dict] = {}
        with self.store.connect() as con:
            for row in con.execute('SELECT automation_id,state,COUNT(*) n FROM automation_events GROUP BY automation_id,state'):
                out.setdefault(row['automation_id'], {})[row['state']] = row['n']
            for row in con.execute('SELECT automation_id,'
                                   "SUM(dm_state='sent') dms,SUM(reply_state='sent') replies,MAX(dm_at) last_dm "
                                   'FROM automation_events GROUP BY automation_id'):
                entry = out.setdefault(row['automation_id'], {})
                entry['dm_sent'] = row['dms'] or 0
                entry['reply_sent'] = row['replies'] or 0
                entry['last_dm_at'] = row['last_dm']
        return out

    def dm_attempts_since(self, cutoff_iso: str) -> int:
        """Messages sent (or possibly sent) since this moment: what Meta's hourly limit counts."""
        with self.store.connect() as con:
            return con.execute("SELECT COUNT(*) FROM automation_events WHERE dm_state IN ('sending','sent','uncertain') "
                               'AND dm_at>=?', (cutoff_iso,)).fetchone()[0]

    def recover_interrupted(self, cutoff_iso: str, now_iso: str) -> int:
        """A send that began but never reported back (the program was stopped, the PC shut down): nobody knows
        whether Meta delivered it, so it is marked uncertain and never repeated by itself."""
        with self.store.connect() as con:
            return con.execute(
                "UPDATE automation_events SET state='uncertain',reason='INTERRUPTED',"
                "dm_state=CASE WHEN dm_state='sending' THEN 'uncertain' ELSE dm_state END,"
                "reply_state=CASE WHEN reply_state='sending' THEN 'uncertain' ELSE reply_state END,updated_at=? "
                "WHERE state='sending' AND updated_at<?", (now_iso, cutoff_iso)).rowcount

    def drop_waiting_for(self, automation_id: str, reason: str, now_iso: str):
        with self.store.connect() as con:
            self._drop_waiting(con, automation_id, reason, now_iso)

    def forget_personal_data(self, cutoff_iso: str) -> int:
        """Names, comment texts and message texts older than the cutoff are blanked; the rows stay (and with them the
        guarantee that somebody already answered is not answered again)."""
        with self.store.connect() as con:
            return con.execute(
                'UPDATE automation_events SET username=NULL,comment_text=NULL,dm_text=NULL,reply_text=NULL '
                'WHERE created_at<? AND (username IS NOT NULL OR comment_text IS NOT NULL OR dm_text IS NOT NULL '
                'OR reply_text IS NOT NULL)', (cutoff_iso,)).rowcount

    # --- the cloud ----------------------------------------------------------------------------------
    def history_for_cloud(self, automation_id: str) -> list[dict]:
        """Who this automation already dealt with, without names or texts."""
        with self.store.connect() as con:
            return [dict(row) for row in con.execute(
                'SELECT automation_id,comment_id,media_id,user_key,dedupe_key,created_at FROM automation_events '
                'WHERE automation_id=? ORDER BY id', (automation_id,))]

    def mirror_event(self, row: dict) -> str | None | dict:
        """Copy one line of the cloud's history here. Returns what is news for the owner, if anything."""
        automation_id, comment_id = str(row['automation_id']), str(row['comment_id'])
        columns = ('media_id', 'user_key', 'dedupe_key', 'username', 'comment_text', 'comment_at', 'matched_keyword',
                   'state', 'reason', 'detail', 'dm_state', 'dm_text', 'dm_message_id', 'dm_at', 'reply_state',
                   'reply_text', 'reply_comment_id', 'reply_at', 'attempts', 'next_attempt_at', 'created_at', 'updated_at')
        with self.store.connect() as con:
            if con.execute('SELECT 1 FROM automations WHERE id=?', (automation_id,)).fetchone() is None:
                return None                      # deleted here: its history goes with it
            old = con.execute('SELECT id,state,dm_state FROM automation_events WHERE automation_id=? AND comment_id=?',
                              (automation_id, comment_id)).fetchone()
            values = {key: row.get(key) for key in columns}
            if row.get('seq') == 0:              # history the PC itself sent: nothing newer to learn
                return None
            if values['dedupe_key'] is not None:
                con.execute('UPDATE automation_events SET dedupe_key=NULL WHERE automation_id=? AND dedupe_key=? AND comment_id<>?',
                            (automation_id, values['dedupe_key'], comment_id))
            if old is None:
                con.execute(f'INSERT INTO automation_events(automation_id,comment_id,{",".join(columns)}) '
                            f'VALUES(?,?,{",".join("?" * len(columns))})',
                            (automation_id, comment_id, *(values[key] for key in columns)))
            else:
                con.execute(f'UPDATE automation_events SET {",".join(key + "=?" for key in columns)} WHERE id=?',
                            (*(values[key] for key in columns), old['id']))
        if values['state'] == 'uncertain' and (old is None or old['state'] != 'uncertain'):
            return {'kind': 'uncertain'}
        if values['dm_state'] == 'sent' and (old is None or old['dm_state'] != 'sent'):
            return {'kind': 'sent', 'username': values['username'], 'at': values['dm_at']}
        return None

    def mirror_poll(self, automation_id: str, polled_at: str | None, error: str | None):
        with self.store.connect() as con:
            con.execute('UPDATE automations SET last_polled_at=COALESCE(?,last_polled_at),last_poll_error=? WHERE id=?',
                        (polled_at, error, automation_id))

    # --- the latest posts of the account ----------------------------------------------------------
    def media_replace(self, items: list[dict], seen_at: str):
        with self.store.connect() as con:
            con.execute('DELETE FROM automation_media')
            con.executemany(
                'INSERT OR REPLACE INTO automation_media(media_id,caption,media_type,product_type,posted_at,permalink,'
                'comments_count,seen_at) VALUES(?,?,?,?,?,?,?,?)',
                [(item['id'], (item.get('caption') or '')[:300], item.get('media_type'), item.get('product_type'),
                  item.get('timestamp'), item.get('permalink'), item.get('comments_count'), seen_at) for item in items])

    def media_list(self) -> list[dict]:
        with self.store.connect() as con:
            return [dict(row) for row in con.execute('SELECT * FROM automation_media ORDER BY posted_at DESC')]

    # --- small state of the engine -----------------------------------------------------------------
    def state_get(self, key: str, default=None):
        with self.store.connect() as con:
            row = con.execute('SELECT v FROM automation_state WHERE k=?', (key,)).fetchone()
        if row is None:
            return default
        try:
            return json.loads(row['v'])
        except ValueError:
            return default

    def state_set(self, key: str, value):
        with self.store.connect() as con:
            if value is None:
                con.execute('DELETE FROM automation_state WHERE k=?', (key,))
            else:
                con.execute('INSERT OR REPLACE INTO automation_state(k,v) VALUES(?,?)', (key, json.dumps(value)))
