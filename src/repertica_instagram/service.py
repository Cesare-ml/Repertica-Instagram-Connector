"""Orchestrates draft, preview, approval, R2 image hosting, and Meta publication."""
from __future__ import annotations

from dataclasses import replace
from datetime import datetime,timezone,timedelta
from pathlib import Path
from urllib.request import urlopen
from zoneinfo import ZoneInfo
import json
import os
import re
import shutil
import sys
import time as clock
import uuid

from PIL import Image

from . import __version__
from .settings import Settings
from .store import Store,utc_now
from .automation_store import AutomationStore
from .automation_runner import AutomationRunner
from .render import render_carousel,contact_sheet
from .brand import brand_for
from .media import (VIDEO_SUFFIXES, copy_with_index_first, fit_photos, fit_story, hosted_files, is_video, kind_of,
                    placeholder_cover, probe_video, save_cover, video_problem)
from .meta import MetaAPI,MetaError,MetaNetworkError,MetaPrePublishError
from .r2 import R2Uploader,check_public_hosting
from .importer import (scan_calendar,convert_slides,source_digest,local_instant,parse_hhmm,
                       read_entry,ENTRY_DIR,parse_calendar_index)
from . import analytics
from . import cloud
from .onboarding import read_token_status,write_token_status,auto_refresh_token,read_saved_token
from .validate import validate_caption,validate_public_https_url,parse_datetime,find_placeholders,validate_user_tags

# Unattended scheduler tuning (see README, "Invio programmato").
STALE_RUNNING_MINUTES=40          # longer than the Windows task execution limit
RETRY_DELAYS_MINUTES=(5,15)       # pauses before the 2nd and 3rd attempt
MAX_ATTEMPTS=3
HEARTBEAT_FILE='run-due-heartbeat.txt'
PRIVATE_COPY_NOTICE_FILE='private-copy-notice.txt'
RUN_LOG='logs/run-due.log'
TOKEN_WARN_DAYS=10
TOKEN_NOTICE_DAYS=7               # Unified Login only: toast (at most daily) when the declared end is this near
INSIGHTS_EVERY_MINUTES=60         # how often the runner looks for readings that are due
INSIGHTS_BUDGET_SECONDS=90        # never keep the runner busy longer than this
# How to install the periodic check, as the readiness list suggests it.
SCHEDULER_HINT=('Terminale: ./scripts/install-mac-agent.sh' if sys.platform=='darwin'
                else 'PowerShell: .\\scripts\\install-windows-task.ps1')
TAG_KEY=re.compile(r'[a-z][a-z0-9_]{0,23}\Z')
MAX_TAGS=24
LONG_TAGS=('hypothesis','notes')  # free-text labels; every other label is a short value


def uses_store_python(data_dir:Path|str, *, system:str|None=None, interpreter:str|None=None) -> bool:
    """True for the Microsoft Store build of Python, which keeps whatever is written under AppData in a private copy.

    Every program that uses the same interpreter agrees on where the data is, but nothing else sees it (not
    Explorer, not a backup), and uninstalling Python deletes it. A data folder outside AppData is not affected.
    """
    if (system or os.name)!='nt':
        return False
    where=(interpreter if interpreter is not None else sys.base_prefix+' '+sys.executable).lower()
    return 'windowsapps' in where and 'appdata' in str(data_dir).lower()


def private_copy_of(data_dir:Path|str, *, system:str|None=None, environ=None) -> Path|None:
    """The private copy of this data folder that a packaged Windows app keeps, when one exists.

    A program installed as a Windows package (the Claude desktop app, the Microsoft Store Python, ...) sees
    %LOCALAPPDATA% through a private per-app copy: what it writes there lands in
    %LOCALAPPDATA%\\Packages\\<app>\\LocalCache\\Local\\... and nothing else sees it. The Windows scheduled task and the
    double-click launchers run outside any package, so they look at another (empty) folder and never find the
    drafts; uninstalling the app deletes the copy. A data folder outside %LOCALAPPDATA% is never redirected.
    """
    if (system or os.name)!='nt':
        return None
    env=os.environ if environ is None else environ
    root=env.get('LOCALAPPDATA') or ''
    if not root:
        return None
    try:
        relative=Path(os.path.abspath(data_dir)).relative_to(os.path.abspath(root))
        packages=sorted((Path(root)/'Packages').iterdir())
    except (ValueError,OSError):          # outside AppData, or no packaged app has ever written there
        return None
    for package in packages:
        copy=package/'LocalCache'/'Local'/relative
        if (copy/'repertica.db').is_file():
            return copy
    return None


def slug_of(folder_name:str) -> str:
    """The name part of 'NN_YYYY-MM-DD_name': stays the same when the date changes."""
    match=ENTRY_DIR.fullmatch(folder_name)
    return match.group('slug') if match else folder_name


def select_entries(entries:list[dict], since:str|None=None, until:str|None=None) -> list[dict]:
    """Entries planned between two local dates (YYYY-MM-DD, inclusive). Undated ones only without a filter."""
    for value in (since,until):
        if value is not None:
            try:
                datetime.strptime(value,'%Y-%m-%d')
            except (TypeError,ValueError):
                raise ValueError(f'Data non valida: {value!r} (usa AAAA-MM-GG)') from None
    if not since and not until:
        return entries
    out=[]
    for entry in entries:
        day=(entry['planned_at'] or '')[:10]
        if day and (not since or day>=since) and (not until or day<=until):
            out.append(entry)
    return out


def summarize_schedule(results:list[dict]) -> dict:
    """The outcome of schedule_plan in a few lines instead of one row per post."""
    counts,skipped,errors,queued={},{},[],[]
    for row in results:
        counts[row['result']]=counts.get(row['result'],0)+1
        if row['result'] in ('programmato','verrebbe programmato'):
            queued.append(row['key'])
        elif row['result']=='errore':
            errors.append({'key':row['key'],'reason':row['reason']})
        elif row['result']=='saltato':
            skipped[row['reason']]=skipped.get(row['reason'],0)+1
    return {'counts':counts,'queued':queued,'errors':errors,'skipped_by_reason':skipped}


def summarize_import(results:list[dict]) -> dict:
    """The outcome of import_calendar in a few lines (a 90-day calendar is 270+ rows)."""
    counts={}
    for row in results:
        counts[row['status']]=counts.get(row['status'],0)+1
    notable=[{'key':row['key'],'status':row['status'],'issues':row.get('issues',[])}
             for row in results if row['status'] not in ('imported','unchanged') or row.get('issues')]
    dated=sorted(row['planned_at'] for row in results if row.get('planned_at'))
    return {'total':len(results),'counts':counts,'first_planned_at':dated[0] if dated else None,
            'last_planned_at':dated[-1] if dated else None,'notable':notable[:40],'notable_total':len(notable),
            'next_step':'Nulla è approvato né in coda. Tocca al titolare: repertica-instagram review (approvazione dal terminale), poi schedule-plan.'}


class NotPublishedError(RuntimeError):
    """Raised when a failure provably happened before anything went live on Instagram."""


NOTICES={                         # one line per outcome in the toast the runner shows
    'published':'Pubblicato: {}',
    'missed':'SALTATO, in ritardo: {}',
    'failed':'NON pubblicato (nulla è uscito): {}',
    'needs_review':'DA VERIFICARE sul profilo: {}',
}


class Service:
    def __init__(self,settings:Settings|None=None, meta_factory=MetaAPI,r2_factory=R2Uploader,
                 notifier=None, env_path:Path|None=None, cloud_factory=cloud.CloudClient):
        self.settings=settings or Settings.from_env()
        self.store=Store(self.settings.data_dir)
        self.automations=AutomationStore(self.store)      # comment automations: definitions, history, engine state
        self.meta_factory=meta_factory
        self.r2_factory=r2_factory
        self.cloud_factory=cloud_factory
        # Only the unattended runner sets these. Tests and the MCP server leave them off, so they
        # never show notifications and never rewrite the .env file.
        self.notifier=notifier          # function(title, body) that shows a toast
        self.env_path=env_path          # the .env where the runner may renew the token

    @property
    def tz(self) -> ZoneInfo:
        return ZoneInfo(self.settings.timezone)

    def status(self):
        return {
            'version':__version__, 'meta_configured':self.settings.meta_ready(),
            'r2_configured':self.settings.r2_ready(),
            'expected_username':self.settings.expected_username or None,
            'api_mode':self.settings.api_mode,                    # 'instagram' (Instagram Login) or 'unified'
            'graph_version':self.settings.graph_version,
            'drafts_directory':str(self.store.drafts_dir),
            'scheduler':'Locale: usare Task Scheduler/cron; PC acceso all\'orario programmato',
            'readiness':self.readiness(),
            'no_credentials_exposed':True
        }

    def create_carousel(self, slides:list[dict], caption:str, palette='editorial',size='portrait'):
        caption=validate_caption(caption)
        draft_id=uuid.uuid4().hex[:16]
        folder=self.store.drafts_dir/draft_id
        try:
            look=brand_for(self.settings)
            images,preview=render_carousel(slides,folder,palette=palette,size=size,logo_path=look['logo'],brand=look)
            manifest={
                'id':draft_id,'created_at':utc_now(),'caption':caption,
                'palette':palette,'size':size,'slides':slides,
                'images':images,'preview':preview,
            }
            path=self.store.create(manifest,draft_id)
        except Exception:
            shutil.rmtree(folder,ignore_errors=True)
            raise
        return {
            'id':draft_id,'images':images,'preview':preview,
            'manifest':str(path),'slide_count':len(images),
            'state':'DRAFT; requires local CLI approval before publication',
            'next_step':f'Apri {preview}, poi sul tuo PC esegui: repertica-instagram approve {draft_id}'
        }

    # --- import of finished slides ------------------------------------------------
    def import_carousel(self, slide_files:list[Path], caption:str, notes:str='', source:dict|None=None, user_tags:list[dict]|None=None):
        """Create a draft from ready-made slide images (no text rendering, no cropping)."""
        caption=validate_caption(caption)
        user_tags=validate_user_tags(user_tags,len(slide_files))
        draft_id=uuid.uuid4().hex[:16]
        folder=self.store.drafts_dir/draft_id
        try:
            images,(width,height)=convert_slides([Path(p) for p in slide_files],folder)
            thumbs=[]
            for image in images:
                with Image.open(image) as opened:
                    thumb=opened.convert('RGB'); thumb.thumbnail((320,400),Image.Resampling.LANCZOS)
                    thumbs.append(thumb)
            preview=contact_sheet(thumbs,folder)
            manifest={
                'id':draft_id,'created_at':utc_now(),'caption':caption,
                'palette':None,'size':f'{width}x{height}',
                'slides':[{'layout':'imported','source_file':Path(p).name} for p in slide_files],
                'images':images,'preview':preview,'imported':True,
                'notes':notes,'source':source or {},
            }
            if user_tags:
                manifest['user_tags']=user_tags
            path=self.store.create(manifest,draft_id)
        except Exception:
            shutil.rmtree(folder,ignore_errors=True)
            raise
        return {'id':draft_id,'images':images,'preview':preview,'manifest':str(path),
                'slide_count':len(images),'state':'DRAFT; requires local CLI approval before publication'}

    def import_folder(self, folder:Path):
        """Import one post folder (01.png.. + caption.txt) as a stand-alone draft."""
        entry=read_entry(Path(folder))
        if entry.problems:
            raise ValueError('; '.join(entry.problems))
        return self.import_carousel(entry.slides,entry.caption,entry.notes,
                                    {'folder':entry.name,'source_digest':source_digest(entry.slides,entry.caption,entry.notes,entry.user_tags)},
                                    entry.user_tags)

    # --- posts made in the app ------------------------------------------------------
    def create_post(self, photos:list[Path], caption:str, background:str='paper') -> dict:
        """A draft from the owner's photos: one is a photo post, more are a carousel. Photos are never cropped."""
        caption=validate_caption(caption)
        def build(folder):
            images,(width,height)=fit_photos([Path(p) for p in photos],folder,background)
            return {'images':images,'size':f'{width}x{height}',
                    'slides':[{'layout':'imported','source_file':Path(p).name} for p in photos]}
        return self._create_draft(caption,build,'foto' if len(photos)==1 else 'carosello')

    def create_reel(self, video:Path, caption:str, cover:bytes|None=None) -> dict:
        """A draft from a video. ``cover``: the picture the owner chose; without it Instagram takes a frame."""
        caption=validate_caption(caption)
        video=Path(video)
        if video.suffix.lower() not in VIDEO_SUFFIXES:
            raise ValueError('Per un reel scegli un video MP4 o MOV')
        info=probe_video(video)
        problem=video_problem(info)
        if problem:
            raise ValueError(problem)
        def build(folder):
            target=folder/f'video{video.suffix.lower()}'
            copy_with_index_first(video,target)
            picture=folder/'slide-01.jpg'
            if cover:
                save_cover(cover,picture)
            else:
                placeholder_cover(picture,caption.split('\n',1)[0][:60])
            return {'kind':'reel','video':str(target.resolve()),'cover_chosen':bool(cover),'images':[str(picture.resolve())],
                    'seconds':round(info['seconds'],1),'size':f'{info["width"]}x{info["height"]}','slides':[]}
        return self._create_draft(caption,build,'reel')

    def create_story(self, source:Path, background:str='black') -> dict:
        """A story from one photo or one short video. A story has no text and Instagram removes it after a day."""
        source=Path(source)
        moving=source.suffix.lower() in VIDEO_SUFFIXES
        if moving:
            info=probe_video(source)
            problem=video_problem(info,story=True)
            if problem:
                raise ValueError(problem)
        def build(folder):
            picture=folder/'slide-01.jpg'
            if not moving:
                fit_story(source,picture,background)
                return {'kind':'story','images':[str(picture.resolve())],'size':'1080x1920','slides':[]}
            target=folder/f'video{source.suffix.lower()}'
            copy_with_index_first(source,target)
            placeholder_cover(picture,'Storia')
            return {'kind':'story','video':str(target.resolve()),'images':[str(picture.resolve())],
                    'seconds':round(info['seconds'],1),'size':f'{info["width"]}x{info["height"]}','slides':[]}
        made=self._create_draft('',build,'storia')
        self.store.tags_set(made['id'],{'title':'Storia'})
        return made

    def _create_draft(self, caption:str, build, format_label:str) -> dict:
        draft_id=uuid.uuid4().hex[:16]
        folder=self.store.drafts_dir/draft_id
        try:
            folder.mkdir(parents=True,exist_ok=True)
            parts=build(folder)
            thumbs=[]
            for image in parts['images']:
                with Image.open(image) as opened:
                    thumb=opened.convert('RGB'); thumb.thumbnail((320,400),Image.Resampling.LANCZOS)
                    thumbs.append(thumb)
            manifest={'id':draft_id,'created_at':utc_now(),'caption':caption,'palette':None,**parts,
                      'preview':contact_sheet(thumbs,folder),'notes':'','source':{'made_in_app':True}}
            self.store.create(manifest,draft_id)
        except Exception:
            shutil.rmtree(folder,ignore_errors=True)
            raise
        self.store.tags_set(draft_id,{'format':format_label})
        return {'id':draft_id,'images':parts['images'],'state':'DRAFT; requires approval before publication'}

    def import_calendar(self, root:Path, post_time:str|None=None, tags:dict|None=None):
        """Create (or refresh) one draft per calendar folder and plan its publication instant.

        Re-running is safe: unchanged folders are skipped; a changed folder replaces its
        unpublished draft (the old one is retired, the manual time is kept). Nothing is
        approved or scheduled here. Posts are labelled (title, pillar from CALENDARIO.md plus
        ``tags``: {"01": {"format": "..."}}) without ever overwriting a label set by hand.
        """
        entries=scan_calendar(Path(root))
        index=parse_calendar_index(Path(root))
        tags=tags or {}
        if not isinstance(tags,dict) or any(not isinstance(v,dict) for v in tags.values()):
            raise ValueError('Il file dei tag deve essere un oggetto {"01": {"format": "..."}}')
        use_calendar_hours=(post_time or '').strip().lower() in ('calendar','calendario')
        needs_time=[e for e in entries if not e.problems and e.date and self.store.plan_get(e.key) is None]
        if needs_time:
            if not post_time:
                raise ValueError("Indica l'orario di pubblicazione con --time HH:MM, oppure --time calendario per usare "
                                 "gli orari suggeriti dal CSV del calendario (decisione tua: non lo scelgo io)")
            if use_calendar_hours:
                missing=[e.key for e in needs_time if not index.get(e.name,{}).get('_time')]
                if missing:
                    raise ValueError('Il calendario non indica un orario per: '+', '.join(missing[:6])+(' ...' if len(missing)>6 else '')
                                     +'. Usa --time HH:MM')
            else:
                parse_hhmm(post_time)
        results=[]
        for entry in entries:
            res={'key':entry.key,'folder':entry.name}
            if entry.problems:
                results.append({**res,'status':'invalid','issues':entry.problems}); continue
            digest=source_digest(entry.slides,entry.caption,entry.notes,entry.user_tags)
            existing=self.store.plan_get(entry.key)
            hints={**index.get(entry.name,{}),**({'slot':entry.slot} if entry.slot else {})}
            if existing and existing['source_digest']==digest:
                self._label_import(existing['draft_id'],hints,tags.get(entry.key,{}))
                results.append({**res,'status':'unchanged','draft_id':existing['draft_id'],'planned_at':existing['planned_at']}); continue
            if existing and not entry.nested and slug_of(existing['folder'])!=slug_of(entry.name):
                # Same number, different post (e.g. a second calendar restarting at 01): never overwrite.
                results.append({**res,'status':'invalid','issues':[
                    f'La chiave {entry.key} è già usata dal post "{existing["folder"]}": rinumera la cartella']}); continue
            if existing:
                state=self.store.record(existing['draft_id'])['publish_state']
                if state=='deleted':
                    results.append({**res,'status':'locked','draft_id':existing['draft_id'],
                                    'issues':['L\'avevi eliminato: non lo rimetto']}); continue
                if state!='draft':
                    results.append({**res,'status':'locked','draft_id':existing['draft_id'],
                                    'issues':[f'La sorgente è cambiata ma la bozza è in stato {state}: non reimportata']}); continue
                if self.store.get(existing['draft_id'])['manifest'].get('caption_edited_at'):
                    # The owner reworded it in the app: a re-import must never silently throw that work away.
                    results.append({**res,'status':'locked','draft_id':existing['draft_id'],
                                    'issues':['La sorgente è cambiata ma hai modificato la descrizione a mano: non reimportata. '
                                              "Nell'app premi «Ripristina originale» su questo post e importa di nuovo, "
                                              'oppure ricopia le novità a mano']}); continue
                planned=existing['planned_at']          # keep a time the owner already chose
            else:
                try:
                    hhmm=hints.get('_time') if use_calendar_hours else post_time
                    planned=local_instant(entry.date,hhmm,self.settings.timezone).isoformat() if entry.date else None
                except ValueError as exc:
                    results.append({**res,'status':'invalid','issues':[str(exc)]}); continue
            try:
                created=self.import_carousel(entry.slides,entry.caption,entry.notes,
                    {'calendar_key':entry.key,'folder':entry.name,'source_digest':digest},entry.user_tags)
            except (ValueError,OSError) as exc:
                # One bad post (wrong proportions, caption too long...) must not stop the others.
                results.append({**res,'status':'invalid','issues':[str(exc)]}); continue
            if existing:
                try:
                    waiting=self.store.active_job(existing['draft_id'])
                    if waiting and waiting['status']=='scheduled':
                        self._cancel_job(waiting['id'])
                    self.store.supersede(existing['draft_id'])
                except ValueError as exc:
                    results.append({**res,'status':'locked','draft_id':existing['draft_id'],'issues':[str(exc)]}); continue
            self.store.plan_upsert(entry.key,entry.name,created['id'],planned,digest)
            if existing:
                self.store.tags_copy(existing['draft_id'],created['id'])
            self._label_import(created['id'],hints,tags.get(entry.key,{}))
            results.append({**res,'status':'updated' if existing else 'imported','draft_id':created['id'],
                            'planned_at':planned,'has_notes':bool(entry.notes),
                            'issues':self.approval_blockers(created['id'])})
        return results

    # --- approval -------------------------------------------------------------------
    def approval_blockers(self, draft_id:str) -> list[str]:
        """Reasons a draft must not be approved yet (unfilled placeholders, missing files)."""
        manifest=self.store.get(draft_id)['manifest']
        blockers=[]
        placeholders=find_placeholders(manifest.get('caption',''))
        for slide in manifest.get('slides',[]):
            if isinstance(slide,dict):
                for name in ('eyebrow','title','body'):
                    placeholders+=find_placeholders(str(slide.get(name,'')))
        placeholders=list(dict.fromkeys(placeholders))
        if placeholders:
            blockers.append('segnaposto da completare: '+', '.join(placeholders))
        images=manifest.get('images',[])
        if not 1<=len(images)<=20:
            blockers.append('servono da 1 a 20 immagini')
        needed=[*images,manifest.get('preview','')]
        if kind_of(manifest)=='reel' or manifest.get('video'):
            needed.append(manifest.get('video',''))
        if any(not Path(p).is_file() for p in needed):
            blockers.append('file della bozza mancanti')
        return blockers

    def approve(self, draft_id:str, expected_digest:str|None=None) -> str:
        """Record an owner's approval, optionally bound to the content the app showed."""
        blockers=self.approval_blockers(draft_id)
        if blockers:
            raise ValueError('Approvazione bloccata: '+'; '.join(blockers))
        return self.store.approve(draft_id, expected_digest=expected_digest)

    def get_draft(self,draft_id):
        return self.store.get(draft_id)

    def list_drafts(self, state:str|list|None=None, limit:int=30):
        return self.store.list_drafts(limit,state)

    def drafts_view(self, state:str|list|None=None, limit:int=30) -> dict:
        """For agents: how many drafts per state, and the newest ``limit`` of the chosen state(s)."""
        limit=max(1,min(300,int(limit)))
        counts=self.store.draft_counts()
        total=sum(counts.get(s,0) for s in ([state] if isinstance(state,str) else state)) if state else sum(counts.values())
        drafts=self.store.list_drafts(limit,state)
        return {'total':total,'by_state':counts,'returned':len(drafts),'truncated':total>len(drafts),'drafts':drafts}

    # --- editorial plan -------------------------------------------------------------
    def _local(self, utc_iso:str|None) -> str|None:
        if not utc_iso:
            return None
        return datetime.fromisoformat(utc_iso).astimezone(self.tz).isoformat(timespec='minutes')

    def plan(self, now:datetime|None=None, rich:bool=False) -> list[dict]:
        """Every calendar entry with its real state, in publication order.

        States: blocked, to_approve, approved, scheduled, reschedule_needed, missed, failed,
        needs_review, published. ``rich`` adds what a screen needs (cover picture, text excerpt,
        hand-edited flag); agents and the command line do not get it, to keep their answers small.
        """
        now=now or datetime.now(timezone.utc)
        return [self.plan_entry(row,now,rich) for row in self.store.plan_list()]

    def draft_state(self, draft_id:str, planned_at:str|None) -> dict:
        """The real state of a draft: what the owner still has to do, or what the queue is doing with it.

        ``planned_at``: the instant the calendar plans it for (UTC ISO), or None. A queued job that disagrees
        with it means the date was changed after queueing (``reschedule_needed``).
        """
        record=self.store.record(draft_id)
        job=self.store.active_job(draft_id)
        last=job or self.store.latest_job(draft_id)
        blockers=[]
        state=record['publish_state']
        if state=='draft':
            blockers=self.approval_blockers(draft_id)
            try:
                self.store.ensure_approved(draft_id); approved=True
            except (ValueError,OSError):
                approved=False
            if blockers: state='blocked'
            elif not approved: state='to_approve'
            elif job and job['status']=='scheduled':
                same=planned_at and datetime.fromisoformat(job['publish_at'])==datetime.fromisoformat(planned_at)
                state='scheduled' if same else 'reschedule_needed'
            elif job: state='running'
            elif last and last['status'] in ('missed','failed'): state=last['status']
            else: state='approved'
        elif state=='publishing':
            state='needs_review'
        return {'state':state,'blockers':blockers,'job':job,'last':last,'record':record}

    def plan_entry(self, row:dict, now:datetime, rich:bool=False) -> dict:
        """One calendar row with the real state of its draft (see ``plan``)."""
        found=self.draft_state(row['draft_id'],row['planned_at'])
        manifest=self.store.get(row['draft_id'])['manifest']
        entry={'key':row['entry_key'],'folder':row['folder'],'draft_id':row['draft_id'],
               'planned_at_utc':row['planned_at'],'planned_at':self._local(row['planned_at']),
               'state':found['state'],'blockers':found['blockers'],'notes':manifest.get('notes',''),
               'slides':len(manifest.get('images',[])),'kind':kind_of(manifest),
               'caption_preview':manifest['caption'][:80].replace('\n',' '),
               'job':self._slim_job(found['last']),'last_error':found['record'].get('last_error')}
        entry['past']=bool(row['planned_at']) and datetime.fromisoformat(row['planned_at'])<=now
        if rich:
            entry.update({'edited':bool(manifest.get('caption_edited_at')),'cover':(manifest.get('images') or [None])[0],
                          'caption_head':manifest['caption'][:240]})
        return entry

    @staticmethod
    def _slim_job(job:dict|None) -> dict|None:
        """A job without its image addresses (six long URLs per post add up to hundreds of KB)."""
        if not job:
            return None
        return {key:job.get(key) for key in ('id','status','publish_at','attempts','media_id','last_error')}

    def calendar_mix(self, entries:list[dict]|None=None, now:datetime|None=None) -> dict:
        """Which formats go out at which time of day across the whole calendar (published and still planned).

        Formats and times are planned together; when a format mostly lands at the same hour, no report can say
        whether the format or the hour made the difference. Better to know before approving 270 posts. The hour
        is the planned one (plan-set changes it), the slot name of the folder only stands in for undated posts.
        """
        entries=self.plan(now) if entries is None else entries
        labels=self.store.tags_for(('format','slot'))
        mix={}
        for entry in entries:
            tag=labels.get(entry['draft_id'],{})
            when=entry['planned_at'][11:13]+':00' if entry['planned_at'] else tag.get('slot')
            if tag.get('format') and when:
                slots=mix.setdefault(tag['format'],{})
                slots[when]=slots.get(when,0)+1
        pairs=[(fmt,slot) for fmt,slots in mix.items() for slot,count in slots.items() for _ in range(count)]
        return {'by_format':{fmt:dict(sorted(slots.items())) for fmt,slots in sorted(mix.items())},
                'warnings':analytics.concentration(pairs)}

    def _compact_entry(self, entry:dict, detail:bool) -> dict:
        tags=self.store.tags_get(entry['draft_id'])
        item={'key':entry['key'],'planned_at':entry['planned_at'],'state':entry['state'],'slides':entry['slides'],
              'title':tags.get('title') or entry['caption_preview'],'format':tags.get('format'),
              'has_note':bool(entry['notes']),'blocker':entry['blockers'][0] if entry['blockers'] else None,
              'draft_id':entry['draft_id']}
        if detail:
            item.update({'folder':entry['folder'],'caption_preview':entry['caption_preview'],'notes':entry['notes'],
                         'blockers':entry['blockers'],'tags':tags,'job':entry['job'],'last_error':entry['last_error']})
        return item

    def plan_view(self, since:str|None=None, until:str|None=None, states:str|list|None=None,
                  limit:int=40, detail:bool=False, now:datetime|None=None) -> dict:
        """For agents: a bounded view of the calendar. The whole plan of 270 posts is ~130 KB of JSON.

        ``since``/``until``: local dates YYYY-MM-DD (inclusive); ``states``: only these states.
        ``detail`` adds notes, every blocker, labels and the job to each entry.
        """
        limit=max(1,min(300,int(limit)))
        everything=self.plan(now)
        entries=select_entries(everything,since,until)
        wanted=[states] if isinstance(states,str) else list(states or [])
        if wanted:
            entries=[entry for entry in entries if entry['state'] in wanted]
        def count(rows):
            counts={}
            for row in rows:
                counts[row['state']]=counts.get(row['state'],0)+1
            return dict(sorted(counts.items()))
        shown=[self._compact_entry(entry,detail) for entry in entries[:limit]]
        return {'in_calendar':len(everything),'by_state_all':count(everything),'matching':len(entries),
                'by_state':count(entries),'returned':len(shown),'truncated':len(entries)>len(shown),
                'balance_warnings':self.calendar_mix(everything)['warnings'],'entries':shown}

    def _to_utc(self, value:str) -> datetime:
        """ISO date/time; without an offset it is read in the configured time zone."""
        try:
            parsed=datetime.fromisoformat(value.strip().replace('Z','+00:00'))
        except (ValueError,AttributeError) as exc:
            raise ValueError('Data non valida: usa 2026-12-11T09:00 (fuso configurato) oppure con offset +01:00') from exc
        if parsed.tzinfo is None:
            parsed=parsed.replace(tzinfo=self.tz)
        return parsed.astimezone(timezone.utc)

    def plan_set(self, key:str, when:str) -> dict:
        planned=self._to_utc(when)
        if planned<datetime.now(timezone.utc)+timedelta(seconds=60):
            raise ValueError('Scegli un istante almeno 60 secondi nel futuro')
        self.store.plan_set_time(key,planned.isoformat())
        return {'key':key,'planned_at':self._local(planned.isoformat()),
                'next_step':'Se era già programmato, esegui schedule-plan per riallineare la coda'}

    def plan_swap(self, key_a:str, key_b:str) -> dict:
        """Exchange the planned instants of two posts: reordering the calendar. Both must still be unpublished.

        Nothing is queued or approved here; a post that was already in the queue shows ``reschedule_needed``
        until ``schedule_plan`` realigns it.
        """
        if key_a==key_b:
            raise ValueError('Scegli due post diversi')
        rows=[]
        for key in (key_a,key_b):
            row=self.store.plan_get(key)
            if row is None:
                raise ValueError(f'Voce {key} non trovata')
            if not row['planned_at']:
                raise ValueError(f'La voce {key} non ha una data: programmala prima con una data')
            if self.store.record(row['draft_id'])['publish_state']!='draft':
                raise ValueError(f'Il post {key} è già pubblicato o da verificare: non si sposta')
            rows.append(row)
        soonest=datetime.now(timezone.utc)+timedelta(seconds=60)
        if any(datetime.fromisoformat(row['planned_at'])<soonest for row in rows):
            raise ValueError('Uno dei due orari è già passato: scegli un orario nuovo per quel post invece di scambiarlo')
        new_a,new_b=self.store.plan_swap(key_a,key_b)
        return {'a':{'key':key_a,'planned_at':self._local(new_a)},'b':{'key':key_b,'planned_at':self._local(new_b)}}

    def plan_move(self, key:str, target_key:str) -> dict:
        """Put a post where another one is: the calendar slots (days and hours) stay, the posts take turns.

        This is dragging in the app. Only unpublished posts with a future time take part; every other post keeps
        its slot. Moving the 5th post onto the 2nd makes it the 2nd; the old 2nd, 3rd and 4th each move down one.
        """
        if key==target_key:
            raise ValueError('Scegli un altro post')
        soonest=datetime.now(timezone.utc)+timedelta(seconds=60)
        movable=[row for row in self.store.plan_list()
                 if row['planned_at'] and datetime.fromisoformat(row['planned_at'])>=soonest
                 and self.store.record(row['draft_id'])['publish_state']=='draft']
        keys=[row['entry_key'] for row in movable]
        for wanted in (key,target_key):
            if wanted not in keys:
                raise ValueError(f'Il post {wanted} non si può spostare: è già pubblicato, senza data o con un orario passato')
        slots=[row['planned_at'] for row in movable]
        order=keys[:]
        order.insert(keys.index(target_key),order.pop(keys.index(key)))
        changes={new:slot for new,slot,old in zip(order,slots,keys) if new!=old}
        self.store.plan_assign(changes)
        return {'moved':[{'key':k,'planned_at':self._local(slot)} for k,slot in changes.items()]}

    def set_caption(self, draft_id:str, caption:str, cancel_queue:bool=False) -> dict:
        """Edit a caption by hand (the desktop app). The approval is withdrawn: the owner must approve the post again.

        A post that is already in the queue is taken out of it first, but only when the caller says so
        (``cancel_queue``): the owner must know that editing a queued post stops it from going out.
        """
        if kind_of(self.store.get(draft_id)['manifest'])=='story':
            raise ValueError('Le storie non hanno una descrizione')
        caption=validate_caption(caption)
        if self.store.get(draft_id)['manifest'].get('caption')==caption:
            return {'draft_id':draft_id,'changed':False,'cancelled_job':None,'approval_withdrawn':False}
        was_approved=bool(self.store.record(draft_id)['approved_at'])
        job=self.store.active_job(draft_id)
        if job and job['status']=='running':
            raise ValueError('Il post è in invio in questo momento: riprova tra un minuto')
        if job and not cancel_queue:
            raise ValueError("Il post è in coda: annulla l'invio prima di cambiare la descrizione (poi andrà riapprovato)")
        if job:
            self._cancel_job(job['id'])
        changed=self.store.set_caption(draft_id,caption,utc_now())
        return {'draft_id':draft_id,'changed':changed,'cancelled_job':job['id'] if job and changed else None,
                'approval_withdrawn':bool(changed and was_approved)}

    def plan_shift(self, days:int, from_key:str|None=None, dry_run:bool=False) -> list[dict]:
        """Move every not-yet-published planned post by whole calendar days (same wall time).

        ``dry_run`` only reports what would move, for the owner to look at before it happens.
        """
        if not isinstance(days,int) or days==0 or abs(days)>365:
            raise ValueError('days deve essere un intero diverso da zero (max 365)')
        rows=self.store.plan_list()
        base=None
        if from_key is not None:
            anchor=self.store.plan_get(from_key)
            if anchor is None or not anchor['planned_at']:
                raise ValueError(f'Voce {from_key} non trovata o senza data')
            base=anchor['planned_at']
        moved=[]
        for row in rows:
            if not row['planned_at'] or (base and row['planned_at']<base):
                continue
            if self.store.record(row['draft_id'])['publish_state']!='draft':
                continue
            local=datetime.fromisoformat(row['planned_at']).astimezone(self.tz).replace(tzinfo=None)+timedelta(days=days)
            new=local.replace(tzinfo=self.tz).astimezone(timezone.utc).isoformat()
            if not dry_run:
                self.store.plan_set_time(row['entry_key'],new)
            moved.append({'key':row['entry_key'],'planned_at':self._local(new)})
        return moved

    def schedule_plan(self, dry_run:bool=False, now:datetime|None=None, keys:list[str]|None=None, avoid_collision:bool=False) -> list[dict]:
        """Queue every approved, due-in-the-future calendar entry. Idempotent.

        It never approves anything: entries still waiting for the owner's approval, with
        unfilled placeholders, or already published are reported and left alone. Queueing is
        local (rows in the job table): the slides reach the public hosting only when each
        post is published. ``keys`` limits it to those calendar entries (the ones the owner
        has just approved), so a post cancelled on purpose is not queued again behind their back.
        """
        now=now or datetime.now(timezone.utc)
        out=[]
        for entry in self.plan(now):
            if keys is not None and entry['key'] not in keys:
                continue
            item={'key':entry['key'],'planned_at':entry['planned_at'],'draft_id':entry['draft_id']}
            state=entry['state']
            if not entry['planned_at_utc']:
                out.append({**item,'result':'saltato','reason':'voce senza data (evergreen): programmala a mano con schedule'}); continue
            if state in ('published','needs_review','running'):
                out.append({**item,'result':'saltato','reason':f'stato {state}'}); continue
            if state=='blocked':
                out.append({**item,'result':'saltato','reason':'bloccata: '+'; '.join(entry['blockers'])}); continue
            if state=='to_approve':
                out.append({**item,'result':'saltato','reason':'in attesa della tua approvazione (comando review)'}); continue
            if state=='scheduled':
                out.append({**item,'result':'già programmato'}); continue
            planned=datetime.fromisoformat(entry['planned_at_utc'])
            if planned<now+timedelta(seconds=60):
                out.append({**item,'result':'saltato','reason':'orario già passato: usa plan-set o plan-shift'}); continue
            if dry_run:
                out.append({**item,'result':'verrebbe programmato'}); continue
            try:
                job=entry['job']
                if state=='reschedule_needed' and job and job['status']=='scheduled':
                    self._cancel_job(job['id'])
                done=self.schedule(entry['draft_id'],planned.isoformat(),avoid_collision=True) if avoid_collision else self.schedule(entry['draft_id'],planned.isoformat())
                out.append({**item,'result':'programmato','job_id':done['job_id']})
            except ValueError as exc:
                out.append({**item,'result':'errore','reason':str(exc)})
        return out

    # --- hosting ------------------------------------------------------------------
    def bind_public_urls(self, draft_id: str, public_urls: list[str]):
        """Explicit staging step so URLs are included in human approval digest."""
        manifest = self.store.get(draft_id)['manifest']
        if kind_of(manifest) in ('reel', 'story'):
            raise ValueError('Per reel e storie gli indirizzi li crea il programma: collega Cloudflare R2')
        images = manifest['images']
        if not isinstance(public_urls, list) or len(public_urls) != len(images):
            raise ValueError(f'Servono {len(images)} URL pubblici: uno per slide')
        urls = [validate_public_https_url(url) for url in public_urls]
        self.store.bind_public_urls(draft_id, urls)
        return {'draft_id':draft_id, 'public_urls':urls,
                'state':'DRAFT; link aggiornati, approvazione precedente annullata',
                'next_step':f'Verifica che ogni URL mostri la slide corretta, poi approva di nuovo da terminale: repertica-instagram approve {draft_id}'}

    def ensure_hosting(self, images: list[str], public_urls: list[str]|None, bound_urls: list[str]|None=None):
        if public_urls is not None and public_urls != bound_urls:
            raise ValueError('URL non approvati: configura gli URL nella bozza PRIMA di approvarla con bind-urls')
        urls = bound_urls if public_urls is None else public_urls
        if urls is not None:
            if not isinstance(urls, list) or len(urls) != len(images):
                raise ValueError(f'Servono {len(images)} URL pubblici: uno per slide')
            return [validate_public_https_url(url) for url in urls]
        if not self.settings.r2_ready():
            raise ValueError('Configura Cloudflare R2 (doppio clic su scripts\\Collega-R2.cmd) oppure associa gli URL pubblici prima di approvare la bozza')
        return None

    def check_hosting(self, opener=urlopen) -> dict:
        """Round-trip test of the public image hosting: upload a tiny JPEG, fetch it over
        HTTPS from the public address, delete it. Touches nothing on Instagram."""
        if not self.settings.r2_ready():
            raise ValueError('R2 non configurato: esegui scripts\\Collega-R2.cmd (oppure compila i 5 parametri R2 nel file .env)')
        return check_public_hosting(self.r2_factory(self.settings),self.store.base/'healthcheck.jpg',opener)

    # --- publication ----------------------------------------------------------------
    def publish(self,draft_id:str,public_urls:list[str]|None=None):
        approved=self.store.ensure_approved(draft_id)
        if approved['publish_state'] != 'draft':
            raise ValueError('Bozza già pubblicata, in corso o da verificare')
        if self.cloud_enabled() and self.store.active_job(draft_id):
            raise ValueError("Questo post è in coda nel cloud: annulla l'invio prima di pubblicarlo a mano, altrimenti uscirebbe due volte")
        data=self.store.get(draft_id)['manifest']
        urls=self.ensure_hosting(hosted_files(data),public_urls,data.get('public_urls'))
        user_tags=validate_user_tags(data.get('user_tags'),len(data['images']))
        # Everything up to here, and the next block, cannot put anything on Instagram.
        # A failure there raises NotPublishedError, which is safe to retry later.
        try:
            api=self.meta_factory(self.settings)
            profile=api.check_identity()
            if urls is None:
                urls=self.upload_post(draft_id,data)
        except Exception as exc:
            raise NotPublishedError(f'Nulla è stato inviato a Instagram: {exc}') from exc
        self.store.claim_publish(draft_id)
        try:
            media_id=self._send_to_instagram(api,data,urls,user_tags)
        except MetaPrePublishError as exc:
            self.store.release_publish(draft_id,str(exc))
            raise NotPublishedError(f'Nulla è stato pubblicato (errore nella preparazione dei contenuti Meta): {exc}') from exc
        except Exception as exc:
            self.store.fail_publish(draft_id,str(exc))
            raise RuntimeError('Pubblicazione incerta/interrotta; NON ritentare automaticamente. '+str(exc)) from exc
        self.store.finish_publish(draft_id,media_id)
        return {'state':'published','media_id':media_id,'draft_id':draft_id,
                'account':profile.get('username'),'images':urls}

    def upload_post(self, draft_id:str, manifest:dict) -> list[str]:
        """Put the post's files on the public hosting; their addresses in the order Instagram needs them."""
        uploader=self.r2_factory(self.settings)
        kind=kind_of(manifest)
        urls=[]
        for number,file in enumerate(hosted_files(manifest),1):
            path=Path(file)
            if is_video(path.name):
                urls.append(uploader.upload_video(path,f'instagram/drafts/{draft_id}/video{path.suffix.lower()}'))
            else:
                name={'reel':'cover.jpg','story':'story.jpg'}.get(kind,f'slide-{number:02d}.jpg')
                urls.append(uploader.upload(path,f'instagram/drafts/{draft_id}/{name}'))
        return urls

    @staticmethod
    def _send_to_instagram(api, manifest:dict, urls:list[str], user_tags:list[dict]) -> str:
        kind,caption=kind_of(manifest),manifest['caption']
        tags={'user_tags':user_tags} if user_tags else {}
        if kind=='story':
            return api.publish_story(urls[0],video=is_video(urls[0]))
        if kind=='reel':
            return api.publish_reel(urls[0],caption,cover_url=urls[1] if len(urls)>1 else None)
        if kind=='photo':
            return api.publish_photo(urls[0],caption,**tags)
        return api.publish_carousel(urls,caption,**tags)

    def schedule(self,draft_id,when,public_urls=None,avoid_collision=False):
        self.store.ensure_approved(draft_id)
        if self.store.record(draft_id)['publish_state']!='draft':
            raise ValueError('Bozza non disponibile per programmazione')
        dt=parse_datetime(when)
        if dt < datetime.now(timezone.utc)+timedelta(seconds=60):
            raise ValueError('Programma almeno 60 secondi nel futuro')
        manifest=self.store.get(draft_id)['manifest']
        urls=self.ensure_hosting(hosted_files(manifest),public_urls,manifest.get('public_urls'))
        if not self.settings.meta_ready():
            raise ValueError('Prima configura IG_ACCESS_TOKEN e IG_USER_ID')
        job_id=self.store.schedule(draft_id,dt.isoformat(),urls,avoid_collision=True) if avoid_collision else self.store.schedule(draft_id,dt.isoformat(),urls)
        return {'job_id':job_id,'draft_id':draft_id,'publish_at_utc':dt.isoformat(),
                'status':'scheduled','important':('The PC copies it to the cloud within a few minutes; keep it on until then.' if self.cloud_enabled()
                                          else 'Run-due must execute on an awake PC. Meta is not scheduled natively.')}

    def push_queue(self) -> str|None:
        """Copy the queue to the cloud at once, so the owner can switch the PC off as soon as the app says "in coda".

        None when everything is there (or there is no cloud), otherwise why it is not. The scheduled task tries again.
        """
        if not self.cloud_enabled():
            return None
        try:
            outcome=cloud.CloudLink(self).sync(upload_budget=30)
        except cloud.CloudError as exc:
            return str(exc)
        except Exception as exc:        # the post IS queued: an unexpected failure here must not look like it is not
            return f'{type(exc).__name__}: {str(exc)[:200]}'
        if outcome['problem']:
            return outcome['problem']
        return 'restano immagini da caricare' if outcome['waiting_upload'] else None

    def publish_now(self, draft_id:str, seen_digest:str, now:datetime|None=None) -> dict:
        """The owner pressed "Pubblica subito" on the content they were looking at: queue it for this very moment.

        Nothing is published from here: the same runner as always does it (the cloud within about a minute, or the
        Windows task within five), with the same protections against sending twice.
        """
        now=(now or datetime.now(timezone.utc)).astimezone(timezone.utc).replace(microsecond=0)
        if self.store.record(draft_id)['publish_state']!='draft':
            raise ValueError('Questo post è già uscito, è in invio o va controllato sul profilo')
        if not seen_digest or seen_digest!=self.store.content_digest(draft_id):
            raise ValueError('Il post è cambiato mentre lo guardavi: riaprilo e controllalo di nuovo prima di pubblicare')
        blockers=self.approval_blockers(draft_id)
        if blockers:
            raise ValueError('Non si può pubblicare: '+'; '.join(blockers))
        if not (self.settings.meta_ready() and self.settings.r2_ready()):
            raise ValueError("Instagram o l'hosting delle immagini non sono collegati (vedi Impostazioni)")
        waiting=self.store.active_job(draft_id)
        if waiting and waiting['status']=='running':
            raise ValueError('Il post è in invio in questo momento')
        self.approve(draft_id,expected_digest=seen_digest)
        manifest=self.store.get(draft_id)['manifest']
        urls=self.ensure_hosting(hosted_files(manifest),None,manifest.get('public_urls'))
        if waiting:
            self._cancel_job(waiting['id'])
        job_id=self.store.schedule(draft_id,now.isoformat(),urls)
        # The calendar must show the same moment, or the post would look misaligned and be moved back.
        row=next((r for r in self.store.plan_list() if r['draft_id']==draft_id),None)
        key=row['entry_key'] if row else f'DRAFT-{draft_id}'
        if row:
            self.store.plan_set_time(key,now.isoformat())
        else:
            self.store.plan_upsert(key,'',draft_id,now.isoformat(),f'manual:{draft_id}')
        self.store.tags_set(draft_id,{'fixed_date':'1'})
        result={'draft_id':draft_id,'key':key,'job_id':job_id}
        if not self.cloud_enabled():
            return {**result,'sent':True,'message':'Parte entro 5 minuti: lascia il PC acceso.'}
        try:
            outcome=cloud.CloudLink(self).sync(now,upload_budget=60)
            sent=job_id in (cloud.read_state(self.store.base).get('sent') or {})
            problem=outcome['problem']
        except cloud.CloudError as exc:
            sent,problem=False,str(exc)
        if sent:
            return {**result,'sent':True,'message':'Il cloud lo pubblica entro un minuto circa.'}
        return {**result,'sent':False,
                'message':('Non sono riuscito a passarlo al cloud'+(f' ({problem})' if problem else '')+
                           ". Resta in coda e il PC riprova ogni 5 minuti; se non vuoi più che esca, premi «Annulla l'invio».")}

    def delete_post(self, draft_id:str) -> dict:
        """The owner threw away a post that has not gone out. A queued one leaves the queue first (the cloud's
        copy included: if the cloud cannot be told, nothing is deleted)."""
        if self.store.record(draft_id)['publish_state']!='draft':
            raise ValueError('Si possono eliminare solo i post che non sono ancora usciti')
        waiting=self.store.active_job(draft_id)
        if waiting:
            if waiting['status']=='running':
                raise ValueError('Il post è in invio in questo momento')
            self._cancel_job(waiting['id'])
        self.store.delete_draft(draft_id)
        return {'draft_id':draft_id,'deleted':True}

    def list_scheduled(self, status:str|list|None=None, limit:int=50) -> list[dict]:
        """Compact job rows, jobs still to run first (soonest first), then the history.

        The image addresses stay out: with hundreds of queued posts they would flood the answer.
        """
        keys={row['draft_id']:row['entry_key'] for row in self.store.plan_list()}
        return [{'id':job['id'],'draft_id':job['draft_id'],'key':keys.get(job['draft_id']),
                 'publish_at':job['publish_at'],'publish_at_local':self._local(job['publish_at']),
                 'status':job['status'],'attempts':job.get('attempts',0),'media_id':job['media_id'],
                 'last_error':job['last_error']} for job in self.store.list_jobs(limit=limit,status=status)]

    def jobs_view(self, status:str|list|None=None, limit:int=50) -> dict:
        """For agents: how many jobs per status, and the first ``limit`` of them."""
        limit=max(1,min(500,int(limit)))
        counts=self.store.job_counts()
        total=sum(counts.get(s,0) for s in ([status] if isinstance(status,str) else status)) if status else sum(counts.values())
        jobs=self.list_scheduled(status,limit)
        return {'total':total,'by_status':counts,'returned':len(jobs),'truncated':total>len(jobs),'jobs':jobs}

    def cloud_enabled(self) -> bool:
        return cloud.enabled(self.store.base)

    def _cancel_job(self,job_id:str):
        """Every cancellation goes through here: with the cloud connected it must be confirmed there first."""
        if not self.cloud_enabled():
            self.store.cancel_job(job_id); return
        try:
            cloud.CloudLink(self).cancel(job_id)
        except cloud.CloudError as exc:
            raise ValueError(f'Non ho potuto annullarlo nel cloud, quindi resta programmato. {exc}') from exc

    def cancel_scheduled(self,job_id):
        self._cancel_job(job_id)
        return {'job_id':job_id,'status':'cancelled'}

    def resolve(self, draft_id:str, published:bool, media_id:str|None=None):
        """The owner checked the real profile after a needs_review. Interactive CLI only."""
        self.store.resolve_uncertain(draft_id,published,media_id)
        return {'draft_id':draft_id,'state':'published' if published else 'draft',
                'next_step':None if published else 'Serve una nuova approvazione (review o approve) prima di riprogrammare'}

    # --- labels ---------------------------------------------------------------------
    def _label_import(self, draft_id:str, index_entry:dict, extra:dict):
        labels={k:v for k,v in {**index_entry,**extra}.items() if isinstance(k,str) and TAG_KEY.fullmatch(k) and isinstance(v,str)}
        if labels:
            self.store.tags_set(draft_id,labels,source='import',keep_manual=True)

    def _resolve_ref(self, ref:str) -> str:
        """A calendar key ("07") or a draft id."""
        row=self.store.plan_get(ref)
        if row:
            return row['draft_id']
        self.store.record(ref)          # raises a clear error for an unknown id
        return ref

    def tag_post(self, ref:str, tags:dict) -> dict:
        """Label a post (format, hook, pillar, hypothesis...). An empty value removes a label.

        Labels live outside the approved manifest, so labelling never revokes an approval.
        """
        if not isinstance(tags,dict) or not tags:
            raise ValueError('Indica almeno un tag, per esempio {"format": "expanding-brain"}')
        draft=self._resolve_ref(ref)
        clean={}
        for key,value in tags.items():
            if not isinstance(key,str) or not TAG_KEY.fullmatch(key):
                raise ValueError(f'Nome tag non valido: {key!r} (minuscole, numeri e _, max 24 caratteri)')
            if value is not None and not isinstance(value,str):
                raise ValueError(f'Il valore del tag {key} deve essere un testo')
            limit=600 if key in LONG_TAGS else 120
            if value and len(value)>limit:
                raise ValueError(f'Il tag {key} supera {limit} caratteri')
            clean[key]=(value or '').strip()
        merged={**self.store.tags_get(draft),**{k:v for k,v in clean.items() if v}}
        if len(merged)>MAX_TAGS:
            raise ValueError(f'Al massimo {MAX_TAGS} tag per post')
        self.store.tags_set(draft,clean,source='manual')
        return {'draft_id':draft,'tags':self.store.tags_get(draft)}

    # --- performance ----------------------------------------------------------------
    def measurable_posts(self) -> list[dict]:
        """The published posts that have numbers and comments over time: everything except stories."""
        found=[]
        for record in self.store.published_posts():
            try:
                if kind_of(self.store.get(record['id'])['manifest'])=='story':
                    continue
            except (OSError,ValueError):
                pass
            found.append(record)
        return found

    def _published_inputs(self) -> list[dict]:
        keys={row['draft_id']:row['entry_key'] for row in self.store.plan_list()}
        posts=[]
        for record in self.measurable_posts():
            manifest=self.store.get(record['id'])['manifest']
            tags=self.store.tags_get(record['id'])
            images=manifest.get('images') or []
            posts.append({'draft_id':record['id'],'key':keys.get(record['id']),'media_id':record['media_id'],
                          'published_at':record['published_at'],'caption':manifest['caption'],
                          'slides':len(images),'cover':images[0] if images else None,
                          'title':tags.get('title') or manifest['caption'].split('\n',1)[0][:70]})
        return posts

    def _insights_status(self, now:datetime, ok:bool, error:str|None=None, stored:int=0):
        try:
            (self.store.base/'insights-status.json').write_text(
                json.dumps({'at':now.isoformat(),'ok':ok,'error':error,'stored':stored}),encoding='utf-8')
        except OSError:
            pass

    def sync_insights(self, now:datetime|None=None, force:bool=False, budget_seconds:float|None=None) -> list[dict]:
        """Read Instagram insights for published posts when a reading is due (read-only on Meta).

        One reading per post at each age in ``analytics.MILESTONES`` (24 h, 3 d, 7 d, 14 d, 30 d),
        so posts can be compared at the same age. Needs the ``instagram_business_manage_insights``
        permission. A network failure stores nothing and is retried on the next call; a refusal
        by Meta is stored as an empty reading, so the report can say why there is no data.
        """
        if not self.settings.meta_ready():
            raise ValueError('Collega prima Instagram: repertica-instagram connect')
        now=now or datetime.now(timezone.utc)
        now=now.astimezone(timezone.utc).replace(microsecond=0)
        api=self.meta_factory(self.settings)
        started=clock.monotonic()
        results=[]
        try:
            snaps=self.store.account_snapshots()
            if force or not snaps or now-datetime.fromisoformat(snaps[-1]['taken_at'])>=timedelta(hours=20):
                try:
                    profile=api.profile(fields='followers_count,media_count')
                    followers,count=profile.get('followers_count'),profile.get('media_count')
                    if isinstance(followers,int):
                        self.store.account_snapshot_add(now.isoformat(),followers,count if isinstance(count,int) else None)
                except MetaNetworkError:
                    raise
                except MetaError:
                    pass                      # followers are a nice-to-have; posts matter more
            for post in self._published_inputs():
                if budget_seconds and clock.monotonic()-started>budget_seconds:
                    results.append({'status':'budget_exhausted'}); break
                key=post['key'] or post['draft_id']
                age=(now-datetime.fromisoformat(post['published_at'])).total_seconds()/3600
                due=[m for m in analytics.MILESTONES if m<=age]
                if not due:
                    results.append({'key':key,'status':'waiting','first_reading_in_hours':round(analytics.MILESTONES[0]-age,1)}); continue
                target=max(due)
                done={s['milestone'] for s in self.store.snapshots(post['draft_id'])}
                if target in done and not force:
                    results.append({'key':key,'status':'already_done','milestone':target}); continue
                insights=api.media_insights(post['media_id'])
                fields={k:v for k,v in api.media_fields(post['media_id']).items() if k in ('like_count','comments_count')}
                self.store.snapshot_add(post['draft_id'],post['media_id'],now.isoformat(),target,round(age,2),
                                        insights['values'],insights['unavailable'],fields,insights['error'])
                results.append({'key':key,'status':'stored','milestone':target,'age_hours':round(age,1),
                                'metrics':sorted(insights['values']),'error':insights['error']})
        except MetaNetworkError as exc:
            results.append({'status':'retry_later','error':str(exc)})
        stored=[r for r in results if r['status']=='stored']
        errors=[r['error'] for r in results if r.get('error')]
        self._insights_status(now,ok=not errors,error=errors[0] if errors else None,stored=len(stored))
        return results

    def _sync_insights_quietly(self, now:datetime):
        """Called by run_due: best effort, throttled, and never in the way of a publication."""
        if not self.settings.meta_ready() or not self.store.published_posts():
            return
        marker=self.store.base/'insights-last-run.txt'
        try:
            if now-datetime.fromisoformat(marker.read_text(encoding='utf-8').strip())<timedelta(minutes=INSIGHTS_EVERY_MINUTES):
                return
        except (OSError,ValueError):
            pass
        if self.store.scheduled_before((now+timedelta(minutes=15)).isoformat()):
            return                      # a publication is imminent (or overdue): leave Meta to it
        try:
            marker.write_text(now.isoformat(),encoding='utf-8')
            results=self.sync_insights(now,budget_seconds=INSIGHTS_BUDGET_SECONDS)
        except Exception as exc:
            self._insights_status(now,ok=False,error=str(exc)[:200])
            return
        stored=[r for r in results if r['status']=='stored']
        if stored:
            self._log_run(now,[{'insights_stored':[r['key'] for r in stored]}])

    def performance(self, milestone:int|str='auto') -> dict:
        """Every published post compared at the same age, best first (see analytics)."""
        posts=self._published_inputs()
        snapshots={post['draft_id']:self.store.snapshots(post['draft_id']) for post in posts}
        tags={post['draft_id']:self.store.tags_get(post['draft_id']) for post in posts}
        result=analytics.analyze(posts,snapshots,tags,self.tz,milestone)
        result['posts_published']=len(posts)
        return result

    def post_performance(self, ref:str, milestone:int|str='auto') -> dict:
        """One post: its labels, every reading taken so far and where it ranks."""
        draft=self._resolve_ref(ref)
        record=self.store.record(draft)
        out={'draft_id':draft,'state':record['publish_state'],'media_id':record.get('media_id'),
             'published_at':record.get('published_at'),'tags':self.store.tags_get(draft),
             'readings':self.store.snapshots(draft),'comparison':None}
        perf=self.performance(milestone)
        for position,row in enumerate(perf['rows'],1):
            if row['draft_id']==draft:
                out['comparison']={'rank':position,'of':len(perf['rows']),'milestone_hours':perf['milestone_hours'],**analytics.slim(row)}
        if out['comparison'] is None and record['publish_state']=='published':
            out['comparison']=next((w for w in perf['waiting']+perf['no_data'] if w['key'] in (ref,draft)),None)
        return out

    def report(self, by:list[str]|None=None, milestone:int|str='auto') -> dict:
        """Ranking of formats (and any other label or auto dimension) by viral index."""
        perf=self.performance(milestone)
        rows=perf['rows']
        groups=analytics.grouped(rows,list(by) if by else None)
        return {
            'milestone_hours':perf['milestone_hours'],'provisional':perf['milestone_hours']<analytics.DEFAULT_MILESTONE,
            'posts_published':perf['posts_published'],'posts_compared':len(rows),
            'medians':perf['medians'],'groups':groups,'signals':analytics.signals(groups),
            'top_posts':[analytics.slim(r) for r in rows[:5]],
            'bottom_posts':[analytics.slim(r) for r in rows[-3:]] if len(rows)>5 else [],
            # Hundreds of posts can be waiting for their first reading: name the soonest few, count the rest.
            'waiting':perf['waiting'][:analytics.LISTED],'waiting_total':len(perf['waiting']),
            'no_data':perf['no_data'][:analytics.LISTED],'no_data_total':len(perf['no_data']),
            'caveats':analytics.CAVEATS,
        }

    def brief(self, milestone:int|str='auto') -> dict:
        """Everything an agent needs to design the next carousels from what worked.

        It is evidence and hypotheses to test, never an instruction to publish.
        """
        report=self.report(None,milestone)
        entries=self.plan()
        formats=self.store.tags_for(('format',))
        pending={}
        for entry in entries:
            fmt=formats.get(entry['draft_id'],{}).get('format')
            if entry['state']!='published' and fmt:
                pending[fmt]=pending.get(fmt,0)+1
        measured={g['value'] for g in report['groups'].get('format',[])}
        followers=[{'at':s['taken_at'],'followers':s['followers']} for s in self.store.account_snapshots()]
        return {
            'schema':'repertica.performance_brief.v1',
            'generated_at':datetime.now(timezone.utc).isoformat(timespec='seconds'),
            'measurement_rule':'Condivisioni, salvataggi e nuovi follower per persona raggiunta; i like non pesano. '
                               'viral_index = radice di (copertura/mediana × punteggio/mediana); 1.0 = post tipico.',
            'score_weights':analytics.SCORE_WEIGHTS,
            **report,
            'formats_planned_not_yet_measured':{f:n for f,n in sorted(pending.items()) if f not in measured},
            'calendar_mix':self.calendar_mix(entries),
            'followers_series':followers[-60:],
            'how_to_use':[
                'Parti da signals: double_down sono formati da rifare, test_again da riprovare, retire_candidate da mettere in pausa.',
                'Per fascia, ora, giorno, slide ecc. conta median_vs_format (confronto a parità di formato): l\'indice grezzo mescola l\'effetto del formato con quello dell\'orario.',
                'Se calendar_mix.warnings segnala un formato quasi sempre nella stessa fascia, i suoi risultati non si separano da quelli della fascia: nei prossimi calendari ruota i formati sulle fasce.',
                'Cambia UNA cosa alla volta (formato, gancio, orario) e annota l\'ipotesi con repertica_tag_post (tag hypothesis) prima di creare la bozza.',
                'Non inventare dati su aste, artisti o funzioni: usa solo ciò che è pubblico e confermato.',
                'Ogni nuova bozza richiede l\'approvazione del titolare da terminale: crearla non la pubblica.',
            ],
        }

    # --- unattended runner ----------------------------------------------------------
    def _heartbeat(self, now:datetime):
        try:
            (self.store.base/HEARTBEAT_FILE).write_text(now.isoformat(),encoding='utf-8')
        except OSError:
            pass

    def _warn_private_copy(self, now:datetime):
        """The silent failure: drafts written through an app's private AppData copy, a runner that never sees them.

        One toast a day, because nothing else would tell the owner that the scheduled posts will not go out.
        """
        try:
            if not private_copy_of(self.settings.data_dir):
                return
            marker=self.store.base/PRIVATE_COPY_NOTICE_FILE
            try:
                if now-datetime.fromisoformat(marker.read_text(encoding='utf-8').strip())<timedelta(hours=24):
                    return
            except (OSError,ValueError):
                pass
            marker.write_text(now.isoformat(),encoding='utf-8')
        except OSError:
            return
        self._tell('Repertica Instagram: serve la tua attenzione',
                   "I dati dei post sono in una copia privata di un'altra app: gli invii programmati non partono. "
                   'Doppio clic su Stato.cmd per i dettagli.')

    def _log_run(self, now:datetime, results:list[dict]):
        if not results:
            return
        try:
            log=self.store.base/RUN_LOG
            log.parent.mkdir(parents=True,exist_ok=True)
            with log.open('a',encoding='utf-8') as handle:
                handle.write(json.dumps({'at':now.isoformat(),'results':results},ensure_ascii=False)+'\n')
        except OSError:
            pass

    def run_due(self, now:datetime|None=None):
        """Run by Task Scheduler/cron every few minutes. Never publishes a stale post.

        - a job later than the grace window is closed as 'missed' (the owner decides);
        - a failure that provably sent nothing to Instagram is retried after 5 and 15 minutes;
        - anything uncertain stays needs_review and is NEVER retried automatically.
        """
        # Whole seconds in UTC: job times are stored as ISO strings and compared as text.
        now=(now or datetime.now(timezone.utc)).astimezone(timezone.utc).replace(microsecond=0)
        self._heartbeat(now)
        self._warn_private_copy(now)
        if self.cloud_enabled():
            return self._run_with_cloud(now)
        self.store.recover_stale((now-timedelta(minutes=STALE_RUNNING_MINUTES)).isoformat())
        grace=timedelta(minutes=self.settings.late_grace_minutes)
        results=[]
        while not self.cloud_enabled():      # the cloud may be switched on while this run is going
            job=self.store.claim_due(now.isoformat())
            if job is None:
                break
            due=datetime.fromisoformat(job['publish_at'])
            if now-due>grace:
                late=int((now-due).total_seconds()//60)
                message=f'In ritardo di {late} minuti (limite {self.settings.late_grace_minutes}): non pubblicato. Riprogramma con plan-set e schedule-plan.'
                self.store.end_job(job['id'],'missed',message)
                results.append({'job_id':job['id'],'draft_id':job['draft_id'],'status':'missed','error':message}); continue
            try:
                urls=json.loads(job['public_urls']) if job['public_urls'] else None
                result=self.publish(job['draft_id'],urls)
                self.store.finish_job(job['id'],result['media_id'])
                results.append({'job_id':job['id'],'draft_id':job['draft_id'],'status':'published','media_id':result['media_id']})
            except (NotPublishedError,ValueError) as exc:
                attempts=job.get('attempts',0)+1
                retry_at=now+timedelta(minutes=RETRY_DELAYS_MINUTES[min(attempts-1,len(RETRY_DELAYS_MINUTES)-1)])
                if isinstance(exc,NotPublishedError) and attempts<MAX_ATTEMPTS and retry_at-due<=grace:
                    self.store.requeue_job(job['id'],attempts,retry_at.isoformat(),str(exc))
                    results.append({'job_id':job['id'],'draft_id':job['draft_id'],'status':'retry_scheduled','attempt':attempts,
                                    'retry_at':retry_at.isoformat(),'error':str(exc)[:500]})
                else:
                    self.store.end_job(job['id'],'failed',str(exc))
                    results.append({'job_id':job['id'],'draft_id':job['draft_id'],'status':'failed','error':str(exc)[:500]})
            except Exception as exc:
                self.store.fail_job(job['id'],str(exc))
                results.append({'job_id':job['id'],'draft_id':job['draft_id'],'status':'needs_review','error':str(exc)[:500]})
        self._log_run(now,results)
        self._announce(results)
        self._refresh_token_quietly(now)
        self._run_automations_quietly(now)
        self._sync_insights_quietly(now)
        return results

    def _run_with_cloud(self, now:datetime) -> list[dict]:
        """The cloud publishes; the PC only exchanges the queue with it. It must never publish here."""
        results=[]
        try:
            outcome=cloud.CloudLink(self).sync(now)
            results=outcome['results']
            problem=outcome['problem']
        except Exception as exc:
            problem=str(exc)[:300] if isinstance(exc,cloud.CloudError) else f'{type(exc).__name__}: {str(exc)[:300]}'
            state=cloud.read_state(self.store.base)
            cloud.write_state(self.store.base,{**state,'problem':problem})
        self._log_run(now,results+([{'cloud_problem':problem}] if problem else []))
        self._announce(results)
        if cloud.silent(self.store.base,now) or problem:
            self._warn_cloud(now,problem)
        self._refresh_token_quietly(now)
        self._automations_with_cloud(now)
        self._insights_with_cloud(now)
        return results

    def _insights_with_cloud(self, now:datetime):
        """The cloud reads the numbers; the PC only collects them."""
        try:
            outcome=cloud.CloudLink(self).sync_insights(now)
        except cloud.CloudError as exc:
            if exc.status==404:          # a cloud activated before it could read numbers: the PC goes on doing it
                self._sync_insights_quietly(now)
            return
        except Exception as exc:
            self._log_run(now,[{'insights_failed':f'{type(exc).__name__}: {str(exc)[:300]}'}])
            return
        self._insights_status(now,ok=not outcome['error'],error=outcome['error'],stored=outcome['stored'])

    def _automations_with_cloud(self, now:datetime):
        runner=AutomationRunner(self)
        try:
            runner.tell_news(cloud.CloudLink(self).sync_automations(now),now)
            runner.refresh_catalog(now)
        except Exception as exc:
            self._log_run(now,[{'automations_failed':f'{type(exc).__name__}: {str(exc)[:300]}'}])

    def push_automations(self, clear_alert:bool=False, actions:list|None=None):
        """After the owner changes something about the automations: the cloud must know at once."""
        if not self.cloud_enabled():
            return
        try:
            cloud.CloudLink(self).sync_automations(clear_alert=clear_alert,actions=actions)
        except cloud.CloudError as exc:
            raise ValueError('Salvato sul PC, ma il cloud non l\'ha ancora ricevuto: lì tutto continua come prima '
                             f'finché non torna il collegamento (il PC riprova ogni 5 minuti). {exc}') from exc

    def _warn_cloud(self, now:datetime, problem:str|None):
        """At most one toast a day, and only after an hour without a good exchange: a short outage is nothing."""
        state=cloud.read_state(self.store.base)
        since=state.get('trouble_since')
        if not since:
            cloud.write_state(self.store.base,{**state,'trouble_since':now.isoformat()}); return
        warned=state.get('warned_at')
        if now-datetime.fromisoformat(since)<timedelta(hours=1) or (warned and now-datetime.fromisoformat(warned)<timedelta(hours=24)):
            return
        cloud.write_state(self.store.base,{**state,'warned_at':now.isoformat()})
        self._tell('Repertica Instagram: serve la tua attenzione',
                   'Il collegamento con il cloud ha un problema. '+(problem or "Apri l'app per i dettagli."))

    def _run_automations_quietly(self, now:datetime):
        """Comment automations the owner activated in the app: after the posts, and never in their way.

        Anything unexpected is written to the run log and swallowed: a failing automation must not stop a publication.
        """
        try:
            summary=AutomationRunner(self).run(now)
        except Exception as exc:
            error=f'{type(exc).__name__}: {str(exc)[:300]}'
            try:
                self.automations.state_set('last_run',{'at':now.isoformat(),'error':error})
            except Exception:
                pass
            self._log_run(now,[{'automations_failed':error}])
            return
        if summary and any(summary.get(key) for key in ('new','sent','replied','failed','uncertain')):
            self._log_run(now,[{'automations':summary}])

    def log_failure(self, error:BaseException):
        """The runner has no window: an unexpected crash must at least leave a line to read."""
        self._log_run(datetime.now(timezone.utc).replace(microsecond=0),
                      [{'status':'runner_crashed','error':f'{type(error).__name__}: {str(error)[:300]}'}])

    def _tell(self, title:str, body:str):
        """A toast for the owner; best effort, never in the way of the work."""
        if not self.notifier:
            return
        try:
            self.notifier(title,body)
        except Exception:
            pass

    def _post_label(self, draft_id:str|None, keys:dict) -> str:
        if not draft_id:
            return 'un post'
        try:
            tags=self.store.tags_get(draft_id)
            title=tags.get('title') or self.store.get(draft_id)['manifest']['caption'].split('\n',1)[0]
        except Exception:
            title=''
        key=keys.get(draft_id)
        return ' · '.join(part for part in (key,title[:60]) if part) or draft_id

    def _announce(self, results:list[dict]):
        """One toast per run, and only when there is something to tell: a post went out or needs the owner."""
        if not self.notifier:
            return
        notable=[row for row in results if row.get('status') in NOTICES]
        if not notable:
            return
        try:
            keys={row['draft_id']:row['entry_key'] for row in self.store.plan_list()}
            lines=[NOTICES[row['status']].format(self._post_label(row.get('draft_id'),keys)) for row in notable]
            needs_you=any(row['status']!='published' for row in notable)
        except Exception:
            return
        self._tell('Repertica Instagram: serve la tua attenzione' if needs_you else 'Repertica Instagram',' | '.join(lines))

    def _refresh_token_quietly(self, now:datetime):
        """Renew the 60-day token before it runs out (only the unattended runner does this)."""
        if self.settings.api_mode=='unified':
            self._remind_token_expiry(now)      # nothing to renew: a system user token is replaced by the owner
            return
        if not self.env_path:
            return
        try:
            outcome=auto_refresh_token(self.settings,self.env_path,now=now,api_factory=self.meta_factory)
        except Exception:
            return
        if not outcome:
            return
        if outcome['refreshed']:
            fresh=read_saved_token(self.env_path)
            if fresh:
                self.settings=replace(self.settings,access_token=fresh)      # the rest of this run uses it too
            self._log_run(now,[{'token_refreshed_until':outcome['expires_at']}])
            return
        self._log_run(now,[{'token_refresh_failed':outcome['error']}])
        # A hiccup is retried in a few hours without bothering anyone. Tell the owner only when waiting
        # cannot help (expired, or the token does not come from .env) or when it is about to run out.
        try:
            left=(datetime.fromisoformat(read_token_status(self.settings)['expires_at'])-now).days
        except (KeyError,ValueError,TypeError):
            left=None
        if outcome.get('expired') or outcome.get('stuck') or (left is not None and left<7):
            self._tell('Repertica Instagram: serve la tua attenzione',
                       'Token Instagram: '+outcome['error']+' Dal tuo terminale: repertica-instagram connect')

    def _remind_token_expiry(self, now:datetime):
        """Unified Login: the program cannot renew the token, so tell the owner before the posts stop.

        The end date is the one the owner declared at ``connect``. One toast a day, from 7 days before until
        it is replaced (``connect`` forgets the old date and the reminder).
        """
        try:
            status=read_token_status(self.settings)
            if not status.get('expires_at'):
                return
            ends=datetime.fromisoformat(status['expires_at'])
            left=(ends-now).days
            if left>=TOKEN_NOTICE_DAYS:
                return
            last=status.get('expiry_notice_at')
            if last and now-datetime.fromisoformat(last)<timedelta(hours=24):
                return
            write_token_status(self.settings,expiry_notice_at=now.isoformat())
        except (KeyError,ValueError,TypeError,OSError):
            return
        when=('è scaduto: gli invii sono fermi' if ends<=now else 'scade entro 24 ore' if left<1
              else f'scade tra {left} giorn'+('o' if left==1 else 'i'))
        self._tell('Repertica Instagram: serve la tua attenzione',
                   f'Il token Instagram {when}. Genera un token nuovo su Meta e riesegui '
                   'Collega-Instagram.cmd (o: repertica-instagram connect) dal tuo terminale.')

    # --- readiness ------------------------------------------------------------------
    def readiness(self, now:datetime|None=None, entries:list[dict]|None=None) -> dict:
        """Offline checklist: what is still missing before scheduled posts can go out.

        ``entries``: the calendar plan, when the caller already has it (computing it reads every draft).
        """
        now=now or datetime.now(timezone.utc)
        checks=[]
        def add(check_id,status,detail,action=None):
            checks.append({'id':check_id,'status':status,'detail':detail,'action':action})
        s=self.settings
        copy=private_copy_of(s.data_dir)
        if copy:
            add('data','fail',f"I dati del programma sono nella copia privata di un'altra app ({copy}): l'attività di Windows e i "
                'doppi clic guardano un\'altra cartella e non pubblicherebbero nulla',
                'Imposta REPERTICA_DATA_DIR nel file .env su una cartella fuori da AppData (per esempio '
                'D:\\Repertica-Instagram-dati), rifai lì l\'importazione del calendario e le approvazioni '
                '(spostare i file non basta: contengono percorsi assoluti): vedi docs/MANUALE.md')
        if s.meta_ready() and s.expected_username:
            add('instagram','ok',f'Account collegato: @{s.expected_username}')
        else:
            add('instagram','fail','Nessun account Instagram collegato','Dal tuo terminale: repertica-instagram connect')
        token=read_token_status(s)
        unified=s.api_mode=='unified'      # Unified Login: a system user token, its lifetime is set on Meta
        if token.get('expires_at'):
            days=(datetime.fromisoformat(token['expires_at'])-now).days
            if days<0: add('token','fail','Token scaduto','Genera un nuovo token e riesegui connect')
            elif days<TOKEN_WARN_DAYS:
                add('token','warn',f'Il token scade tra {days} giorni',
                    'Genera un token nuovo su Meta e riesegui connect' if unified else 'Dal tuo terminale: repertica-instagram refresh-token')
            else: add('token','ok',f'Token valido ancora circa {days} giorni')
        elif unified and token.get('no_expiry'):
            add('token','ok','Token del login unificato senza scadenza dichiarata')
        elif unified and s.meta_ready():
            add('token','warn','Scadenza del token non dichiarata: se Meta ne ha impostata una, a quella data gli invii si fermano',
                "Riesegui connect e indica la scadenza che l'anteprima della configurazione mostra su Meta")
        elif s.meta_ready():
            add('token','warn','Scadenza del token non verificata (i token durano 60 giorni)','Dal tuo terminale: repertica-instagram refresh-token')
        if s.r2_ready():
            add('hosting','ok','Cloudflare R2 configurato','Verifica reale: repertica-instagram doctor --hosting')
        else:
            add('hosting','fail','Hosting pubblico delle immagini non configurato (R2)',
                'Doppio clic su scripts\\Collega-R2.cmd: ti guida e prova il caricamento vero')
        jobs=self.store.list_jobs(limit=1,status='scheduled')
        beat=None
        try:
            beat=datetime.fromisoformat((self.store.base/HEARTBEAT_FILE).read_text(encoding='utf-8').strip())
        except (OSError,ValueError):
            pass
        if beat and now-beat<=timedelta(minutes=20):
            add('scheduler','ok',f'Controllo periodico attivo (ultimo giro {int((now-beat).total_seconds()//60)} minuti fa)')
        elif jobs:
            add('scheduler','fail','Ci sono invii programmati ma il controllo periodico non gira',
                SCHEDULER_HINT)
        else:
            add('scheduler','warn','Controllo periodico mai eseguito',SCHEDULER_HINT)
        if self.cloud_enabled():
            state=cloud.read_state(self.store.base)
            if state.get('problem') or cloud.silent(self.store.base,now):
                add('cloud','warn','Pubblicazione nel cloud: il PC non riesce a parlarci'+(f' ({state["problem"]})' if state.get('problem') else ''),
                    'Controlla la connessione; se continua, ripeti scripts\\Attiva-Cloud.cmd')
            elif state.get('waiting_upload'):
                add('cloud','warn',f'{state["waiting_upload"]} post ancora da copiare nel cloud: lascia il PC acceso qualche minuto')
            else:
                add('cloud','ok','Pubblica il cloud: post e risposte partono anche a PC spento. '
                    'Ogni post viene copiato lì appena lo approvi.')
        if self.store.published_posts():
            try:
                status=json.loads((self.store.base/'insights-status.json').read_text(encoding='utf-8'))
            except (OSError,ValueError):
                status={}
            if status.get('ok') is False:
                add('insights','warn',f'Ultima lettura degli insight non riuscita: {status.get("error")}',
                    f'Il token deve includere {"instagram_manage_insights" if unified else "instagram_business_manage_insights"}: '
                    'genera un token nuovo e riesegui connect')
            elif status.get('at'):
                add('insights','ok','Lettura degli insight attiva')
            else:
                add('insights','warn','Insight non ancora letti dopo la prima pubblicazione','repertica-instagram sync-insights')
        uncertain=self.store.drafts_in_states(('needs_review','publishing'))      # all of them, whatever the archive size
        if uncertain:
            add('review','fail',f'{len(uncertain)} bozza/e da verificare sul profilo','repertica-instagram resolve ID_BOZZA')
        if uses_store_python(self.settings.data_dir):
            add('python','warn','Questo è il Python del Microsoft Store: i dati finiscono in una copia privata di AppData, '
                'invisibile a Esplora file e ai backup, e spariscono se lo disinstalli',
                'Ricrea .venv con il Python di python.org (py -3.12 -m venv .venv --clear), oppure imposta REPERTICA_DATA_DIR in .env')
        counts={}
        for entry in (self.plan(now) if entries is None else entries):
            counts[entry['state']]=counts.get(entry['state'],0)+1
        blocking=[c for c in checks if c['status']=='fail']
        return {'ready_for_scheduled_posts':not blocking,'checks':checks,'plan':counts}

    def meta(self):
        return self.meta_factory(self.settings)
