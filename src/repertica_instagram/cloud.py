"""The PC's side of cloud publishing (cloud/ holds the Cloudflare Worker that does the publishing).

The PC stays the place where posts are written and approved. When the cloud is connected the PC **never publishes**:
it copies the approved posts of the queue to the cloud, takes back what happened, and passes on cancellations.

The connection lives in ``<data folder>/cloud.json``, not in ``.env``: it belongs to one archive, so a demo or test
archive can never send its (empty) queue to the real cloud and cancel everything there. If the file exists but cannot
be read, nothing falls back to publishing from the PC: that could send a post twice.
"""
from __future__ import annotations

import json
import sqlite3
import time
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from . import __version__
from .automations import definition_digest
from .media import hosted_files, kind_of
from .validate import validate_public_https_url, validate_user_tags

CONFIG_FILE = 'cloud.json'
STATE_FILE = 'cloud-state.json'
LOCK_FILE = 'cloud-lock.db'
PROTOCOL = 1
OUTDATED = ('Per pubblicare foto singole, reel e storie a computer spento il cloud va aggiornato: apri Collegamenti e premi '
            '«Aggiorna il cloud».')
BATCH = 20                      # the Worker accepts at most this many posts per request (free plan limits)
MAX_AUTOMATIONS = 10            # switched on or paused: what one run of the free plan can look after
HISTORY_BATCH = 15
DEFINITION_FIELDS = ('name', 'media_id', 'match_mode', 'keywords', 'dm_text', 'destination_url', 'destination_title',
                     'reply_enabled', 'reply_variants', 'dedupe_mode', 'starts_at', 'ends_at', 'include_existing')
UPLOAD_BUDGET_SECONDS = 150     # the scheduled task must finish; the rest of a long queue goes on the next run
RECHECK_AHEAD = timedelta(hours=48)   # posts this close are re-checked against their approval on every run
SILENT_AFTER = timedelta(minutes=15)  # the cloud runs every minute: this long without a run means it is not working


class CloudError(RuntimeError):
    """The cloud could not be reached or refused. The message is a sentence for the owner."""

    def __init__(self, message: str, status: int | None = None):
        super().__init__(message)
        self.status = status


class CloudClient:
    def __init__(self, url: str, key: str, opener=None):
        self.url = validate_public_https_url(url).rstrip('/')
        if len(key) < 32:
            raise CloudError('La chiave del cloud non è valida')
        self.key = key
        self.opener = opener or urlopen

    def _call(self, path: str, body: dict | None = None) -> dict:
        data = None if body is None else json.dumps(body).encode('utf-8')
        request = Request(self.url + path, data=data, method='GET' if data is None else 'POST', headers={
            'Authorization': f'Bearer {self.key}', 'Content-Type': 'application/json', 'Accept': 'application/json',
            'User-Agent': f'repertica-instagram/{__version__}',
        })
        try:
            with self.opener(request, timeout=45) as response:
                answer = json.loads(response.read(5_000_000).decode('utf-8'))
        except HTTPError as exc:
            try:
                detail = str(json.loads(exc.read(4000).decode('utf-8')).get('error', ''))[:300]
            except Exception:
                detail = ''
            raise CloudError(f'Il cloud ha risposto HTTP {exc.code}{": " + detail if detail else ""}', exc.code) from None
        except (URLError, OSError, ValueError) as exc:
            raise CloudError('Il cloud non è raggiungibile: controlla la connessione a internet') from exc
        if not isinstance(answer, dict) or answer.get('protocol') != PROTOCOL:
            raise CloudError('Il cloud parla una versione diversa: va aggiornato')
        return answer

    def check(self) -> dict:
        return self._call('/v1/check')

    def status(self) -> dict:
        return self._call('/v1/status')

    def sync(self, jobs: list[dict], keep: list[str]) -> dict:
        return self._call('/v1/sync', {'jobs': jobs, 'keep': keep})

    def automations(self, body: dict) -> dict:
        return self._call('/v1/automations', body)

    def insights(self, body: dict) -> dict:
        return self._call('/v1/insights', body)


def config_path(base: Path) -> Path:
    return Path(base) / CONFIG_FILE


def enabled(base: Path) -> bool:
    return config_path(base).exists()


def read_config(base: Path) -> dict:
    try:
        value = json.loads(config_path(base).read_text(encoding='utf-8'))
        return {'url': str(value['url']), 'key': str(value['key'])}
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise CloudError(f'Il file del collegamento al cloud ({CONFIG_FILE}) è illeggibile: ripeti l\'attivazione') from exc


def write_config(base: Path, url: str, key: str) -> None:
    path = config_path(base)
    temporary = path.with_suffix('.tmp')
    temporary.write_text(json.dumps({'url': url, 'key': key}), encoding='utf-8')
    temporary.replace(path)


def read_state(base: Path) -> dict:
    try:
        value = json.loads((Path(base) / STATE_FILE).read_text(encoding='utf-8'))
        return value if isinstance(value, dict) else {}
    except (OSError, ValueError):
        return {}


def write_state(base: Path, state: dict) -> None:
    path = Path(base) / STATE_FILE
    temporary = path.with_suffix('.tmp')
    temporary.write_text(json.dumps(state), encoding='utf-8')
    temporary.replace(path)


@contextmanager
def locked(base: Path, wait_seconds: float = 30):
    """One conversation with the cloud at a time (scheduled task and app are separate programs).

    Without it, a run that read the queue just before the owner cancelled a post would send that post back.
    SQLite frees the lock by itself if the program dies.
    """
    con = sqlite3.connect(str(Path(base) / LOCK_FILE), timeout=wait_seconds, isolation_level=None)
    try:
        try:
            con.execute('BEGIN EXCLUSIVE')
        except sqlite3.OperationalError:
            raise CloudError('Il PC sta già parlando con il cloud: riprova tra un minuto') from None
        yield
    finally:
        con.close()


def _stamp(iso: str) -> datetime:
    return datetime.fromisoformat(iso)


def _iso(seconds) -> str | None:
    return datetime.fromtimestamp(seconds, timezone.utc).isoformat() if seconds else None


class CloudLink:
    def __init__(self, service, client: CloudClient | None = None):
        self.service = service
        self.store = service.store
        self._client = client

    @property
    def client(self):
        if self._client is None:
            config = read_config(self.store.base)
            self._client = self.service.cloud_factory(config['url'], config['key'])
        return self._client

    # --- sending ---------------------------------------------------------------------
    def _payload(self, job: dict) -> dict:
        """The post exactly as approved, with its slides on the public hosting."""
        service = self.service
        manifest = self.store.get(job['draft_id'])['manifest']
        images = manifest['images']
        bound = json.loads(job['public_urls']) if job['public_urls'] else None
        urls = service.ensure_hosting(hosted_files(manifest), bound, manifest.get('public_urls'))
        if urls is None:
            urls = service.upload_post(job['draft_id'], manifest)
        title = self.store.tags_get(job['draft_id']).get('title') or manifest['caption'].split('\n', 1)[0]
        return {'id': job['id'], 'draft_id': job['draft_id'], 'publish_at': int(_stamp(job['publish_at']).timestamp()),
                'grace_minutes': service.settings.late_grace_minutes, 'caption': manifest['caption'], 'urls': urls,
                'user_tags': validate_user_tags(manifest.get('user_tags'), len(images)), 'label': title[:100]}

    def _can_send(self, to_send: list, keep: list, results: list, now: datetime) -> tuple[list, str | None]:
        """A cloud activated before photos and reels existed would refuse them: hold those back and say so."""
        features = None
        ready, outdated = [], None
        for job, fingerprint in to_send:
            kind = kind_of(self.store.get(job['draft_id'])['manifest'])
            if kind != 'carousel':
                if features is None:
                    features = set(self.client.status().get('features') or [])
                if kind not in features:
                    grace = timedelta(minutes=self.service.settings.late_grace_minutes)
                    if now > _stamp(job['publish_at']) + grace:
                        message = f'{OUTDATED} Il post non è uscito: dagli un nuovo orario.'
                        self.store.end_job(job['id'], 'missed', message)
                        keep.remove(job['id'])
                        results.append({'job_id': job['id'], 'draft_id': job['draft_id'], 'status': 'missed', 'error': message})
                    else:
                        outdated = OUTDATED
                    continue
            ready.append((job, fingerprint))
        return ready, outdated

    def _waiting(self) -> list[dict]:
        return self.store.list_jobs(limit=5000, status=['scheduled', 'running'])

    def sync(self, now: datetime | None = None, upload_budget: float = UPLOAD_BUDGET_SECONDS) -> dict:
        """One exchange with the cloud. Returns {'results': what changed, 'waiting_upload': n, 'problem': str|None}.

        Raises CloudError when the cloud cannot be reached; nothing on the PC is changed then, because the cloud may
        well have published in the meantime.
        """
        now = now or datetime.now(timezone.utc)
        with locked(self.store.base):
            return self._sync(now, upload_budget)

    def _sync(self, now: datetime, upload_budget: float) -> dict:
        store = self.store
        state = read_state(store.base)
        sent: dict = state.get('sent') or {}
        client = self.client
        results: list[dict] = []
        keep: list[str] = []
        to_send: list[tuple[dict, str]] = []
        for job in sorted(self._waiting(), key=lambda j: j['publish_at']):
            record = store.record(job['draft_id'])
            fingerprint = f'{job["publish_at"]}|{record["approved_digest"]}|{self.service.settings.late_grace_minutes}'
            changed = sent.get(job['id']) != fingerprint
            if job['status'] == 'scheduled' and (changed or _stamp(job['publish_at']) <= now + RECHECK_AHEAD):
                try:
                    store.ensure_approved(job['draft_id'])
                    if record['publish_state'] != 'draft':
                        raise ValueError('Bozza già pubblicata, in corso o da verificare')
                except (ValueError, OSError) as exc:
                    # Left out of `keep`, so the cloud drops its copy too.
                    store.end_job(job['id'], 'failed', str(exc))
                    sent.pop(job['id'], None)
                    results.append({'job_id': job['id'], 'draft_id': job['draft_id'], 'status': 'failed', 'error': str(exc)[:500]})
                    continue
            keep.append(job['id'])
            if job['status'] == 'scheduled' and changed:
                to_send.append((job, fingerprint))

        ready, outdated = self._can_send(to_send, keep, results, now)
        started = time.monotonic()
        problem = None
        position = 0
        while True:
            batch: list[tuple[dict, str]] = []
            payloads: list[dict] = []
            while position < len(ready) and len(batch) < BATCH and problem is None:
                if time.monotonic() - started > upload_budget:
                    break
                job, fingerprint = ready[position]
                position += 1
                try:
                    payloads.append(self._payload(job))
                    batch.append((job, fingerprint))
                except Exception as exc:
                    problem = f'Non riesco a caricare i file di un post: {str(exc)[:300]}'
            report = client.sync(payloads, keep)
            for job, fingerprint in batch:
                sent[job['id']] = fingerprint
            state.update({'sent': sent})
            write_state(store.base, state)
            if problem or position >= len(ready) or time.monotonic() - started > upload_budget:
                break

        results += self._apply(report, sent, now)
        waiting_upload = sum(1 for job, fingerprint in to_send if job['id'] in keep and sent.get(job['id']) != fingerprint)
        problem = problem or outdated
        alive = report.get('last_run')
        state.update({'sent': {k: v for k, v in sent.items() if k in set(keep)}, 'last_ok': now.isoformat(),
                      'cloud_last_run': _iso(alive), 'waiting_upload': waiting_upload, 'problem': problem})
        write_state(store.base, state)
        return {'results': results, 'waiting_upload': waiting_upload, 'problem': problem, 'cloud_last_run': _iso(alive)}

    # --- taking back what happened -----------------------------------------------------
    def _apply(self, report: dict, sent: dict, now: datetime) -> list[dict]:
        store = self.store
        results: list[dict] = []
        known = {}
        for row in report.get('jobs') or []:
            known[row['id']] = row
            local = store.job(row['id'])
            if local is None:
                continue
            status, error = row['status'], str(row.get('last_error') or '')
            out = {'job_id': local['id'], 'draft_id': local['draft_id'], 'status': status}
            if status == 'published':
                # The truth wins even over a cancellation that arrived too late.
                if local['status'] != 'published':
                    store.published_elsewhere(local['id'], local['draft_id'], str(row['media_id']),
                                              _iso(row.get('finished_at')) or now.isoformat())
                    results.append({**out, 'media_id': str(row['media_id'])})
                continue
            if local['status'] not in ('scheduled', 'running'):
                continue
            if status in ('missed', 'failed'):
                store.end_job(local['id'], status, error)
                results.append({**out, 'error': error[:500]})
            elif status == 'needs_review':
                store.fail_job(local['id'], error)
                store.fail_publish(local['draft_id'], error)
                results.append({**out, 'error': error[:500]})
            elif status == 'cancelled':
                sent.pop(local['id'], None)             # still queued here: send it again next time
            elif status == 'scheduled' and int(row.get('attempts') or 0) > local.get('attempts', 0):
                store.requeue_job(local['id'], int(row['attempts']), local.get('not_before'), error)
        grace = timedelta(minutes=self.service.settings.late_grace_minutes)
        for job in self._waiting():
            if job['id'] in known:
                continue
            if job['id'] in sent:
                sent.pop(job['id'])                     # the cloud no longer has it: send it again
            elif job['status'] == 'scheduled' and now - _stamp(job['publish_at']) > grace:
                message = 'Il PC non è riuscito a mandarlo al cloud in tempo: non pubblicato. Dagli un nuovo orario.'
                store.end_job(job['id'], 'missed', message)
                results.append({'job_id': job['id'], 'draft_id': job['draft_id'], 'status': 'missed', 'error': message})
        return results

    # --- comment automations ------------------------------------------------------------
    def _switched_on(self) -> list[dict]:
        """Only what the owner activated, with the very content they confirmed, ever reaches the cloud."""
        return [item for item in self.service.automations.list()
                if item['status'] in ('active', 'paused') and item['activated_digest'] == definition_digest(item)]

    def sync_automations(self, now: datetime | None = None, actions: list[dict] | None = None,
                         clear_alert: bool = False) -> dict:
        """Send the switched-on automations and the switches; take back the history. Raises CloudError."""
        now = now or datetime.now(timezone.utc)
        with locked(self.store.base):
            return self._sync_automations(now, actions or [], clear_alert)

    def _sync_automations(self, now: datetime, actions: list[dict], clear_alert: bool) -> dict:
        automations = self.service.automations
        state = read_state(self.store.base)
        known = automations.list()
        if not known and not state.get('automations_sent') and not actions:
            return {'new': []}
        switched_on = self._switched_on()
        if len(switched_on) > MAX_AUTOMATIONS:
            raise CloudError(f'Nel cloud ci stanno al massimo {MAX_AUTOMATIONS} automazioni attive o in pausa')

        # What the PC had already answered goes first, so the cloud never answers the same people again.
        imported = set(state.get('imported') or [])
        for item in switched_on:
            if item['id'] in imported:
                continue
            history = automations.history_for_cloud(item['id'])
            for start in range(0, len(history), HISTORY_BATCH):
                self.client.automations({'answered': history[start:start + HISTORY_BATCH]})
            automations.drop_waiting_for(item['id'], 'AUTOMATION_INACTIVE', now.replace(microsecond=0).isoformat())
            imported.add(item['id'])
            state['imported'] = sorted(imported)
            write_state(self.store.base, state)

        body = {
            'automations': [{
                'id': item['id'], 'digest': item['activated_digest'], 'status': item['status'],
                'activated_at': item['activated_at'], 'restart_at': item['scan_from'],
                'definition': {key: item[key] for key in DEFINITION_FIELDS},
            } for item in switched_on],
            'engine': {'paused': bool(automations.state_get('paused', False)),
                       'max_per_hour': int(automations.state_get('max_per_hour', 100)), 'clear_alert': clear_alert},
            'actions': actions,
            'since': state.get('events_cursor') or [0, 0],
        }
        new: list[dict] = []
        for _ in range(20):
            report = self.client.automations(body)
            for row in report.get('events') or []:
                change = automations.mirror_event(row)
                if change:
                    new.append({**change, 'automation_id': row['automation_id']})
            state['events_cursor'] = report.get('cursor') or [0, 0]
            state['automations_sent'] = True
            write_state(self.store.base, state)
            if not report.get('more'):
                break
            body = {'since': state['events_cursor']}
        for row in report.get('automations') or []:
            automations.mirror_poll(row['id'], row.get('last_polled_at'), row.get('last_poll_error'))
        for key in ('blocked', 'throttled'):
            automations.state_set(key, report.get(key))
        if report.get('last_run'):
            automations.state_set('last_run', report['last_run'])
        return {'new': new, 'blocked': report.get('blocked')}

    # --- the numbers of the published posts ----------------------------------------------
    def sync_insights(self, now: datetime | None = None) -> dict:
        """Tell the cloud which posts are out, take back the readings it made. {'stored': n, 'error': str|None}."""
        with locked(self.store.base):
            return self._sync_insights()

    def _sync_insights(self) -> dict:
        store = self.store
        state = read_state(store.base)
        told: dict = state.get('media_told') or {}
        drafts: dict[str, str] = {}
        news: list[dict] = []
        for post in self.service.measurable_posts():
            drafts[post['media_id']] = post['id']
            done = max((s['milestone'] for s in store.snapshots(post['id'])), default=0)
            if post['media_id'] not in told:
                news.append({'media_id': post['media_id'], 'done': done,
                             'published_at': int(_stamp(post['published_at']).timestamp())})
        stored, error = 0, None
        for _ in range(60):
            batch, news = news[:HISTORY_BATCH], news[HISTORY_BATCH:]
            report = self.client.insights({'media': batch, 'since': state.get('readings_cursor') or 0,
                                           'followers_since': state.get('followers_cursor') or ''})
            told.update({item['media_id']: 1 for item in batch})
            for row in report.get('readings') or []:
                draft = drafts.get(row['media_id'])
                if draft is None or any(s['milestone'] == row['milestone'] for s in store.snapshots(draft)):
                    continue
                store.snapshot_add(draft, row['media_id'], row['taken_at'], int(row['milestone']), float(row['age_hours']),
                                   json.loads(row['metrics']), json.loads(row['unavailable']), json.loads(row['fields']),
                                   row.get('error'))
                stored += 1
                error = error or row.get('error')
            for row in report.get('followers') or []:
                store.account_snapshot_add(row['taken_at'], row['followers'], row.get('media_count'))
                state['followers_cursor'] = row['taken_at']
            state.update({'media_told': told, 'readings_cursor': report.get('cursor') or 0})
            write_state(store.base, state)
            if not news and not report.get('more'):
                break
        return {'stored': stored, 'error': error}

    # --- cancelling --------------------------------------------------------------------
    def cancel(self, job_id: str, now: datetime | None = None) -> None:
        """Cancel in the cloud first, then here: a post shown as cancelled must really not go out."""
        now = now or datetime.now(timezone.utc)
        with locked(self.store.base):
            local = self.store.job(job_id)
            if local is None or local['status'] != 'scheduled':
                raise ValueError('Programmazione non trovata o già in esecuzione')
            keep = [job['id'] for job in self._waiting() if job['id'] != job_id]
            try:
                report = self.client.sync([], keep)
            except CloudError as exc:
                raise ValueError(f'Non ho potuto annullarlo nel cloud, quindi resta programmato. {exc}') from exc
            row = next((r for r in report.get('jobs') or [] if r['id'] == job_id), None)
            if row and row['status'] not in ('cancelled', 'scheduled'):
                state = read_state(self.store.base)
                self._apply(report, state.get('sent') or {}, now)
                raise ValueError('Troppo tardi: il cloud lo sta già pubblicando o l\'ha già fatto. Riapri il post per vedere com\'è andata.')
            self.store.cancel_job(job_id)


def silent(base: Path, now: datetime) -> bool:
    """Has the connection been broken long enough to bother the owner?"""
    state = read_state(base)
    last_ok = state.get('last_ok')
    cloud_run = state.get('cloud_last_run')
    if not last_ok:
        return True
    if now - _stamp(last_ok) > timedelta(hours=1):
        return True
    return bool(cloud_run) and _stamp(last_ok) - _stamp(cloud_run) > SILENT_AFTER
