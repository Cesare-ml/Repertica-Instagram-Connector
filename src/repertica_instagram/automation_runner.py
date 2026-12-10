"""The unattended side of the automations: read the new comments, answer the ones that match.

It runs inside ``run-due`` (the Windows scheduled task, every 5 minutes) after the posts, so a slow or failing
automation can never keep a post from going out. The rules it keeps:

- nothing is answered unless the owner activated that automation by typing the confirmation in the app;
- a comment is answered at most once (one row per comment, one claim per person): see automation_store.py;
- the message is marked "sending" BEFORE it is sent. A send whose outcome is unknown (the connection dropped while
  waiting, the PC was switched off) is ``uncertain`` and is never repeated by itself;
- the private message goes first; the public reply only follows a message that was delivered;
- Meta asking to slow down, a refused token or a lost connection stop the run and keep the queue as it is;
- three identical refusals in a row stop the run too: something is wrong, and more attempts would only repeat it.
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

from .automations import (
    MAX_ATTEMPTS, RATE_PAUSE_MINUTES, REASONS, REPLY_WINDOW, REPLY_WINDOW_MARGIN, RETRY_DELAYS_MINUTES, SCAN_OVERLAP,
    classify_failure, display_status, match_comment, next_variant, parse_instagram_time, render_dm, render_reply,
    user_key, window_of,
)
from .meta import MetaError, MetaNetworkError

RUN_BUDGET_SECONDS = 100        # the task runs every 5 minutes: never keep it busy much longer than this
MAX_PAGES = 6                   # 6 pages of 50 comments per post and run
MAX_SENDS_PER_RUN = 40
DEFAULT_MAX_PER_HOUR = 100      # Meta allows 750 an hour; the owner can raise or lower this in the app
MAX_PER_HOUR_LIMIT = 750
SEND_GAP_SECONDS = 2.0          # a short pause after each write to Meta: never a burst
STUCK_MINUTES = 10              # a send that began this long ago and never reported back
BLOCK_MINUTES = 10              # after a refused token the runner looks again only this much later
NOTICE_EVERY = timedelta(hours=6)
CATALOG_EVERY = timedelta(hours=1)
PERSONAL_DATA_DAYS = 90         # names and texts of the comments are kept this long (the answered-once guarantee stays)
BREAKER = 3                     # identical refusals in a row that stop the run


@dataclass
class Run:
    now: datetime
    deadline: float
    cap_left: int
    polled: int = 0
    new: int = 0
    sent: int = 0
    replied: int = 0
    failed: int = 0
    uncertain: int = 0
    skipped: int = 0
    sends: int = 0
    stopped: str | None = None
    refusals: list = field(default_factory=list)

    def stop(self, reason: str):
        self.stopped = self.stopped or reason

    def summary(self) -> dict:
        data = {key: getattr(self, key) for key in ('polled', 'new', 'sent', 'replied', 'failed', 'uncertain', 'skipped')}
        data['at'] = self.now.isoformat()
        data['stopped'] = self.stopped
        return data


class AutomationRunner:
    def __init__(self, service, *, rng=None, sleep=time.sleep, monotonic=time.monotonic):
        self.service = service
        self.store = service.automations
        self.rng = rng
        self.sleep = sleep
        self.monotonic = monotonic

    # --- one run -------------------------------------------------------------------------------
    def run(self, now: datetime, budget_seconds: float = RUN_BUDGET_SECONDS) -> dict | None:
        """One pass. None when there is nothing to do at all (no automation was ever made: the common case)."""
        service, store = self.service, self.store
        now = now.astimezone(timezone.utc).replace(microsecond=0)
        now_iso = now.isoformat()
        store.recover_interrupted((now - timedelta(minutes=STUCK_MINUTES)).isoformat(), now_iso)
        automations = store.list()
        requested = bool(store.state_get('catalog_requested', False))
        if (not automations and not requested) or not service.settings.meta_ready():
            return None
        blocked = store.state_get('blocked')
        if blocked and (parse_instagram_time(blocked.get('until')) or now) > now:
            return {'at': now_iso, 'stopped': 'blocked'}
        throttled = store.state_get('throttled')
        if throttled and (parse_instagram_time(throttled.get('until')) or now) > now:
            return {'at': now_iso, 'stopped': 'rate_limited'}      # Meta asked to slow down: the whole account waits
        cap = int(store.state_get('max_per_hour', DEFAULT_MAX_PER_HOUR))
        used = store.dm_attempts_since((now - timedelta(hours=1)).isoformat())
        run = Run(now=now, deadline=self.monotonic() + budget_seconds, cap_left=max(0, cap - used))
        meta = service.meta_factory(service.settings)
        try:
            self._catalog(meta, automations, requested, run)
            if not run.stopped and store.state_get('paused', False):
                run.stop('paused')
            if not run.stopped:
                self._poll_all(meta, automations, run)
            if not run.stopped or run.stopped == 'budget':
                self._answer(meta, run)
            self._maintenance(run)
        finally:
            store.state_set('last_run', run.summary())
        return run.summary()

    # --- with the cloud connected --------------------------------------------------------------
    def refresh_catalog(self, now: datetime):
        """The cloud answers the comments; the PC still reads the list of posts the app offers."""
        automations = self.store.list()
        requested = bool(self.store.state_get('catalog_requested', False))
        if (automations or requested) and self.service.settings.meta_ready():
            run = Run(now=now, deadline=self.monotonic() + RUN_BUDGET_SECONDS, cap_left=0)
            self._catalog(self.service.meta_factory(self.service.settings), automations, requested, run)

    def tell_news(self, outcome: dict, now: datetime):
        """The cloud cannot show a notification: the PC does it when it hears what happened."""
        for change in outcome.get('new') or []:
            if change['kind'] == 'uncertain':
                self._notice('uncertain', 'Repertica Instagram: serve la tua attenzione',
                             'Un messaggio automatico potrebbe non essere partito: apri Automazioni e controlla lo storico.', now)
            elif change['kind'] == 'sent' and self.store.mark_first_dm(change['automation_id'], change['at'] or now.isoformat()):
                automation = self.store.find(change['automation_id'])
                self.service._tell('Repertica Instagram',
                                   f'Automazione «{automation["name"]}»: la prima risposta è partita (@{change["username"] or "?"}).')
        if outcome.get('blocked'):
            self._notice('token', 'Repertica Instagram: serve la tua attenzione',
                         'Meta non accetta il token del cloud: le risposte automatiche sono ferme. '
                         'Dopo aver rinnovato il token, ripeti l\'attivazione del cloud.', now)

    # --- the picker's list of posts --------------------------------------------------------------
    def _catalog(self, meta, automations: list[dict], requested: bool, run: Run):
        store = self.store
        last = parse_instagram_time(store.state_get('catalog_at'))
        if not requested and not (automations and (last is None or run.now - last >= CATALOG_EVERY)):
            return
        try:
            items = meta.media_catalog(30)
        except MetaNetworkError:
            run.stop('offline')
            return
        except MetaError as exc:
            store.state_set('catalog_error', str(exc)[:300])
            store.state_set('catalog_requested', None)
            if classify_failure(exc)['kind'] == 'token':
                self._blocked(run, str(exc))
            return
        store.media_replace(items, run.now.isoformat())
        store.state_set('catalog_at', run.now.isoformat())
        store.state_set('catalog_error', None)
        store.state_set('catalog_requested', None)

    # --- reading the comments ----------------------------------------------------------------------
    def _poll_all(self, meta, automations: list[dict], run: Run):
        for automation in automations:
            if run.stopped:
                return
            if display_status(automation, run.now) != 'active':
                continue
            if self.monotonic() >= run.deadline:
                run.stop('budget')
                return
            self._poll(meta, automation, run)

    def _poll(self, meta, automation: dict, run: Run):
        now, store = run.now, self.store
        floor, ceiling = window_of(automation, now)
        scan_from = parse_instagram_time(automation.get('scan_from'))
        start = max(floor, scan_from) if scan_from else floor
        pages, after, truncated = 0, None, False
        try:
            while True:
                page = meta.list_comments(automation['media_id'], limit=50, after=after)
                pages += 1
                reached_start = False
                for comment in page['data']:
                    stamp = parse_instagram_time(comment.get('timestamp'))
                    if stamp is not None and stamp < start:
                        reached_start = True
                        continue
                    if stamp is not None and ceiling and stamp > ceiling:
                        continue
                    self._consider(automation, comment, stamp or now, run)
                if reached_start or not page['next']:
                    break
                if pages >= MAX_PAGES or self.monotonic() >= run.deadline:
                    truncated = True
                    break
                after = page['next']
        except MetaNetworkError:
            run.stop('offline')                      # reading again later is harmless: nothing to record
            return
        except ValueError as exc:                    # a post id Meta can never accept: this automation only
            store.record_poll(automation['id'], polled_at=now.isoformat(), scan_from=None, error=str(exc)[:300])
            return
        except MetaError as exc:
            kind = classify_failure(exc)['kind']
            store.record_poll(automation['id'], polled_at=now.isoformat(), scan_from=None, error=str(exc)[:300])
            if kind == 'token':
                self._blocked(run, str(exc))
            elif kind == 'rate':
                self._throttled(run, str(exc))
            else:
                self._notice(f'poll:{automation["id"]}', 'Repertica Instagram: serve la tua attenzione',
                             f'Automazione «{automation["name"]}»: Meta non lascia leggere i commenti ({str(exc)[:120]}).', run.now)
            return
        run.polled += 1
        if truncated:
            error = f'Più di {MAX_PAGES * 50} commenti da leggere: ho guardato i più recenti.'
        else:
            error = None
        store.record_poll(automation['id'], polled_at=now.isoformat(),
                          scan_from=None if truncated else (now - SCAN_OVERLAP).isoformat(), error=error)

    def _consider(self, automation: dict, comment: dict, stamp: datetime, run: Run):
        """A comment from the list: does it match, and may it be answered? Only matching comments leave a trace."""
        verdict = match_comment(comment.get('text') or '', automation['keywords'], automation['match_mode'])
        if not verdict['matched']:
            return
        settings = self.service.settings
        username = (comment.get('username') or '').strip().lower()
        own = (comment.get('user_id') and str(comment['user_id']) == str(settings.ig_user_id)) \
            or (username and settings.expected_username and username == settings.expected_username.strip().lower())
        key = user_key(comment)
        record = {**comment, 'timestamp': stamp.isoformat()}
        common = dict(user_key=key, keyword=verdict['keyword'], reply_wanted=automation['reply_enabled'],
                      now_iso=run.now.isoformat())
        if own:
            outcome = self.store.record_comment(automation, record, state='skipped', reason='SELF_COMMENT', **common)
        elif run.now - stamp > REPLY_WINDOW - REPLY_WINDOW_MARGIN:
            outcome = self.store.record_comment(automation, record, state='skipped', reason='WINDOW_EXPIRED', **common)
        elif automation['dedupe_mode'] == 'ONCE_PER_USER' and key is None:
            outcome = self.store.record_comment(automation, record, state='skipped', reason='MISSING_USER', **common)
        else:
            claim = f'c:{comment["id"]}' if automation['dedupe_mode'] == 'ONCE_PER_COMMENT' else f'u:{key}'
            outcome = self.store.record_comment(automation, record, state='queued', claim=claim, **common)
            if outcome == 'new':
                run.new += 1
                return
        if outcome in ('new', 'duplicate'):
            run.skipped += 1

    # --- answering -----------------------------------------------------------------------------------
    def _answer(self, meta, run: Run):
        store = self.store
        automations = {item['id']: item for item in store.list()}
        for event in store.open_events(run.now.isoformat(), 200):
            if run.stopped and run.stopped != 'budget':
                return
            if self.monotonic() >= run.deadline:
                run.stop('budget')
                return
            self._handle(meta, event, automations.get(event['automation_id']), run)
            if run.stopped:
                return

    def _handle(self, meta, event: dict, automation: dict | None, run: Run):
        now = run.now
        status = display_status(automation, now) if automation else None
        if status in (None, 'draft'):
            return self._skip(event, 'AUTOMATION_INACTIVE', None, run)
        if status == 'ended':
            return self._skip(event, 'AUTOMATION_ENDED', None, run)
        if status in ('paused', 'scheduled'):
            return                                   # waits for the automation to be running again
        stamp = parse_instagram_time(event['comment_at']) or parse_instagram_time(event['created_at']) or now
        comment = {'id': event['comment_id'], 'username': event['username'], 'text': event['comment_text'],
                   'timestamp': event['comment_at']}
        if event['dm_state'] == 'pending':
            if now - stamp > REPLY_WINDOW - REPLY_WINDOW_MARGIN:
                return self._skip(event, 'WINDOW_EXPIRED', None, run)
            if not self._send_dm(meta, event, automation, comment, run):
                return
            event = self.store.event(event['id'])
        if event['dm_state'] == 'sent' and event['reply_state'] == 'pending':
            self._send_reply(meta, event, automation, comment, run)

    def _skip(self, event: dict, reason: str, detail: str | None, run: Run):
        self.store.update_event(event['id'], run.now.isoformat(), state='skipped', reason=reason, detail=detail,
                                dm_state='skipped' if event['dm_state'] == 'pending' else event['dm_state'],
                                reply_state='skipped' if event['reply_state'] == 'pending' else event['reply_state'],
                                dedupe_key=None, next_attempt_at=None)
        run.skipped += 1

    def _send_dm(self, meta, event: dict, automation: dict, comment: dict, run: Run) -> bool:
        """True when the message was delivered."""
        store, now = self.store, run.now
        if run.cap_left <= 0:
            run.stop('hourly_cap')
            return False
        if run.sends >= MAX_SENDS_PER_RUN:
            run.stop('run_cap')
            return False
        local_now = now.astimezone(self.service.tz)
        rendered = render_dm(automation, comment, local_now)
        if 'text' not in rendered:
            self._skip(event, rendered['reason'], rendered['detail'], run)
            return False
        attempts = event['attempts'] + 1
        stamp = run.now.isoformat()
        # Recorded BEFORE the call: if the program dies in the middle, this event is "sending" and becomes uncertain.
        store.update_event(event['id'], stamp, state='sending', dm_state='sending', dm_text=rendered['text'], dm_at=stamp,
                           attempts=attempts)
        run.sends += 1
        run.cap_left -= 1
        try:
            result = meta.private_reply(event['comment_id'], rendered['text'])
        except Exception as exc:                     # noqa: BLE001 - every failure is classified below
            self._dm_failed(event, exc, attempts, run)
            return False
        wants_reply = event['reply_state'] == 'pending'
        store.update_event(event['id'], run.now.isoformat(), state='queued' if wants_reply else 'done', dm_state='sent',
                           dm_message_id=result.get('message_id'), attempts=0, reason=None, detail=None,
                           next_attempt_at=None)
        run.sent += 1
        run.refusals.clear()
        if store.mark_first_dm(automation['id'], stamp):
            self.service._tell('Repertica Instagram',
                               f'Automazione «{automation["name"]}»: la prima risposta è partita (@{event["username"] or "?"}).')
        self.sleep(SEND_GAP_SECONDS)
        return True

    def _dm_failed(self, event: dict, exc: BaseException, attempts: int, run: Run):
        store, now = self.store, run.now
        verdict = classify_failure(exc)
        kind, message = verdict['kind'], verdict['message'][:400]
        stamp = run.now.isoformat()
        keep = dict(state='queued', dm_state='pending', attempts=attempts - 1, reason=None, detail=None)
        if kind == 'offline':                        # the request never left this PC: nothing to count, try next run
            store.update_event(event['id'], stamp, next_attempt_at=None, **keep)
            run.stop('offline')
        elif kind == 'uncertain':
            store.update_event(event['id'], stamp, state='uncertain', dm_state='uncertain', reason='UNCERTAIN',
                               detail=message, next_attempt_at=None)
            run.uncertain += 1
            self._notice('uncertain', 'Repertica Instagram: serve la tua attenzione',
                         'Un messaggio automatico potrebbe non essere partito: apri Automazioni e controlla lo storico.', now)
        elif kind == 'rate':
            store.update_event(event['id'], stamp, next_attempt_at=(now + timedelta(minutes=RATE_PAUSE_MINUTES)).isoformat(), **keep)
            self._throttled(run, message)
        elif kind == 'token':
            store.update_event(event['id'], stamp, next_attempt_at=None, **keep)
            self._blocked(run, message)
        elif kind == 'server' and attempts < MAX_ATTEMPTS:
            delay = RETRY_DELAYS_MINUTES[min(attempts - 1, len(RETRY_DELAYS_MINUTES) - 1)]
            store.update_event(event['id'], stamp, state='queued', dm_state='pending', attempts=attempts,
                               next_attempt_at=(now + timedelta(minutes=delay)).isoformat(), reason=None, detail=message)
            self._breaker(run, ('server',), message)
        else:
            reason = 'RETRY_EXHAUSTED' if kind == 'server' else 'META_REFUSED'
            store.update_event(event['id'], stamp, state='failed', dm_state='failed', reason=reason, detail=message,
                               next_attempt_at=None)
            run.failed += 1
            self._breaker(run, verdict.get('signature') or ('server',), message)

    def _send_reply(self, meta, event: dict, automation: dict, comment: dict, run: Run):
        store, now = self.store, run.now
        stamp_of_comment = parse_instagram_time(event['comment_at']) or now
        variants = automation['reply_variants']
        if not automation['reply_enabled'] or not variants or now - stamp_of_comment > REPLY_WINDOW:
            store.update_event(event['id'], run.now.isoformat(), state='done', reply_state='skipped', next_attempt_at=None)
            return
        index, rotation = next_variant(variants, automation['reply_rotation'], self.rng)
        text = render_reply(automation, variants[index], comment, now.astimezone(self.service.tz))
        automation['reply_rotation'] = rotation
        store.set_rotation(automation['id'], rotation)
        if text is None:
            store.update_event(event['id'], run.now.isoformat(), state='done', reply_state='skipped',
                               detail='La risposta pubblica non si può comporre con i dati di questo commento.')
            return
        attempts = event['attempts'] + 1
        stamp = run.now.isoformat()
        store.update_event(event['id'], stamp, state='sending', reply_state='sending', reply_text=text, reply_at=stamp,
                           attempts=attempts)
        run.sends += 1
        try:
            result = meta.post_comment_reply(event['comment_id'], text)
        except Exception as exc:                     # noqa: BLE001
            self._reply_failed(event, exc, attempts, run)
            return
        store.update_event(event['id'], run.now.isoformat(), state='done', reply_state='sent',
                           reply_comment_id=(result or {}).get('id'), attempts=0, next_attempt_at=None)
        run.replied += 1
        self.sleep(SEND_GAP_SECONDS)

    def _reply_failed(self, event: dict, exc: BaseException, attempts: int, run: Run):
        """The private message is already delivered: a public reply that fails never makes it be sent again."""
        store, now = self.store, run.now
        verdict = classify_failure(exc)
        kind, message = verdict['kind'], verdict['message'][:400]
        stamp = run.now.isoformat()
        keep = dict(state='queued', reply_state='pending', attempts=attempts - 1)
        if kind == 'offline':
            store.update_event(event['id'], stamp, next_attempt_at=None, **keep)
            run.stop('offline')
        elif kind == 'uncertain':
            store.update_event(event['id'], stamp, state='uncertain', reply_state='uncertain', reason='UNCERTAIN',
                               detail=message, next_attempt_at=None)
            run.uncertain += 1
        elif kind == 'rate':
            store.update_event(event['id'], stamp, next_attempt_at=(now + timedelta(minutes=RATE_PAUSE_MINUTES)).isoformat(), **keep)
            self._throttled(run, message)
        elif kind == 'token':
            store.update_event(event['id'], stamp, next_attempt_at=None, **keep)
            self._blocked(run, message)
        elif kind == 'server' and attempts < MAX_ATTEMPTS:
            delay = RETRY_DELAYS_MINUTES[min(attempts - 1, len(RETRY_DELAYS_MINUTES) - 1)]
            store.update_event(event['id'], stamp, state='queued', reply_state='pending', attempts=attempts,
                               next_attempt_at=(now + timedelta(minutes=delay)).isoformat())
        else:
            store.update_event(event['id'], stamp, state='done', reply_state='failed',
                               reason='RETRY_EXHAUSTED' if kind == 'server' else 'META_REFUSED', detail=message,
                               next_attempt_at=None)
            run.failed += 1

    # --- when something is wrong ---------------------------------------------------------------------
    def _breaker(self, run: Run, signature: tuple, message: str):
        run.refusals.append(signature)
        if len(run.refusals) >= BREAKER and len(set(run.refusals[-BREAKER:])) == 1:
            run.stop('breaker')
            self._notice('breaker', 'Repertica Instagram: serve la tua attenzione',
                         f'Le automazioni si sono fermate: Meta rifiuta i messaggi ({message[:140]}). Apri Automazioni.', run.now)

    def _blocked(self, run: Run, message: str):
        run.stop('token')
        until = run.now + timedelta(minutes=BLOCK_MINUTES)
        self.store.state_set('blocked', {'reason': 'token', 'message': message[:300], 'since': run.now.isoformat(),
                                         'until': until.isoformat()})
        self._notice('token', 'Repertica Instagram: serve la tua attenzione',
                     'Meta non accetta il token: le risposte automatiche sono ferme. Dal tuo terminale: repertica-instagram connect', run.now)

    def _throttled(self, run: Run, message: str):
        run.stop('rate_limited')
        until = run.now + timedelta(minutes=RATE_PAUSE_MINUTES)
        self.store.state_set('throttled', {'message': message[:300], 'until': until.isoformat()})
        self._notice('rate', 'Repertica Instagram', 'Meta chiede di rallentare: le risposte automatiche riprendono tra poco.', run.now)

    def _notice(self, kind: str, title: str, body: str, now: datetime):
        """A toast, but each kind at most every 6 hours: the history in the app has the details."""
        key = f'notice:{kind}'
        last = parse_instagram_time(self.store.state_get(key))
        if last and now - last < NOTICE_EVERY:
            return
        self.store.state_set(key, now.isoformat())
        self.service._tell(title, body)

    def _maintenance(self, run: Run):
        last = parse_instagram_time(self.store.state_get('maintenance_at'))
        if last and run.now - last < timedelta(hours=24):
            return
        self.store.state_set('maintenance_at', run.now.isoformat())
        self.store.forget_personal_data((run.now - timedelta(days=PERSONAL_DATA_DAYS)).isoformat())


def engine_view(service, now: datetime) -> dict:
    """The engine as the app shows it: paused or not, the hourly cap, the last run, what is blocking it."""
    from .service import HEARTBEAT_FILE          # not at the top: service imports this module
    store = service.automations
    blocked = store.state_get('blocked')
    throttled = store.state_get('throttled')
    now = now.astimezone(timezone.utc)
    try:
        beat = (service.store.base / HEARTBEAT_FILE).read_text(encoding='utf-8').strip() or None
    except OSError:
        beat = None
    return {
        'heartbeat_at': beat,
        'paused': bool(store.state_get('paused', False)),
        'max_per_hour': int(store.state_get('max_per_hour', DEFAULT_MAX_PER_HOUR)),
        'sent_last_hour': store.dm_attempts_since((now - timedelta(hours=1)).isoformat()),
        'last_run': store.state_get('last_run'),
        'blocked': blocked if blocked and (parse_instagram_time(blocked.get('until')) or now) > now else None,
        'throttled': throttled if throttled and (parse_instagram_time(throttled.get('until')) or now) > now else None,
        'meta_ready': service.settings.meta_ready(),
        'catalog_at': store.state_get('catalog_at'),
        'catalog_error': store.state_get('catalog_error'),
        'catalog_requested': bool(store.state_get('catalog_requested', False)),
    }


def reason_text(code: str | None) -> str | None:
    return REASONS.get(code) if code else None


STATUS_WORDS = {'draft': 'bozza', 'scheduled': 'programmata', 'active': 'attiva', 'paused': 'in pausa', 'ended': 'terminata'}


def automations_report(service, now: datetime | None = None) -> list[str]:
    """The automations in a few lines of text, for the terminal (``status`` and ``automations``). Empty when there are none."""
    now = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    items = service.automations.list()
    if not items:
        return []
    engine = engine_view(service, now)
    counts = service.automations.counts()
    local = lambda value: parse_instagram_time(value).astimezone(service.tz).strftime('%Y-%m-%d %H:%M') if parse_instagram_time(value) else None
    head = 'IN PAUSA (generale)' if engine['paused'] else 'attivo'
    lines = ['AUTOMAZIONI DEI COMMENTI',
             f' Motore: {head} - messaggi nell\'ultima ora: {engine["sent_last_hour"]}/{engine["max_per_hour"]}'
             + (f' - ultimo giro: {local(engine["last_run"]["at"])}' if engine['last_run'] and engine['last_run'].get('at') else '')]
    if not engine['meta_ready']:
        lines.append(' [!] Instagram non è collegato: nessuna risposta può partire.')
    if engine['blocked']:
        lines.append(f' [!] Fermo: {engine["blocked"]["message"][:120]} (riprova alle {local(engine["blocked"]["until"])})')
    if engine['throttled']:
        lines.append(f' [!] Meta ha chiesto di rallentare: si riprende alle {local(engine["throttled"]["until"])}')
    for item in items:
        tally = counts.get(item['id'], {})
        status = STATUS_WORDS[display_status(item, now)]
        lines.append(f' - {item["name"]} [{status}] post {item["media_id"]}: messaggi inviati {tally.get("dm_sent", 0)}, '
                     f'risposte pubbliche {tally.get("reply_sent", 0)}, in attesa {tally.get("queued", 0)}, '
                     f'da verificare {tally.get("uncertain", 0)}, falliti {tally.get("failed", 0)}, saltati {tally.get("skipped", 0)}')
        if item['last_poll_error']:
            lines.append(f'     [!] Lettura commenti: {item["last_poll_error"][:140]}')
    return lines
