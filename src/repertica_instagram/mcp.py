"""Dependency-light MCP stdio server (JSON-RPC 2.0) for Codex and Claude Code.

One JSON object per line, as required by the MCP stdio transport. No stdout logs.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any
from .service import Service, summarize_import, summarize_schedule
from . import __version__
from .validate import validate_media_id


SLIDE_SCHEMA={
    'type':'object',
    'properties':{
        'layout':{'type':'string','enum':['cover','content','quote','artwork','cta']},
        'eyebrow':{'type':'string','description':'Optional small editorial label'},
        'title':{'type':'string','maxLength':220},
        'body':{'type':'string','maxLength':1200},
        'image_path':{'type':'string','description':'Local absolute path to REAL artwork photo for artwork layout'},
    },'required':['title']
}


def schema(props,required=None):
    return {'type':'object','properties':props,'required':required or [],'additionalProperties':False}


def tool(name,title,description,props=None,required=None,*,read_only=False,destructive=False,idempotent=False,open_world=False):
    """One MCP tool with its annotations, so a client can tell reads from writes."""
    return {'name':name,'title':title,'description':description,'inputSchema':schema(props or {},required),
            'annotations':{'readOnlyHint':read_only,'destructiveHint':False if read_only else destructive,
                           'idempotentHint':read_only or idempotent,'openWorldHint':open_world}}


MILESTONE={'type':'string','enum':['auto','24','72','168','336','720'],
           'description':'Age in hours at which posts are compared (168 = 7 days, the default rule). auto = 168, or the latest age most posts have reached.'}
TAGS={'type':'object','additionalProperties':{'type':'string','maxLength':600},'minProperties':1,'maxProperties':24,
      'description':'Label name (lowercase letters, digits, _) -> value. Examples: format, hook, pillar, hypothesis. An empty value removes the label.'}

# Done only by the owner, at the keyboard. They are deliberately NOT tools.
HUMAN_ONLY=('connect','connect-r2','refresh-token','review','approve','resolve','cloud-setup','cloud-off','add-account')

TOOLS=[
    # --- diagnostics and reading Instagram (read-only) ---------------------------------
    tool('repertica_instagram_status','Connector status','Diagnostic: Instagram/R2 setup, local folders, scheduling state and the readiness checklist; never exposes credentials.',
         read_only=True),
    tool('repertica_instagram_profile','Instagram profile','Read connected Instagram profile metrics and verify which account is connected.',
         read_only=True,open_world=True),
    tool('repertica_instagram_recent_posts','Recent Instagram posts','Read recent Instagram media to plan Repertica content.',
         {'limit':{'type':'integer','minimum':1,'maximum':30}},read_only=True,open_world=True),
    tool('repertica_instagram_comments','Post comments','Read comments for an Instagram media numeric ID.',
         {'media_id':{'type':'string'},'limit':{'type':'integer','minimum':1,'maximum':50}},['media_id'],read_only=True,open_world=True),
    tool('repertica_instagram_insights','Raw media insights','Read supported Instagram media insights for one post. Availability depends on Meta permissions and post type. For comparisons use repertica_performance_report.',
         {'media_id':{'type':'string'},'metrics':{'type':'array','items':{'type':'string'},'minItems':1,'maxItems':8}},['media_id','metrics'],
         read_only=True,open_world=True),
    # --- performance: which formats spread (read) ---------------------------------------
    tool('repertica_performance_report','Format performance report','READ-ONLY. Which carousels and which formats performed best, compared at the same age (default 7 days) by shares, saves and new followers per person reached (likes do not count). Groups by your labels (format, hook, pillar...) and by weekday, hour, slide count, caption length and call to action. Returns signals (double_down / test_again / retire_candidate) with sample sizes and confidence: hypotheses, not proof.',
         {'by':{'type':'array','items':{'type':'string'},'maxItems':8,'description':'Labels or auto dimensions to group by; omit for all'},'milestone':MILESTONE},
         read_only=True),
    tool('repertica_post_performance','One post performance','READ-ONLY. Labels, every insight reading taken so far and the rank of one post (calendar key such as "07", or draft id).',
         {'ref':{'type':'string'},'milestone':MILESTONE},['ref'],read_only=True),
    tool('repertica_performance_brief','Brief for new carousels','READ-ONLY. Evidence pack to design the next carousels: ranking, signals, formats planned but not yet measured, follower trend, caveats and how to use them. Start here before proposing new formats.',
         {'milestone':MILESTONE},read_only=True),
    # --- performance: collect and label (write) -----------------------------------------
    tool('repertica_sync_insights','Read insights from Instagram','Reads Instagram insights of published posts when a reading is due (24 h, 3, 7, 14, 30 days after publication) and stores them locally. Read-only on Meta; also done automatically by the scheduled runner. force=true takes a new reading even if one exists.',
         {'force':{'type':'boolean'}},idempotent=True,open_world=True),
    tool('repertica_tag_post','Label a post','Add, change or remove labels on a post (calendar key or draft id): format, hook, pillar, hypothesis... Labels are what the report groups by. Labelling does NOT change the approved content or revoke an approval.',
         {'ref':{'type':'string'},'tags':TAGS},['ref','tags'],idempotent=True),
    # --- drafts and calendar (write) ----------------------------------------------------
    tool('repertica_create_carousel','Create carousel draft','Create 2–20 editorial 1080px JPEG slides from text and optional REAL artwork photos. Outputs contact sheet preview and immutable draft. NO publishing.',
         {'slides':{'type':'array','items':SLIDE_SCHEMA,'minItems':2,'maxItems':20},
          'caption':{'type':'string','maxLength':2200},
          'palette':{'type':'string','enum':['editorial','dark','forest','light']},
          'size':{'type':'string','enum':['portrait','square']}},['slides','caption']),
    tool('repertica_import_folder','Import one finished post','Create a draft from a local folder with ready-made slides (01.png, 02.png...) and caption.txt. No text rendering, no cropping. NO publishing; the owner must still approve it at the terminal.',
         {'path':{'type':'string','description':'Absolute path of the post folder'}},['path']),
    tool('repertica_import_calendar','Import a calendar folder','Create (or refresh) one draft per post folder of a Studio calendar (NN_YYYY-MM-DD_name) and plan each one. Re-running is safe; changed unpublished posts are replaced, published ones are never touched. Titles and pillars come from CALENDARIO.md; tags adds labels per post key. Nothing is approved or scheduled.',
         {'path':{'type':'string','description':'Absolute path of the calendar folder'},
          'time':{'type':'string','description':'HH:MM publication time in the owner time zone; required the first time dated posts are imported. Ask the owner, do not choose it.'},
          'tags':{'type':'object','additionalProperties':{'type':'object','additionalProperties':{'type':'string'}},
                  'description':'{"01": {"format": "expanding-brain"}} labels by post key'}},['path'],idempotent=True),
    tool('repertica_bind_public_urls','Bind public image URLs','Bind HTTPS JPEG URLs to a draft BEFORE local human approval. Invalidates any previous approval; never publishes.',
         {'draft_id':{'type':'string'},'public_urls':{'type':'array','items':{'type':'string','format':'uri'},'minItems':2,'maxItems':20}},['draft_id','public_urls'],
         idempotent=True),
    tool('repertica_list_drafts','List drafts','READ-ONLY. Counts of drafts per state and the newest ones (default 30, max 300), optionally only one state. For calendar posts prefer repertica_calendar_plan.',
         {'state':{'type':'string','enum':['draft','publishing','published','needs_review','superseded']},
          'limit':{'type':'integer','minimum':1,'maximum':300}},read_only=True),
    tool('repertica_get_draft','Read a draft','Read draft manifest and local preview path.',{'draft_id':{'type':'string'}},['draft_id'],read_only=True),
    tool('repertica_calendar_plan','Editorial calendar','READ-ONLY. Editorial calendar, compact and bounded: counts per state for the whole calendar and the matching posts (key, planned time, state, title, format, first blocker, whether a note must be read first). Filter by local dates (since/until, YYYY-MM-DD), state and limit (default 40, max 300); detail=true adds notes, all blockers, labels and the job. 270 posts do not fit in one answer: page through with since/until.',
         {'since':{'type':'string','description':'First local date, YYYY-MM-DD'},'until':{'type':'string','description':'Last local date, YYYY-MM-DD'},
          'state':{'type':'array','items':{'type':'string','enum':['blocked','to_approve','approved','scheduled','reschedule_needed','running','missed','failed','needs_review','published']}},
          'limit':{'type':'integer','minimum':1,'maximum':300},'detail':{'type':'boolean'}},read_only=True),
    tool('repertica_plan_set','Move one planned post','Change the planned publication instant of one calendar post (ISO date-time; owner time zone if no offset). Run repertica_schedule_plan afterwards to realign the queue.',
         {'key':{'type':'string','description':'Calendar key, e.g. "07" or "BONUS-A"'},'when':{'type':'string','description':'e.g. 2026-12-11T09:00'}},['key','when'],idempotent=True),
    tool('repertica_plan_shift','Shift the calendar','Move every not-yet-published planned post by whole days, keeping the wall-clock time (e.g. after a pause). from_key limits it to that post and the ones after it.',
         {'days':{'type':'integer','minimum':-365,'maximum':365},'from_key':{'type':'string'}},['days']),
    tool('repertica_schedule_plan','Queue approved posts','Queue every APPROVED calendar post at its planned time. Idempotent and local: it only stores the jobs (the slides are uploaded to the public hosting when each post is published). Never approves anything: posts waiting for the owner, with placeholders or already published are left alone. dry_run=true only reports. Returns a summary (counts, queued keys, errors, reasons for skipped posts).',
         {'dry_run':{'type':'boolean'}},idempotent=True),
    # --- publishing (only after the owner approved at the terminal) ---------------------
    tool('repertica_publish_carousel','Publish NOW (live)','PUBLISH LIVE (photo, carousel or reel) to Instagram only AFTER explicit owner request and local terminal approval. For external JPEG URLs use repertica_bind_public_urls BEFORE approval; URL substitution at publish is disabled.',
         {'draft_id':{'type':'string'}},['draft_id'],destructive=True,open_world=True),
    tool('repertica_schedule_carousel','Schedule one post','Schedule an APPROVED carousel for the future on this computer. Requires local Task Scheduler or cron run-due every 5 minutes, awake PC and valid Meta token. No pre-creation of short-lived Meta containers.',
         {'draft_id':{'type':'string'},'publish_at':{'type':'string','description':'ISO 8601 with timezone (e.g. 2026-12-10T18:00:00+01:00)'}},['draft_id','publish_at'],open_world=True),
    tool('repertica_scheduled_posts','Scheduled jobs','READ-ONLY. Local publication jobs: counts per status and the first ones (default 50, max 500), jobs still to run first (soonest), then the history (latest first). Optionally only one status.',
         {'status':{'type':'string','enum':['scheduled','running','published','needs_review','missed','failed','cancelled']},
          'limit':{'type':'integer','minimum':1,'maximum':500}},read_only=True),
    tool('repertica_cancel_scheduled','Cancel a scheduled job','Cancel a scheduled job (only if not already running).',
         {'job_id':{'type':'string'}},['job_id'],destructive=True,idempotent=True),
    tool('repertica_instagram_reply_comment','Reply to a comment','Reply to a comment ONLY on explicit user request, with REPERTICA_ALLOW_REPLIES=1 and confirm_reply=true.',
         {'comment_id':{'type':'string'},'message':{'type':'string'},'confirm_reply':{'type':'boolean'}},['comment_id','message','confirm_reply'],
         destructive=True,open_world=True),
]


def _milestone(args:dict):
    value=args.get('milestone','auto')
    if value=='auto':
        return 'auto'
    try:
        value=int(value)
    except (TypeError,ValueError):
        raise ValueError('milestone: auto oppure 24, 72, 168, 336, 720') from None
    if value not in (24,72,168,336,720):
        raise ValueError('milestone: auto oppure 24, 72, 168, 336, 720')
    return value


def _local_dir(value) -> Path:
    if not isinstance(value,str) or not value.strip():
        raise ValueError('Indica il percorso assoluto di una cartella')
    path=Path(value).expanduser()
    if not path.is_absolute() or not path.is_dir():
        raise ValueError('Il percorso deve essere una cartella esistente, in forma assoluta')
    return path


def tool_dispatch(name: str, args: dict, service:Service):
    if name=='repertica_instagram_status': return service.status()
    if name=='repertica_instagram_profile': return service.meta().profile()
    if name=='repertica_instagram_recent_posts': return service.meta().recent_media(args.get('limit',12))
    if name=='repertica_instagram_comments': return service.meta().comments(args['media_id'],args.get('limit',25))
    if name=='repertica_instagram_insights': return service.meta().insights(args['media_id'],args['metrics'])
    if name=='repertica_instagram_reply_comment':
        if args.get('confirm_reply') is not True: raise ValueError('Conferma esplicita necessaria per rispondere')
        return service.meta().reply_comment(args['comment_id'],args['message'])
    if name=='repertica_performance_report': return service.report(args.get('by'),_milestone(args))
    if name=='repertica_post_performance': return service.post_performance(args['ref'],_milestone(args))
    if name=='repertica_performance_brief': return service.brief(_milestone(args))
    if name=='repertica_sync_insights': return service.sync_insights(force=args.get('force') is True)
    if name=='repertica_tag_post': return service.tag_post(args['ref'],args['tags'])
    if name=='repertica_create_carousel':
        return service.create_carousel(args['slides'],args['caption'],args.get('palette','editorial'),args.get('size','portrait'))
    if name=='repertica_import_folder': return service.import_folder(_local_dir(args['path']))
    if name=='repertica_import_calendar':
        return summarize_import(service.import_calendar(_local_dir(args['path']),args.get('time'),args.get('tags')))
    if name=='repertica_bind_public_urls': return service.bind_public_urls(args['draft_id'],args['public_urls'])
    if name=='repertica_list_drafts': return service.drafts_view(args.get('state'),args.get('limit',30))
    if name=='repertica_calendar_plan':
        return service.plan_view(args.get('since'),args.get('until'),args.get('state'),args.get('limit',40),args.get('detail') is True)
    if name=='repertica_get_draft': return service.get_draft(args['draft_id'])
    if name=='repertica_plan_set': return service.plan_set(args['key'],args['when'])
    if name=='repertica_plan_shift':
        moved=service.plan_shift(args['days'],args.get('from_key'))
        return {'moved':len(moved),'first':moved[0] if moved else None,'last':moved[-1] if moved else None,
                'next_step':'Riesegui repertica_schedule_plan per riallineare i post già in coda' if moved else None}
    if name=='repertica_schedule_plan': return summarize_schedule(service.schedule_plan(dry_run=args.get('dry_run') is True))
    if name=='repertica_publish_carousel': return service.publish(args['draft_id'])
    if name=='repertica_schedule_carousel': return service.schedule(args['draft_id'],args['publish_at'])
    if name=='repertica_scheduled_posts': return service.jobs_view(args.get('status'),args.get('limit',50))
    if name=='repertica_cancel_scheduled': return service.cancel_scheduled(args['job_id'])
    raise ValueError('Tool non riconosciuto')


PROTOCOL_MODERN = '2026-07-28'
LEGACY_PROTOCOLS = ('2024-11-05', '2025-03-26', '2025-06-18', '2025-11-25')
SERVER_INFO = {'name': 'repertica-instagram', 'version': __version__}
SERVER_INSTRUCTIONS = (
    'Repertica Instagram: design, import, schedule and measure carousels. Start with repertica_performance_brief to see which '
    'formats spread (shares, saves and new followers per person reached; likes do not count), then create or import drafts '
    'and label them with repertica_tag_post (format, hook, hypothesis) so the next report can compare them. '
    'Approving a draft, connecting the account, renewing the token and resolving an uncertain publication are done by the owner '
    'at the terminal and are not available here. Publishing is irreversible: only after the owner asks, and only an approved '
    'draft goes out. The local scheduler needs an awake PC and a separately installed recurring task; a post more than the '
    'grace window late is skipped, never published stale. The calendar holds hundreds of posts: lists come in pages and always '
    'say how many exist, so page with since/until (YYYY-MM-DD) instead of asking for everything. '
    'Statistics are small-sample evidence: say so, never invent numbers. '
    'No scraping, spam, or credentials in tool arguments.'
)


def _mcp_error(request_id, code: int, message: str):
    return {'jsonrpc': '2.0', 'id': request_id, 'error': {'code': code, 'message': message}}


def rpc_response(req: dict, service: Service):
    """Handle legacy handshake requests and stateless 2026-07-28 requests."""
    if not isinstance(req, dict) or 'id' not in req:
        return None  # MCP notification; no response
    request_id = req['id']
    if req.get('jsonrpc') != '2.0' or not isinstance(req.get('method'), str):
        return _mcp_error(request_id, -32600, 'Invalid JSON-RPC request')
    method = req['method']
    params = req.get('params') or {}
    if not isinstance(params, dict):
        return _mcp_error(request_id, -32602, 'params must be an object')

    envelope = params.get('_meta', {})
    if not isinstance(envelope, dict):
        return _mcp_error(request_id, -32602, '_meta must be an object')
    version = envelope.get('io.modelcontextprotocol/protocolVersion')
    modern = method == 'server/discover' or version == PROTOCOL_MODERN
    if modern:
        if version != PROTOCOL_MODERN or not isinstance(envelope.get('io.modelcontextprotocol/clientCapabilities'), dict):
            return _mcp_error(request_id, -32602, '2026 MCP requires protocolVersion and clientCapabilities in params._meta')
        info = envelope.get('io.modelcontextprotocol/clientInfo')
        if info is not None and (not isinstance(info, dict) or not isinstance(info.get('name'), str) or not isinstance(info.get('version'), str)):
            return _mcp_error(request_id, -32602, 'Invalid clientInfo')
    elif version is not None and version not in LEGACY_PROTOCOLS:
        return _mcp_error(request_id, -32602, 'Unsupported MCP protocol version')
    elif method == 'initialize' and version is not None:
        return _mcp_error(request_id, -32602, 'initialize does not support 2026 MCP metadata')

    try:
        if method == 'server/discover':
            result = {
                'supportedVersions': [PROTOCOL_MODERN, *reversed(LEGACY_PROTOCOLS)],
                'capabilities': {'tools': {'listChanged': False}},
                'instructions': SERVER_INSTRUCTIONS,
                'ttlMs': 0, 'cacheScope': 'private'
            }
        elif method == 'initialize':
            client_version = params.get('protocolVersion', '2025-11-25')
            legacy_version = client_version if client_version in LEGACY_PROTOCOLS else LEGACY_PROTOCOLS[-1]
            result = {
                'protocolVersion': legacy_version,
                'capabilities': {'tools': {'listChanged': False}},
                'serverInfo': SERVER_INFO,
                'instructions': SERVER_INSTRUCTIONS
            }
        elif method == 'ping':
            result = {}
        elif method == 'tools/list':
            result = {'tools': TOOLS}
        elif method in ('resources/list', 'prompts/list'):
            result = {'resources': []} if method == 'resources/list' else {'prompts': []}
        elif method == 'tools/call':
            name = params.get('name')
            if name not in {tool['name'] for tool in TOOLS}:
                raise ValueError('Tool MCP inesistente')
            args = params.get('arguments') or {}
            if not isinstance(args, dict):
                raise ValueError('arguments deve essere un oggetto')
            try:
                response = tool_dispatch(name, args, service)
                result = {'content': [{'type': 'text', 'text': json.dumps(response, ensure_ascii=False, separators=(',', ':'), default=str)}], 'isError': False}
            except Exception as exc:
                msg = f'{type(exc).__name__}: {exc}'
                token = service.settings.access_token
                if token:
                    msg = msg.replace(token, '[REDACTED]')
                result = {'content': [{'type': 'text', 'text': msg}], 'isError': True}
        else:
            return _mcp_error(request_id, -32601, 'Method not found')
        if modern:
            result['resultType'] = 'complete'
            result['_meta'] = {'io.modelcontextprotocol/serverInfo': SERVER_INFO}
        return {'jsonrpc': '2.0', 'id': request_id, 'result': result}
    except Exception:
        return _mcp_error(request_id, -32603, 'Internal error')


def serve(service:Service|None=None,instream=None,outstream=None):
    service=service or Service()
    instream=instream or sys.stdin
    outstream=outstream or sys.stdout
    for line in instream:
        if not line.strip():continue
        try:
            request=json.loads(line)
            if isinstance(request,list):
                response=[x for r in request if (x:=rpc_response(r,service)) is not None]
            else:
                response=rpc_response(request,service)
            if response:
                outstream.write(json.dumps(response,ensure_ascii=False,separators=(',',':'))+'\n')
                outstream.flush()
        except Exception as exc:
            # Protocol framing error only. Do not accidentally print any secrets.
            outstream.write(json.dumps({'jsonrpc':'2.0','id':None,
                'error':{'code':-32700,'message':'Invalid JSON-RPC request'}})+'\n')
            outstream.flush()
