"""The automations screen of the app (v0.6.0): what the owner writes, sees and confirms.

Like the rest of the bridge this never talks to Instagram: it edits definitions and reads what the runner (the Windows
scheduled task) recorded. The owner's go-ahead is typed in the app (``ATTIVO <code>``) and bound to the exact content they
were looking at (``seen_digest``): nothing here activates an automation without both, and nothing but the app asks.
"""
from __future__ import annotations

from datetime import datetime

from .automation_runner import MAX_PER_HOUR_LIMIT, engine_view
from .cloud import MAX_AUTOMATIONS, CloudError, CloudLink
from .automations import (
    COMMENT_ECHO_MAX, DEDUPE_MODES, DM_MAX_BYTES, DM_PLACEHOLDERS, KEYWORDS_MAX, KEYWORD_MAX, MATCH_MODES, NAME_MAX,
    REASONS, REPLY_MAX_CHARS, REPLY_PLACEHOLDERS, VARIANTS_MAX, activation_phrase, definition_digest, display_status,
    dm_bytes, match_comment, parse_instagram_time, render_dm, render_reply, validate_definition,
)

EVENTS_SHOWN = 150
MEDIA_SHOWN = 60
SAMPLE_USER = 'mario.rossi'


def first_line(text: str, limit: int = 70) -> str:
    return (text or '').strip().split('\n', 1)[0][:limit]


class AutomationsMixin:
    """Methods of the bridge that belong to the automations. ``self.service`` and ``self._now()`` come from Bridge."""

    # --- views -------------------------------------------------------------------------------------
    def _local_input(self, utc_iso: str | None) -> str:
        """A stored UTC instant as the "YYYY-MM-DDTHH:MM" local time the date inputs of the app use."""
        stamp = parse_instagram_time(utc_iso)
        return stamp.astimezone(self.service.tz).strftime('%Y-%m-%dT%H:%M') if stamp else ''

    def _automation_view(self, item: dict, counts: dict, now: datetime) -> dict:
        _, problems, warnings = validate_definition(item, self.service.tz)
        status = display_status(item, now)
        tally = counts.get(item['id'], {})
        return {
            'id': item['id'], 'name': item['name'], 'media_id': item['media_id'], 'media_label': item['media_label'] or '',
            'media_permalink': item['media_permalink'] or '', 'match_mode': item['match_mode'], 'keywords': item['keywords'],
            'dm_text': item['dm_text'], 'destination_url': item['destination_url'] or '',
            'destination_title': item['destination_title'] or '', 'reply_enabled': item['reply_enabled'],
            'reply_variants': item['reply_variants'], 'dedupe_mode': item['dedupe_mode'],
            'starts_local': self._local_input(item['starts_at']), 'ends_local': self._local_input(item['ends_at']),
            'include_existing': item['include_existing'],
            'status': status, 'digest': definition_digest(item), 'phrase': activation_phrase(item['id']),
            'activated_at': item['activated_at'], 'last_polled_at': item['last_polled_at'],
            'last_poll_error': item['last_poll_error'], 'created_at': item['created_at'],
            'counts': {'queued': tally.get('queued', 0) + tally.get('sending', 0), 'done': tally.get('done', 0),
                       'failed': tally.get('failed', 0), 'uncertain': tally.get('uncertain', 0),
                       'skipped': tally.get('skipped', 0), 'dm_sent': tally.get('dm_sent', 0),
                       'reply_sent': tally.get('reply_sent', 0), 'last_dm_at': tally.get('last_dm_at')},
            'problems': problems, 'warnings': warnings,
            'can_activate': item['status'] == 'draft' and not problems,
            'can_pause': status in ('active', 'scheduled'), 'can_resume': item['status'] == 'paused' and status == 'paused',
            'can_delete': status in ('draft', 'paused', 'ended'),
        }

    def _event_view(self, row: dict) -> dict:
        done_dm = row['dm_state'] == 'sent'
        retry_message = row['state'] in ('failed', 'uncertain') and row['dm_state'] in ('failed', 'uncertain')
        retry_reply = done_dm and row['reply_state'] in ('failed', 'uncertain')
        return {
            'id': row['id'], 'comment_id': row['comment_id'], 'username': row['username'],
            'comment_text': row['comment_text'], 'comment_at': row['comment_at'], 'keyword': row['matched_keyword'],
            'state': row['state'], 'reason': row['reason'], 'reason_text': REASONS.get(row['reason']) if row['reason'] else None,
            'detail': row['detail'], 'dm_state': row['dm_state'], 'dm_text': row['dm_text'], 'dm_at': row['dm_at'],
            'reply_state': row['reply_state'], 'reply_text': row['reply_text'], 'reply_at': row['reply_at'],
            'attempts': row['attempts'], 'next_attempt_at': row['next_attempt_at'], 'created_at': row['created_at'],
            'can_retry': retry_message or retry_reply,
            'can_dismiss': row['state'] in ('failed', 'uncertain'),
        }

    def _automation_media(self) -> list[dict]:
        """The posts an automation can listen to: the ones this program published and the account's latest posts as the
        runner last read them. A post known to both is shown once, under the title given here."""
        service, store = self.service, self.service.store
        options: dict[str, dict] = {}
        for row in service.automations.media_list():
            options[row['media_id']] = {
                'media_id': row['media_id'], 'label': first_line(row['caption']) or 'Post senza testo',
                'posted_at': row['posted_at'], 'permalink': row['permalink'] or '',
                'kind': 'reel' if row['product_type'] == 'REELS' else 'post', 'comments': row['comments_count'],
                'source': 'instagram'}
        titles = store.tags_for(('title',))
        for row in reversed(service.measurable_posts()[-MEDIA_SHOWN:]):
            label = titles.get(row['id'], {}).get('title')
            if not label:
                try:
                    label = first_line(store.get(row['id'])['manifest']['caption'])
                except Exception:           # a damaged draft file never breaks the screen
                    label = ''
            known = options.get(row['media_id'])
            if known:
                known['label'] = label or known['label']
                known['source'] = 'both'
            else:
                options[row['media_id']] = {'media_id': row['media_id'], 'label': label or 'Carosello pubblicato',
                                            'posted_at': row['published_at'], 'permalink': '', 'kind': 'post',
                                            'comments': None, 'source': 'repertica'}
        return sorted(options.values(), key=lambda option: option['posted_at'] or '', reverse=True)[:MEDIA_SHOWN]

    # --- reading ---------------------------------------------------------------------------------
    def do_automations(self) -> dict:
        """The whole automations screen from one call: the list, the engine, the posts to pick, the choices."""
        service, now = self.service, self._now()
        counts = service.automations.counts()
        return {
            'items': [self._automation_view(item, counts, now) for item in service.automations.list()],
            'engine': engine_view(service, now),
            'media': self._automation_media(),
            'account': service.settings.expected_username or None,
            'timezone': service.settings.timezone,
            'modes': [{'value': key, 'label': label} for key, label in MATCH_MODES.items()],
            'dedupe_modes': [{'value': key, 'label': label} for key, label in DEDUPE_MODES.items()],
            'placeholders': {'dm': list(DM_PLACEHOLDERS), 'reply': list(REPLY_PLACEHOLDERS)},
            'limits': {'name': NAME_MAX, 'keyword': KEYWORD_MAX, 'keywords': KEYWORDS_MAX, 'dm_bytes': DM_MAX_BYTES,
                       'reply_chars': REPLY_MAX_CHARS, 'variants': VARIANTS_MAX, 'echo': COMMENT_ECHO_MAX,
                       'max_per_hour': MAX_PER_HOUR_LIMIT},
        }

    def do_automation(self, automation_id: str) -> dict:
        """One automation with its history (the newest comments it handled first)."""
        service, now = self.service, self._now()
        item = service.automations.get(automation_id)
        return {'item': self._automation_view(item, service.automations.counts(), now),
                'events': [self._event_view(row) for row in service.automations.events_for(automation_id, EVENTS_SHOWN)]}

    # --- writing -----------------------------------------------------------------------------------
    def do_automation_save(self, data: dict, automation_id: str | None = None) -> dict:
        """Create or change an automation (always as a draft: only ``automation_activate`` makes one run)."""
        service, now = self.service, self._now()
        if not isinstance(data, dict):
            raise ValueError('Dati non validi')
        clean, problems, warnings = validate_definition(data, service.tz)
        if problems:
            raise ValueError(' '.join(problems))
        now_iso = now.replace(microsecond=0).isoformat()
        deactivated = False
        if automation_id:
            before = service.automations.get(automation_id)
            item = service.automations.update(automation_id, clean, now_iso)
            deactivated = before['status'] in ('active', 'paused') and item['status'] == 'draft'
        else:
            item = service.automations.create(clean, now_iso)
        if deactivated:
            service.push_automations()
        return {'item': self._automation_view(item, service.automations.counts(), now), 'warnings': warnings,
                'deactivated': deactivated}

    def do_automation_simulate(self, data: dict, comment: str = '', username: str = '') -> dict:
        """What this automation would do with a comment, without touching Instagram or saving anything."""
        service, now = self.service, self._now()
        if not isinstance(data, dict):
            raise ValueError('Dati non validi')
        clean, problems, warnings = validate_definition(data, service.tz)
        text = (comment or '').strip() or (clean['keywords'][0] if clean['keywords'] else 'info')
        who = ' '.join((username or '').split())[:30] or SAMPLE_USER
        verdict = match_comment(text, clean['keywords'], clean['match_mode'])
        result = {'problems': problems, 'warnings': warnings, 'comment': text, 'username': who,
                  'match': {'matched': verdict['matched'], 'keyword': verdict['keyword'],
                            'matched_keywords': verdict['matched_keywords'], 'missing_keywords': verdict['missing_keywords'],
                            'normalized': verdict['normalized_comment']},
                  'dm': None, 'replies': []}
        local = now.astimezone(service.tz)
        sample = {'id': '0', 'username': who, 'text': text}
        if clean['dm_text']:
            rendered = render_dm(clean, sample, local)
            result['dm'] = ({'text': rendered['text'], 'bytes': dm_bytes(rendered['text'])} if 'text' in rendered
                            else {'problem': rendered['detail']})
        if clean['reply_enabled']:
            result['replies'] = [render_reply(clean, variant, sample, local) for variant in clean['reply_variants']]
        return result

    def do_automation_activate(self, automation_id: str, phrase: str, seen_digest: str) -> dict:
        """Start an automation, after the owner typed ``ATTIVO <code>`` for exactly the content they were looking at."""
        service, now = self.service, self._now()
        item = service.automations.get(automation_id)
        if item['status'] != 'draft':
            raise ValueError('Questa automazione non è in bozza: se è in pausa, riprendila; se è già attiva non serve altro.')
        expected = activation_phrase(automation_id)
        if not isinstance(phrase, str) or phrase.strip() != expected:
            raise ValueError(f'Per attivare scrivi esattamente: {expected}')
        digest = definition_digest(item)
        if not seen_digest or digest != seen_digest:
            raise ValueError("L'automazione è cambiata mentre la guardavi: riaprila e controllala di nuovo prima di attivare")
        _, problems, _ = validate_definition(item, service.tz)
        if problems:
            raise ValueError('Non si può attivare: ' + ' '.join(problems))
        ends = parse_instagram_time(item['ends_at'])
        if ends and ends <= now:
            raise ValueError('La data di fine è già passata: cambiala prima di attivare.')
        if not service.settings.meta_ready():
            raise ValueError('Instagram non è collegato: collega prima l\'account (Impostazioni), poi attiva.')
        others = service.automations.others_on_media(item['media_id'], automation_id)
        if others:
            raise ValueError(f'Su questo post lavora già «{others[0]["name"]}»: ne può funzionare una sola. '
                             'Mettila in pausa o eliminala, poi attiva questa.')
        if service.cloud_enabled() and len([a for a in service.automations.list() if a['status'] != 'draft']) >= MAX_AUTOMATIONS:
            raise ValueError(f'Nel cloud ci stanno al massimo {MAX_AUTOMATIONS} automazioni attive o in pausa: eliminane una.')
        item = service.automations.activate(automation_id, digest, now.replace(microsecond=0).isoformat())
        service.push_automations()
        return {'item': self._automation_view(item, service.automations.counts(), now)}

    def do_automation_pause(self, automation_id: str) -> dict:
        service, now = self.service, self._now()
        item = service.automations.get(automation_id)
        if item['status'] != 'active':
            raise ValueError('Solo un\'automazione attiva si può mettere in pausa.')
        item = service.automations.set_status(automation_id, 'paused', now.replace(microsecond=0).isoformat())
        service.push_automations()
        return {'item': self._automation_view(item, service.automations.counts(), now)}

    def do_automation_resume(self, automation_id: str) -> dict:
        """Running again after a pause. Comments written during the pause stay unanswered; the ones waiting go out."""
        service, now = self.service, self._now()
        item = service.automations.get(automation_id)
        if item['status'] != 'paused':
            raise ValueError('Questa automazione non è in pausa.')
        if item['activated_digest'] != definition_digest(item):
            raise ValueError('Il contenuto non è più quello che avevi confermato: attivala di nuovo.')
        item = service.automations.resume(automation_id, now.replace(microsecond=0).isoformat())
        service.push_automations()
        return {'item': self._automation_view(item, service.automations.counts(), now)}

    def do_automation_delete(self, automation_id: str) -> dict:
        service, now = self.service, self._now()
        item = service.automations.get(automation_id)
        if display_status(item, now) in ('active', 'scheduled'):
            raise ValueError('Mettila prima in pausa: un\'automazione che sta lavorando non si elimina.')
        service.automations.delete(automation_id)
        service.push_automations()
        return {'deleted': automation_id}

    def do_automation_event(self, event_id: int, action: str) -> dict:
        """The owner's decision about a message that did not go through: try again, or put it aside.

        Trying again only queues it: the runner sends, at its next pass. A message whose outcome is unknown is not
        repeated by itself: it is repeated only here, when the owner asks (the app asks them to check Instagram first).
        """
        service, now = self.service, self._now()
        stamp = now.replace(microsecond=0).isoformat()
        row = service.automations.event(event_id)
        if service.cloud_enabled():
            view = self._event_view(row)
            if (action == 'retry' and not view['can_retry']) or (action == 'dismiss' and not view['can_dismiss']):
                raise ValueError('Questa voce non si può riprovare.' if action == 'retry' else 'Questa voce non ha bisogno di nulla.')
            if action not in ('retry', 'dismiss'):
                raise ValueError('Azione sconosciuta')
            try:                                 # the cloud holds the queue: the decision is taken there
                CloudLink(service).sync_automations(actions=[
                    {'automation_id': row['automation_id'], 'comment_id': row['comment_id'], 'action': action}])
            except CloudError as exc:
                raise ValueError(f'Il cloud non risponde: non è cambiato nulla. {exc}') from exc
        elif action == 'retry':
            if row['state'] in ('failed', 'uncertain') and row['dm_state'] in ('failed', 'uncertain'):
                service.automations.update_event(row['id'], stamp, state='queued', dm_state='pending', reason=None, detail=None,
                                                 attempts=0, next_attempt_at=None)
            elif row['dm_state'] == 'sent' and row['reply_state'] in ('failed', 'uncertain'):
                service.automations.update_event(row['id'], stamp, state='queued', reply_state='pending', reason=None,
                                                 detail=None, attempts=0, next_attempt_at=None)
            else:
                raise ValueError('Questa voce non si può riprovare.')
        elif action == 'dismiss':
            if row['state'] not in ('failed', 'uncertain'):
                raise ValueError('Questa voce non ha bisogno di nulla.')
            service.automations.update_event(row['id'], stamp, state='done' if row['dm_state'] == 'sent' else 'skipped',
                                             reason='DISMISSED', next_attempt_at=None)
        else:
            raise ValueError('Azione sconosciuta')
        return {'event': self._event_view(service.automations.event(event_id))}

    def do_automation_engine(self, paused: bool | None = None, max_per_hour: int | None = None,
                             clear_alert: bool = False, refresh_media: bool = False) -> dict:
        """The switches that belong to all the automations: a global pause, the hourly limit, the picker's post list."""
        service, now = self.service, self._now()
        store = service.automations
        stamp = now.replace(microsecond=0).isoformat()
        if paused is not None:
            was_paused = bool(store.state_get('paused', False))
            store.state_set('paused', bool(paused))
            if was_paused and not paused:
                store.restart_reading(stamp)         # what was written while paused is not answered afterwards
        if max_per_hour is not None:
            if isinstance(max_per_hour, bool) or not isinstance(max_per_hour, int) or not 1 <= max_per_hour <= MAX_PER_HOUR_LIMIT:
                raise ValueError(f'Il limite orario va da 1 a {MAX_PER_HOUR_LIMIT} messaggi.')
            store.state_set('max_per_hour', max_per_hour)
        if clear_alert:
            store.state_set('blocked', None)
            store.state_set('throttled', None)
        if refresh_media:
            store.state_set('catalog_requested', True)
        if paused is not None or max_per_hour is not None or clear_alert:
            service.push_automations(clear_alert=bool(clear_alert))
        return {'engine': engine_view(service, now)}
