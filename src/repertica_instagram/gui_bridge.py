"""The desktop app's window onto the engine: one JSON request per line on stdin, one answer per line on stdout.

The Windows app (Tauri) starts ``repertica-instagram gui-bridge`` as a child process. Everything it shows or changes
goes through ``Service`` and ``Store``, the same code the scheduled task and the MCP server use, so the screen can
never disagree with what will really be published. This module never talks to Instagram: publishing stays with
``run-due`` (the Windows scheduled task, which keeps working with the app closed) or with the cloud, and "Pubblica
subito" only queues the post for now. With the cloud connected, a cancellation, an automation switch or "Pubblica
subito" is passed to it at once. ``run-due`` also collects the numbers the Results screen shows (gui_results.py).

The owner's button approves the exact content the app showed (``seen_digest``). Starting a comment automation is
stricter: the owner types ``ATTIVO <code>`` and the request carries the digest of what was on screen (see
gui_automations.py).

Request:  {"id": 7, "method": "plan", "params": {...}}
Answer:   {"id": 7, "ok": true, "result": ...}  or  {"id": 7, "ok": false, "error": {"kind": "user"|"internal", "message": "..."}}
``user`` errors are sentences for the owner (Italian); ``internal`` ones are bugs and go to stderr with a traceback.
"""
from __future__ import annotations

import base64
import inspect
import json
import os
import re
import sys
import traceback
from datetime import datetime, timedelta, timezone
from pathlib import Path

from . import __version__, accounts
from .gui_archive import ArchiveMixin
from .gui_automations import AutomationsMixin
from .gui_inbox import InboxMixin
from .gui_new_post import NewPostMixin
from .gui_results import ResultsMixin
from .gui_setup import SetupMixin
from .media import hosted_files, kind_of
from .meta import MetaError
from .overview import overview
from .queueing import fixed_date_suggested
from .service import Service, summarize_import, summarize_schedule
from .thumbs import GRID_WIDTH, THUMB_WIDTH, ensure_thumb, thumb_path
from .validate import caption_stats

PROTOCOL = 1
GRID_BATCH = 120            # most covers one request for the profile preview may ask for
METHOD = re.compile(r'[a-z][a-z_]{0,40}\Z')


def first_line(text: str, limit: int = 60) -> str:
    return (text or '').strip().split('\n', 1)[0][:limit]


def friendly_reason(reason: str) -> str:
    """The engine words its refusals for a terminal ("usa plan-set"); the app has buttons instead."""
    if reason.startswith('orario già passato'):
        return 'L\'orario previsto è già passato: scegli una nuova data e ora, poi mettilo in coda.'
    if reason.startswith('voce senza data'):
        return 'Questo post non ha una data: scegline una, poi mettilo in coda.'
    if reason.startswith('bloccata: '):
        return 'È bloccato: ' + reason[len('bloccata: '):]
    if reason.startswith('in attesa della tua approvazione'):
        return 'Prima va approvato.'
    return reason


def excerpt_of(caption: str, title: str, limit: int = 140) -> str:
    """The start of a caption for a list row, without its first line when that line is the title shown beside it."""
    lines = [line.strip() for line in (caption or '').split('\n') if line.strip()]
    if lines and title and lines[0][:len(title)].lower() == title.lower():
        lines = lines[1:]
    return ' '.join(lines)[:limit]


class Bridge(AutomationsMixin, ResultsMixin, SetupMixin, NewPostMixin, ArchiveMixin, InboxMixin):
    def __init__(self, service: Service, now=None):
        self.service = service
        self._main = service            # the account in .env; the others are opened from it
        self._now = now or (lambda: datetime.now(timezone.utc))

    # --- protocol --------------------------------------------------------------------
    def handle(self, request) -> dict:
        request_id = request.get('id') if isinstance(request, dict) else None
        try:
            if not isinstance(request, dict):
                raise ValueError('Richiesta non valida')
            method = str(request.get('method', ''))
            function = getattr(self, 'do_' + method, None) if METHOD.fullmatch(method) else None
            if function is None:
                raise ValueError(f'Metodo sconosciuto: {method!r}')
            params = request.get('params') or {}
            if not isinstance(params, dict):
                raise ValueError('I parametri devono essere un oggetto')
            try:
                inspect.signature(function).bind(**params)
            except TypeError as exc:
                raise ValueError(f'Parametri non validi per {method}: {exc}') from None
            return {'id': request_id, 'ok': True, 'result': function(**params)}
        except ValueError as exc:
            return {'id': request_id, 'ok': False, 'error': {'kind': 'user', 'message': str(exc)}}
        except Exception as exc:        # a bug: say so briefly to the app, in full to the log
            traceback.print_exc(file=sys.stderr)
            return {'id': request_id, 'ok': False,
                    'error': {'kind': 'internal', 'message': f'Errore interno: {type(exc).__name__}: {exc}'}}

    # --- helpers ---------------------------------------------------------------------
    def _thumb(self, draft_id: str, cover: str | None, width: int = THUMB_WIDTH) -> str | None:
        """A small cover picture; a missing or damaged slide just means no picture, never an error."""
        if not cover:
            return None
        try:
            return str(ensure_thumb(Path(cover), thumb_path(self.service.store.base, draft_id, width), width))
        except Exception:
            return None

    def _when(self, local_iso: str | None) -> dict:
        if not local_iso:
            return {'date': None, 'time': None, 'weekday': None}
        stamp = datetime.fromisoformat(local_iso)
        return {'date': stamp.strftime('%Y-%m-%d'), 'time': stamp.strftime('%H:%M'), 'weekday': stamp.weekday()}

    def _item(self, entry: dict, titles: dict) -> dict:
        """One calendar row for a list: small, with a cover picture and the real state."""
        item = {key: entry[key] for key in ('key', 'draft_id', 'planned_at', 'state', 'blockers', 'slides', 'kind',
                                            'job', 'last_error', 'edited', 'past')}
        item['title'] = titles.get(entry['draft_id'], {}).get('title') or first_line(entry['caption_head'])
        item['excerpt'] = excerpt_of(entry['caption_head'], item['title'])
        item['has_notes'] = bool(entry['notes'])
        item['when'] = self._when(entry['planned_at'])
        item['thumb'] = self._thumb(entry['draft_id'], entry['cover'])
        return item

    def _loose_item(self, row: dict, titles: dict) -> dict:
        service = self.service
        found = service.draft_state(row['id'], None)
        manifest = service.store.get(row['id'])['manifest']
        images = manifest.get('images') or []
        caption = manifest.get('caption') or ''
        title = titles.get(row['id'], {}).get('title') or first_line(caption)
        return {'key': None, 'draft_id': row['id'], 'planned_at': None, 'state': found['state'],
                'blockers': found['blockers'], 'slides': len(images), 'kind': kind_of(manifest),
                'job': service._slim_job(found['last']),
                'last_error': row.get('last_error'), 'edited': bool(manifest.get('caption_edited_at')), 'past': False,
                'title': title, 'excerpt': excerpt_of(caption, title),
                'has_notes': bool(manifest.get('notes')), 'when': self._when(None),
                'thumb': self._thumb(row['id'], images[0] if images else None), 'created_at': row['created_at']}

    def _plan_row(self, draft_id: str) -> dict | None:
        return next((row for row in self.service.store.plan_list() if row['draft_id'] == draft_id), None)

    def _realign(self, keys: list[str] | None = None) -> dict:
        """After a date change, posts that were already in the queue follow their new time.

        Without this the post would still go out at the OLD time while the screen shows the new one. Only posts
        that have a live queue entry are touched: one cancelled on purpose is never queued again. ``keys`` limits
        this to the posts the owner just moved, so an unrelated post waiting for their decision stays as it is.
        """
        service = self.service
        stale = [e['key'] for e in service.plan(self._now())
                 if e['state'] == 'reschedule_needed' and (keys is None or e['key'] in keys)]
        if not stale:
            return {'requeued': [], 'problems': []}
        if not (service.settings.meta_ready() and service.settings.r2_ready()):
            return {'requeued': [], 'problems': [{'key': key, 'reason': 'Instagram o R2 non collegati: la coda non è stata aggiornata'}
                                                 for key in stale]}
        summary = summarize_schedule(service.schedule_plan(keys=stale, now=self._now()))
        problems = list(summary['errors'])
        note = self._cloud_note() if summary['queued'] else None
        if note:
            problems.append({'key': summary['queued'][0], 'reason': note})
        return {'requeued': summary['queued'], 'problems': problems}

    def _cloud_note(self) -> str | None:
        """Send what was just queued to the cloud. A sentence only when it did not get there."""
        problem = self.service.push_queue()
        if problem is None:
            return None
        return f'È in coda ma non è ancora nel cloud ({problem}): lascia il PC acceso, riprovo da solo.'

    # --- reading ---------------------------------------------------------------------
    def do_accounts(self) -> dict:
        """The connected accounts and which one the window is looking at."""
        main = self._main.settings
        others = accounts.list_accounts(main.data_dir) if not main.account else []
        return {'current': self.service.settings.account if self.service is not self._main else '',
                'accounts': [{'id': '', 'username': main.expected_username or None},
                             *({'id': name, 'username': name} for name in others)]}

    def do_switch_account(self, account: str) -> dict:
        """Look at another account: from here on every request is about its posts, and only its posts."""
        if not account:
            self.service = self._main
        else:
            self.service = accounts.service_for(self._main, accounts.settings_for(self._main.settings, account))
        return self.do_hello()

    def do_hello(self) -> dict:
        settings = self.service.settings
        calendar = os.environ.get('REPERTICA_CALENDAR_DIR', '').strip()      # only a suggestion for the import window
        if self.service is not self._main:
            calendar = ''                # the Studio calendar belongs to the main account: never suggest it to another
        return {'protocol': PROTOCOL, 'version': __version__, 'data_dir': str(self.service.store.base),
                'timezone': settings.timezone, 'account': settings.expected_username or None,
                'instagram_ready': settings.meta_ready(), 'hosting_ready': settings.r2_ready(),
                'calendar_dir': calendar if calendar and Path(calendar).is_dir() else None, 'cloud': self.service.cloud_enabled(),
                'account_id': settings.account if self.service is not self._main else ''}

    def do_overview(self) -> dict:
        return overview(self.service, self._now())

    def _plan_view(self, entries: list[dict]) -> dict:
        service = self.service
        titles = service.store.tags_for(('title',))
        counts: dict[str, int] = {}
        for entry in entries:
            counts[entry['state']] = counts.get(entry['state'], 0) + 1
        loose = [self._loose_item(row, titles) for row in service.store.loose_drafts()]
        return {'entries': [self._item(entry, titles) for entry in entries], 'loose': loose, 'counts': counts,
                'timezone': service.settings.timezone}

    def do_plan(self) -> dict:
        return self._plan_view(self.service.plan(self._now(), rich=True))

    def do_snapshot(self) -> dict:
        """Calendar, overview and queue from ONE read of the calendar: reading it checks every draft's files,
        so the app asks for everything at once instead of three times."""
        now = self._now()
        entries = self.service.plan(now, rich=True)
        return {'plan': self._plan_view(entries), 'overview': overview(self.service, now, entries),
                'queue': self._queue_view(entries)}

    def do_post(self, ref: str) -> dict:
        """Everything the detail screen needs about one post, by calendar key or draft id."""
        service, store = self.service, self.service.store
        draft_id = service._resolve_ref(ref)
        plan_row = self._plan_row(draft_id)
        planned_utc = plan_row['planned_at'] if plan_row else None
        data = store.get(draft_id)
        manifest, record = data['manifest'], data['record']
        found = service.draft_state(draft_id, planned_utc)
        state, job = found['state'], found['job']
        caption = manifest.get('caption', '')
        planned_local = service._local(planned_utc)
        in_future = bool(planned_utc) and datetime.fromisoformat(planned_utc) >= self._now()
        try:
            digest = store.content_digest(draft_id)
        except (ValueError, OSError):
            digest = None            # a missing file: the post is blocked anyway
        key = plan_row['entry_key'] if plan_row else None
        tags = store.tags_get(draft_id)
        images = manifest.get('images') or []
        jobs = [{**service._slim_job(item), 'publish_at_local': service._local(item['publish_at'])}
                for item in store.jobs_of(draft_id)]
        editable = record['publish_state'] == 'draft' and not (job and job['status'] == 'running')
        return {
            'draft_id': draft_id, 'key': key, 'folder': plan_row['folder'] if plan_row else None,
            'state': state, 'blockers': found['blockers'], 'planned_at': planned_local, 'when': self._when(planned_local),
            'past': bool(planned_utc) and not in_future,
            'title': tags.get('title') or first_line(caption), 'tags': tags,
            'caption': caption, 'caption_original': manifest.get('caption_original'),
            'edited': bool(manifest.get('caption_edited_at')), 'edited_at': manifest.get('caption_edited_at'),
            'stats': caption_stats(caption), 'notes': manifest.get('notes', ''),
            'slides': images, 'preview': manifest.get('preview'),
            'kind': kind_of(manifest), 'video': manifest.get('video'), 'seconds': manifest.get('seconds'),
            'slide_texts': [s for s in (manifest.get('slides') or []) if isinstance(s, dict)],
            'user_tags': manifest.get('user_tags') or [],
            'jobs': jobs, 'queued': bool(job and job['status'] == 'scheduled'),
            'published_at': record.get('published_at'), 'media_id': record.get('media_id'),
            'approved_at': record.get('approved_at'), 'last_error': record.get('last_error'),
            'digest': digest, 'phrase': f'APPROVO {key or draft_id}',  # compatibility with the previous window
            'fixed_date': fixed_date_suggested(tags.get('title') or first_line(caption), manifest.get('notes', ''), tags),
            'can_edit': editable, 'can_move': bool(key) and record['publish_state'] == 'draft' and in_future,
            'can_set_date': record['publish_state'] == 'draft' and not (job and job['status'] == 'running'),
            'can_approve': state == 'to_approve' and digest is not None,
            'can_delete': record['publish_state'] == 'draft' and not (job and job['status'] == 'running'),
            # Not offered while it is already going out: queued for a moment that has come.
            'can_publish_now': (record['publish_state'] == 'draft' and digest is not None and state != 'blocked'
                                and not (job and (job['status'] == 'running'
                                                  or (job['status'] == 'scheduled'
                                                      and datetime.fromisoformat(job['publish_at']) <= self._now())))),
        }

    def _queue_view(self, entries: list[dict]) -> dict:
        service = self.service
        by_draft = {entry['draft_id']: entry for entry in entries}
        titles = service.store.tags_for(('title',))
        jobs = []
        for job in service.list_scheduled(limit=500):
            entry = by_draft.get(job['draft_id'])
            jobs.append({**job, 'title': (titles.get(job['draft_id'], {}).get('title') or (first_line(entry['caption_head']) if entry else '')),
                         'thumb': self._thumb(job['draft_id'], entry['cover']) if entry else None,
                         'state': entry['state'] if entry else None})
        misaligned = [e['key'] for e in entries if e['state'] == 'reschedule_needed']
        approved = [e['key'] for e in entries if e['state'] == 'approved' and e['planned_at_utc']]
        return {'counts': service.store.job_counts(), 'jobs': jobs, 'misaligned': misaligned, 'approved_not_queued': approved}

    def do_queue(self) -> dict:
        return self._queue_view(self.service.plan(self._now(), rich=True))

    def do_grid_thumbs(self, draft_ids: list) -> dict:
        """Bigger covers for the profile preview, made when the owner opens it and kept in the cache folder.

        The calendar lists use the small ones; the profile grid shows every cover at about 300 px, which has to be
        sharp enough to judge its lettering. Asked for a batch at a time, so a 270-post calendar is not converted
        in one go. A draft that is unknown, or whose slide is missing or damaged, simply has no picture.
        """
        if not isinstance(draft_ids, list) or not all(isinstance(item, str) for item in draft_ids):
            raise ValueError('Elenco di post non valido')
        if len(draft_ids) > GRID_BATCH:
            raise ValueError(f'Al massimo {GRID_BATCH} copertine alla volta')
        store = self.service.store
        covers: dict[str, str | None] = {}
        for draft_id in dict.fromkeys(draft_ids):                           # no repeats, same order
            try:
                images = store.get(draft_id)['manifest'].get('images') or []
            except (ValueError, OSError, KeyError):
                images = []
            covers[draft_id] = self._thumb(draft_id, images[0] if images else None, GRID_WIDTH)
        return {'thumbs': covers}

    # --- changing the text -----------------------------------------------------------
    def do_set_caption(self, draft_id: str, caption: str, cancel_queue: bool = False) -> dict:
        return self.service.set_caption(draft_id, caption, cancel_queue=bool(cancel_queue))

    def do_restore_caption(self, draft_id: str, cancel_queue: bool = False) -> dict:
        original = self.service.store.get(draft_id)['manifest'].get('caption_original')
        if not original:
            raise ValueError('Questa descrizione non è stata modificata: non c\'è un originale da ripristinare')
        return self.service.set_caption(draft_id, original, cancel_queue=bool(cancel_queue))

    # --- changing the dates and the order -----------------------------------------------
    def do_plan_add(self, draft_id: str, when: str) -> dict:
        """The owner assigns a date to a draft that was outside the calendar."""
        if self._plan_row(draft_id):
            raise ValueError('Questo post è già nel calendario')
        record = self.service.store.record(draft_id)
        if record['publish_state'] != 'draft' or self.service.store.active_job(draft_id):
            raise ValueError('La data di questo post non si può modificare')
        planned = self.service._to_utc(when)
        if planned < datetime.now(timezone.utc) + timedelta(seconds=60):
            raise ValueError('Scegli un istante almeno 60 secondi nel futuro')
        key = f'DRAFT-{draft_id}'
        self.service.store.plan_upsert(key, '', draft_id, planned.isoformat(), f'manual:{draft_id}')
        self.service.store.tags_set(draft_id, {'fixed_date': '1'})
        return {'key': key, 'planned_at': self.service._local(planned.isoformat()),
                'queue': {'requeued': [], 'problems': []}}

    def do_plan_set(self, key: str, when: str) -> dict:
        row = self.service.store.plan_get(key)
        if row is None:
            raise ValueError(f'Voce {key} non trovata')
        if self.service.store.record(row['draft_id'])['publish_state'] != 'draft':
            raise ValueError(f'Il post {key} è già pubblicato o da verificare: la sua data non si cambia')
        result = self.service.plan_set(key, when)
        self.service.store.tags_set(row['draft_id'], {'fixed_date': '1'})
        return {**result, 'queue': self._realign([key])}

    def do_plan_move(self, key: str, target_key: str) -> dict:
        result = self.service.plan_move(key, target_key)
        return {**result, 'queue': self._realign([item['key'] for item in result['moved']])}

    def do_plan_swap(self, key_a: str, key_b: str) -> dict:
        result = self.service.plan_swap(key_a, key_b)
        return {**result, 'queue': self._realign([key_a, key_b])}

    def do_plan_shift(self, days: int, from_key: str | None = None, dry_run: bool = False) -> dict:
        moved = self.service.plan_shift(days, from_key, dry_run=bool(dry_run))
        return {'moved': moved, 'dry_run': bool(dry_run),
                'queue': {'requeued': [], 'problems': []} if dry_run else self._realign([item['key'] for item in moved])}

    # --- the queue -------------------------------------------------------------------
    def _queue(self, keys: list[str], avoid_collision: bool = False) -> dict:
        """Put approved posts in the queue and say, in the app's own words, what did not happen and why.

        Only the posts named here: one the owner cancelled on purpose is never queued again behind their back.
        """
        service = self.service
        if not keys:
            return {'queued': [], 'messages': []}
        if not (service.settings.meta_ready() and service.settings.r2_ready()):
            return {'queued': [], 'messages': ['Non è in coda: Instagram o l\'hosting delle immagini non sono ancora collegati (vedi Impostazioni).']}
        summary = summarize_schedule(service.schedule_plan(keys=keys, now=self._now(), avoid_collision=avoid_collision))
        reasons = [friendly_reason(reason) for reason in summary['skipped_by_reason']]
        reasons += [f'{item["key"]}: {friendly_reason(item["reason"])}' for item in summary['errors']]
        note = self._cloud_note() if summary['queued'] else None
        if note:                      # the app shows the messages only when nothing is reported as queued
            return {'queued': [], 'messages': [note, *reasons]}
        return {'queued': summary['queued'], 'messages': reasons}

    def do_queue_post(self, key: str) -> dict:
        """Put one approved post in the queue (the owner pressed the button for exactly this one)."""
        return self._queue([key])

    def do_publish_now(self, draft_id: str, seen_digest: str) -> dict:
        """The owner pressed "Pubblica subito" and confirmed, for exactly the content the screen showed."""
        return self.service.publish_now(draft_id, seen_digest, now=self._now())

    def do_delete_post(self, draft_id: str) -> dict:
        """The owner pressed "Elimina" and confirmed."""
        return self.service.delete_post(draft_id)

    def do_cancel_job(self, job_id: str) -> dict:
        return self.service.cancel_scheduled(job_id)

    # --- PNG commenti ----------------------------------------------------------------------
    def do_comment_posts(self) -> dict:
        """The posts whose comments can be turned into a picture."""
        return {'posts': self._automation_media()}

    def do_post_comments(self, media_id: str) -> dict:
        """The latest comments of one post, read from Instagram because the owner asked (read-only, nothing kept)."""
        settings = self.service.settings
        if not settings.meta_ready():
            raise ValueError('Instagram non è collegato (vedi Impostazioni)')
        try:
            page = self.service.meta_factory(settings).list_comments(str(media_id), limit=50)
        except MetaError as exc:
            raise ValueError(f'Instagram non mi ha dato i commenti: {exc}') from None
        mine = (settings.expected_username or '').lower()
        return {'comments': [{'id': row['id'], 'username': row['username'], 'text': row['text']} for row in page['data']
                             if row['text'].strip() and (row['username'] or '').lower() != mine]}

    def do_save_png(self, path: str, data: str, keep_existing: bool = False) -> dict:
        """Write a picture the app drew where the owner chose. Only a real PNG, only to a .png file."""
        target = Path(str(path))
        if target.suffix.lower() != '.png' or not target.is_absolute() or not target.parent.is_dir():
            raise ValueError('Scegli un file .png in una cartella che esiste')
        try:
            raw = base64.b64decode(data, validate=True)
        except (ValueError, TypeError):
            raise ValueError('Immagine non valida') from None
        if not raw.startswith(b'\x89PNG\r\n\x1a\n') or len(raw) > 15_000_000:
            raise ValueError('Immagine non valida')
        if keep_existing:               # saving many at once never writes over a file the owner did not pick
            stem, number = target.stem, 2
            while target.exists():
                target = target.with_name(f'{stem}-{number}.png')
                number += 1
        try:
            target.write_bytes(raw)
        except OSError as exc:
            raise ValueError(f'Non riesco a salvare il file: {exc}') from None
        return {'path': str(target)}

    # --- the owner's approval --------------------------------------------------------
    def do_approve(self, draft_id: str, seen_digest: str, queue: bool = True, fixed_date: bool = True,
                   phrase: str | None = None) -> dict:
        """The owner pressed the app button; approve exactly the content the screen showed."""
        service = self.service
        plan_row = self._plan_row(draft_id)
        key = plan_row['entry_key'] if plan_row else None
        if phrase is not None:
            expected = f'APPROVO {key or draft_id}'
            if not isinstance(phrase, str) or phrase.strip() != expected:
                raise ValueError(f'Per approvare scrivi esattamente: {expected}')
            if service.store.get(draft_id)['manifest'].get('user_tags'):
                raise ValueError('Aggiorna l’app per vedere e approvare i tag degli artisti sulle slide')
        if not seen_digest:
            raise ValueError('Il post è cambiato mentre lo guardavi: riaprilo e controllalo di nuovo prima di approvare')
        service.approve(draft_id, expected_digest=seen_digest)
        if queue and not key:
            key = f'DRAFT-{draft_id}'
            service.store.plan_upsert(key, '', draft_id, None, f'manual:{draft_id}')
            fixed_date = False
        if key:
            service.store.tags_set(draft_id, {'fixed_date': '1' if fixed_date else '0'})
        outcome = {'queued': [], 'messages': []}
        when = None
        if queue and key and fixed_date:
            outcome = self._queue([key], avoid_collision=True)
        elif queue and key:
            if not (service.settings.meta_ready() and service.settings.r2_ready()):
                outcome['messages'].append('Non è in coda: Instagram o l’hosting delle immagini non sono ancora collegati (vedi Impostazioni).')
            else:
                try:
                    manifest = service.store.get(draft_id)['manifest']
                    urls = service.ensure_hosting(hosted_files(manifest), None, manifest.get('public_urls'))
                    scheduled = service.store.schedule_next(key, service.tz, self._now(), urls)
                    when = service._local(scheduled['publish_at'])
                    note = self._cloud_note()
                    if note:
                        outcome['messages'].append(note)
                    else:
                        outcome['queued'].append(key)
                except ValueError as exc:
                    outcome['messages'].append(str(exc))
        return {'draft_id': draft_id, 'key': key, 'approved': True, 'planned_at': when, **outcome}

    # --- new posts from the calendar -----------------------------------------------------
    def do_import_calendar(self, root: str, post_time: str = 'calendario') -> dict:
        folder = Path(root)
        if not folder.is_dir():
            raise ValueError(f'La cartella del calendario non esiste: {root}')
        try:
            results = self.service.import_calendar(folder, post_time)
        except ValueError as exc:         # the engine speaks of command-line options; the app has a time field instead
            raise ValueError(str(exc).replace('--time HH:MM', 'un orario fisso (HH:MM)')
                             .replace('--time calendario', 'l\'orario «calendario»')) from None
        return {'summary': summarize_import(results), 'queue': self._realign()}


def serve(service: Service | None = None, instream=None, outstream=None) -> None:
    """Answer requests until stdin closes (the app was closed). A stray ``print`` must never corrupt the protocol."""
    bridge = Bridge(service or Service())
    instream = instream if instream is not None else sys.stdin.buffer
    outstream = outstream if outstream is not None else sys.stdout.buffer
    real_stdout, sys.stdout = sys.stdout, sys.stderr
    try:
        for raw in instream:
            line = raw.decode('utf-8', 'replace').strip()
            if not line:
                continue
            try:
                request = json.loads(line)
            except ValueError:
                reply = {'id': None, 'ok': False, 'error': {'kind': 'user', 'message': 'Richiesta non valida (JSON)'}}
            else:
                reply = bridge.handle(request)
            outstream.write((json.dumps(reply, ensure_ascii=False) + '\n').encode('utf-8'))
            outstream.flush()
    finally:
        sys.stdout = real_stdout
