"""Human-facing CLI for local setup, manual approval, and scheduled runner."""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import getpass
import json
import os
import subprocess
import sys
from pathlib import Path
from .service import Service
from .automation_runner import automations_report
from .onboarding import (connect_instagram, connect_r2, refresh_instagram_token, record_connection,
                         project_env_path, R2_KEYS)
from .review import review_plan, format_plan
from .service import select_entries, summarize_schedule
from .settings import Settings
from .mcp import serve, TOOLS, HUMAN_ONLY
from .cloud_setup import switch_off, switch_on
from . import inbox_setup
from . import accounts, backup, paths
from .analytics import format_balance, format_report
from .notify import notifier_from_env
from .overview import overview, format_overview
from .power import keep_awake

TASK_NAME='Repertica Instagram Publisher'
CREDENTIAL_ENV=('IG_ACCESS_TOKEN','IG_USER_ID','IG_EXPECTED_USERNAME','IG_API_MODE')


def dump(value):
    print(json.dumps(value,ensure_ascii=False,indent=2,default=str))


def require_terminal(action:str, *, both:bool=False):
    """Human-only commands refuse pipes, CI and MCP: someone must be at the keyboard."""
    if not sys.stdin.isatty() or (both and not sys.stdout.isatty()):
        raise ValueError(f'{action} richiede un terminale interattivo, non pipe, CI o MCP.')


def open_file(path:str):
    """Show the contact sheet to the owner while they decide (Windows only, best effort)."""
    if os.name=='nt':
        try: os.startfile(path)  # noqa: S606 - local file the owner is about to review
        except OSError: pass


def scheduler_task_state() -> str:
    if os.name!='nt':
        return 'non verificabile (configura cron)'
    try:
        done=subprocess.run(['schtasks.exe','/Query','/TN',TASK_NAME],capture_output=True,timeout=15)
    except (OSError,subprocess.SubprocessError):
        return 'non verificabile'
    return 'installato' if done.returncode==0 else 'NON installato: .\\scripts\\install-windows-task.ps1'


def print_checklist(readiness:dict):
    marks={'ok':'[ok]  ','warn':'[!]   ','fail':'[FAIL]'}
    print('\nPRONTEZZA PER GLI INVII PROGRAMMATI',file=sys.stderr)
    for check in readiness['checks']:
        extra=f'  ->  {check["action"]}' if check['action'] and check['status']!='ok' else ''
        print(f' {marks[check["status"]]} {check["detail"]}{extra}',file=sys.stderr)
    if readiness['plan']:
        print(' Calendario: '+', '.join(f'{count} {state}' for state,count in sorted(readiness['plan'].items())),file=sys.stderr)
    print(' ESITO: '+('pronto' if readiness['ready_for_scheduled_posts'] else 'NON ancora pronto'),file=sys.stderr)


def print_import_report(results:list[dict]):
    for r in results:
        extra=[]
        if r.get('planned_at'): extra.append(r['planned_at'][:16].replace('T',' ')+' UTC')
        if r.get('has_notes'): extra.append('con nota da leggere')
        extra+=r.get('issues') or []
        print(f' {r["status"]:<10} {r["key"]:<8} {r["folder"][:42]:<42} {" - ".join(extra)}')
    counts={}
    for r in results: counts[r['status']]=counts.get(r['status'],0)+1
    print('\n'+', '.join(f'{n} {s}' for s,n in sorted(counts.items())))


def parse_tag_args(items:list[str]) -> dict:
    """['format=expanding-brain', 'hook='] -> {'format': 'expanding-brain', 'hook': ''} (empty removes)."""
    tags={}
    for item in items:
        key,sep,value=item.partition('=')
        if not sep or not key.strip():
            raise ValueError(f'Usa la forma nome=valore (per togliere un tag: nome=): {item!r}')
        tags[key.strip()]=value.strip()
    return tags


def milestone_arg(value:str):
    if value=='auto':
        return 'auto'
    try:
        return int(value)
    except ValueError:
        raise ValueError('--milestone: auto oppure le ore (24, 72, 168, 336, 720)') from None


def print_mcp_config():
    """Exact registration commands. Printing changes nothing: the owner runs them."""
    python=sys.executable
    print('Registra il connettore (una volta sola). Non contiene credenziali: legge il file .env di questo progetto.\n')
    print('Codex:')
    print(f'  codex mcp add repertica-instagram -- "{python}" -m repertica_instagram serve\n')
    print('Claude Code:')
    print(f'  claude mcp add --scope user --transport stdio repertica-instagram -- "{python}" -m repertica_instagram serve\n')
    print('Verifica poi con:  codex mcp list   /   claude mcp list\n')
    reads=[t['name'] for t in TOOLS if t['annotations']['readOnlyHint']]
    writes=[t['name'] for t in TOOLS if not t['annotations']['readOnlyHint']]
    print(f'Strumenti in sola lettura ({len(reads)}):  '+', '.join(reads))
    print(f'Strumenti di scrittura ({len(writes)}):  '+', '.join(writes))
    print('\nSolo da terminale, mai via MCP: '+', '.join(HUMAN_ONLY)+'.')


def use_utf8_streams():
    """Captions hold accents and emoji. On Windows, piped output (an agent, the MCP client,
    a log redirect) defaults to cp1252 and would crash on them; MCP stdio must be UTF-8."""
    for stream in (sys.stdin,sys.stdout,sys.stderr):
        reconfigure=getattr(stream,'reconfigure',None)
        if reconfigure:
            try: reconfigure(encoding='utf-8',errors='replace')
            except (OSError,ValueError): pass


def main(argv=None):
    use_utf8_streams()
    paths.find_tools_on_mac()
    parser=argparse.ArgumentParser(prog='repertica-instagram',description='Instagram MCP per Repertica')
    commands=parser.add_subparsers(dest='command',required=True)
    commands.add_parser('serve',help='Start MCP server (Codex and Claude Code)')
    commands.add_parser('gui-bridge',help='Used by the Windows app (JSON lines on stdin/stdout); not for typing by hand')
    doctor=commands.add_parser('doctor',help='Check configuration and readiness; no token output')
    doctor.add_argument('--online',action='store_true',help='Also verify Meta profile and ID (read-only)')
    doctor.add_argument('--hosting',action='store_true',help='Upload, fetch and delete a tiny test JPEG on R2')
    commands.add_parser('status',help='One screen: is it working, what is waiting, what goes out next')
    commands.add_parser('connect',help='Human-only wizard to link a Meta Instagram account')
    commands.add_parser('connect-r2',help='Human-only wizard: save the Cloudflare R2 keys after a real upload/download/delete test')
    commands.add_parser('refresh-token',help='Human-only: extend the current Instagram Login token by 60 days (same account; not for Unified Login)')
    commands.add_parser('demo',help='Create a real sample carousel draft')
    create=commands.add_parser('create',help='Create draft from JSON spec')
    create.add_argument('json_file',type=Path)
    folder=commands.add_parser('import-folder',help='Draft from ready-made slides (01.png... + caption.txt)')
    folder.add_argument('folder',type=Path)
    calendar=commands.add_parser('import-calendar',help='Drafts + plan from a Studio calendar folder')
    calendar.add_argument('calendar_dir',type=Path)
    calendar.add_argument('--time',dest='post_time',help='Publication time HH:MM (your time zone) for dated posts')
    calendar.add_argument('--tags',type=Path,help='JSON file {"01": {"format": "...", "hook": "..."}} with labels per post key')
    sync=commands.add_parser('sync-insights',help='Read insights of published posts (read-only on Meta; also done by run-due)')
    sync.add_argument('--force',action='store_true',help='Take a new reading even if the milestone already has one')
    report=commands.add_parser('report',help='Which formats and posts performed best')
    report.add_argument('--by',help='Comma-separated labels, e.g. format,weekday (default: all)')
    report.add_argument('--milestone',default='auto',help='Age of the reading in hours (24,72,168,336,720) or auto')
    report.add_argument('--json',action='store_true')
    brief=commands.add_parser('brief',help='Evidence pack to design the next carousels (JSON)')
    brief.add_argument('--milestone',default='auto')
    tag=commands.add_parser('tag',help='Label a post: tag 07 format=expanding-brain hook=question (name= removes)')
    tag.add_argument('ref',help='Calendar key (07) or draft id')
    tag.add_argument('labels',nargs='+')
    commands.add_parser('mcp-config',help='Print the commands to register this connector in Codex and Claude Code')
    plan=commands.add_parser('plan',help='Show the editorial plan and what each post is waiting for')
    plan.add_argument('--json',action='store_true')
    plan.add_argument('--from',dest='since',help='Only posts planned from this date (YYYY-MM-DD)')
    plan.add_argument('--until',help='Only posts planned up to this date (YYYY-MM-DD)')
    plan_set=commands.add_parser('plan-set',help='Change the planned instant of one post')
    plan_set.add_argument('key'); plan_set.add_argument('when',help='e.g. 2026-12-11T09:00')
    plan_shift=commands.add_parser('plan-shift',help='Move not-yet-published posts by N days')
    plan_shift.add_argument('days',type=int); plan_shift.add_argument('--from',dest='from_key')
    review=commands.add_parser('review',help='Human-only: read and approve pending posts one by one')
    review.add_argument('--from',dest='since',help='Only posts planned from this date (YYYY-MM-DD)')
    review.add_argument('--until',help='Only posts planned up to this date, e.g. the end of this week')
    sched_plan=commands.add_parser('schedule-plan',help='Queue every approved post at its planned time')
    sched_plan.add_argument('--dry-run',action='store_true')
    sched_plan.add_argument('--json',action='store_true',help='One row per post instead of the summary')
    bind=commands.add_parser('bind-urls',help='Stage public JPEG URLs prior to human approval')
    bind.add_argument('draft_id')
    bind.add_argument('urls_json',type=Path,help='JSON file with one HTTPS image URL per slide')
    approve=commands.add_parser('approve',help='Human approval of a reviewed draft')
    approve.add_argument('draft_id')
    inspect=commands.add_parser('inspect',help='Show draft manifest')
    inspect.add_argument('draft_id')
    drafts=commands.add_parser('drafts',help='List drafts (newest first)')
    drafts.add_argument('--state',choices=['draft','publishing','published','needs_review','superseded'])
    drafts.add_argument('--limit',type=int,default=30)
    publish=commands.add_parser('publish',help='Publish already approved draft')
    publish.add_argument('draft_id')
    publish.add_argument('--urls',type=Path,help='JSON file with public JPEG URLs, alternatively configure R2')
    schedule=commands.add_parser('schedule',help='Schedule already approved draft')
    schedule.add_argument('draft_id')
    schedule.add_argument('datetime_iso',help='ISO date with TZ, e.g. 2026-12-10T18:00:00+01:00')
    schedule.add_argument('--urls',type=Path,help='JSON file with public JPEG URLs, alternatively configure R2')
    scheduled=commands.add_parser('scheduled',help='List jobs: still to run first (soonest), then the history')
    scheduled.add_argument('--status',choices=['scheduled','running','published','needs_review','missed','failed','cancelled'])
    scheduled.add_argument('--limit',type=int,default=50)
    cancel=commands.add_parser('cancel',help='Cancel scheduled job')
    cancel.add_argument('job_id')
    resolve=commands.add_parser('resolve',help='Human-only: record what you found on the profile after needs_review')
    resolve.add_argument('draft_id')
    commands.add_parser('run-due',help='Run due queue once (Windows Task Scheduler / cron)')
    commands.add_parser('automations',help='Comment automations: what they did (read-only; they are written and started in the Windows app)')
    commands.add_parser('automations-pause',help='Pause ALL comment automations (safe: nothing is deleted)')
    commands.add_parser('automations-resume',help='End the general pause (comments written meanwhile get no answer)')
    commands.add_parser('cloud-setup',help='Human-only: publish from Cloudflare, so the PC can be off')
    commands.add_parser('cloud-off',help='Human-only: go back to publishing from the PC')
    commands.add_parser('inbox-setup',help='Human-only: copy the Instagram chats to your Cloudflare, for you and your AI assistant (read-only unless you switch sending on)')
    commands.add_parser('inbox-off',help='Human-only: delete the copied chats and switch the chat service off')
    commands.add_parser('add-account',help='Human-only: connect one more Instagram account')
    commands.add_parser('accounts',help='List the connected accounts')
    args=parser.parse_args(argv)
    try:
        if args.command in ('cloud-setup','cloud-off'):
            require_terminal('Il cloud',both=True)
            switch=switch_on if args.command=='cloud-setup' else switch_off
            settings=Settings.from_env()
            if not settings.account:
                settings=accounts.choose_account(settings,ask=input,say=print)
            return 0 if switch(Service(settings)) else 1
        if args.command in ('inbox-setup','inbox-off'):
            require_terminal('Le chat',both=True)
            switch=inbox_setup.switch_on if args.command=='inbox-setup' else inbox_setup.switch_off
            settings=Settings.from_env()
            if not settings.account:
                settings=accounts.choose_account(settings,ask=input,say=print)
            service=Service(settings)
            if not switch(service):
                return 1
            if args.command=='inbox-setup':
                inbox_setup.show_access(service)
            return 0
        if args.command=='add-account':
            require_terminal('Il collegamento di un account',both=True)
            os.environ.pop('REPERTICA_ACCOUNT',None)
            accounts.add_account(Settings.from_env(),ask=input,ask_secret=getpass.getpass,say=print)
            return 0
        if args.command=='accounts':
            os.environ.pop('REPERTICA_ACCOUNT',None)
            settings=Settings.from_env()
            for name in [settings.expected_username or '(principale)',*accounts.list_accounts(settings.data_dir)]:
                print('@'+name)
            return 0
        if args.command=='connect-r2':
            require_terminal('Il collegamento di R2',both=True)
            overridden=[key for key in R2_KEYS if key in os.environ]     # a Windows variable would win over .env
            if overridden:
                raise ValueError('Rimuovi prima le variabili R2 impostate nella shell: '+', '.join(overridden))
            dump(connect_r2(Settings.from_env(), project_env_path()))
            return 0
        if args.command in ('connect','refresh-token'):
            require_terminal('Il collegamento' if args.command=='connect' else 'Il rinnovo del token',both=True)
            # Environment values take priority over .env; refuse misleading setup.
            overridden=[key for key in CREDENTIAL_ENV if key in os.environ]
            if overridden and args.command=='connect':
                raise ValueError('Rimuovi prima le variabili Meta impostate nella shell: ' + ', '.join(overridden))
            settings=Settings.from_env()
            if args.command=='connect':
                result=connect_instagram(settings, project_env_path())
                record_connection(settings,result)
            else:
                result=refresh_instagram_token(settings, project_env_path())
            dump(result)
            return 0
        if args.command=='mcp-config':
            print_mcp_config()
            return 0
        # Only the unattended runner shows toasts and renews the token; the other commands never do.
        service=Service(notifier=notifier_from_env(),env_path=project_env_path()) if args.command=='run-due' else Service()
        if args.command=='serve': serve(service)
        elif args.command=='gui-bridge':
            from .gui_bridge import serve as serve_bridge
            serve_bridge(service)
        elif args.command=='status':
            print(format_overview(overview(service)))
            extra=automations_report(service)
            if extra: print('\n'+'\n'.join(extra))
        elif args.command=='automations':
            print('\n'.join(automations_report(service)) or 'Nessuna automazione: si creano nell\'app (voce Automazioni).')
        elif args.command in ('automations-pause','automations-resume'):
            pausing=args.command=='automations-pause'
            was_paused=bool(service.automations.state_get('paused',False))
            service.automations.state_set('paused',pausing)
            if was_paused and not pausing:
                service.automations.restart_reading(datetime.now(timezone.utc).replace(microsecond=0).isoformat())
            service.push_automations()
            print('Automazioni in pausa: nessuna risposta parte finché non le riprendi.' if pausing
                  else 'Automazioni riprese: rispondono solo ai commenti scritti da ora.')
        elif args.command=='doctor':
            status=service.status()
            if args.online: status['meta_profile']=service.meta().check_identity()
            if args.hosting: status['hosting_check']=service.check_hosting()
            status['scheduler_task']=scheduler_task_state()
            dump(status)
            print_checklist(status['readiness'])
        elif args.command in ('demo','create'):
            path=(paths.resources()/'examples'/'carousel.json') if args.command=='demo' else args.json_file
            obj=json.loads(path.read_text(encoding='utf-8'))
            dump(service.create_carousel(obj['slides'],obj['caption'],obj.get('palette','editorial'),obj.get('size','portrait')))
        elif args.command=='import-folder': dump(service.import_folder(args.folder))
        elif args.command=='import-calendar':
            tags=json.loads(args.tags.read_text(encoding='utf-8-sig')) if args.tags else None
            results=service.import_calendar(args.calendar_dir,args.post_time,tags)
            print_import_report(results)
            print('\nProssimi passi: repertica-instagram plan  -  repertica-instagram review  -  repertica-instagram schedule-plan')
        elif args.command=='sync-insights':
            results=service.sync_insights(force=args.force)
            dump(results)
            if any(r['status']=='retry_later' for r in results):
                return 3
        elif args.command=='report':
            result=service.report([x.strip() for x in args.by.split(',') if x.strip()] if args.by else None,milestone_arg(args.milestone))
            dump(result) if args.json else print(format_report(result))
        elif args.command=='brief': dump(service.brief(milestone_arg(args.milestone)))
        elif args.command=='tag': dump(service.tag_post(args.ref,parse_tag_args(args.labels)))
        elif args.command=='plan':
            everything=service.plan()
            entries=select_entries(everything,args.since,args.until)
            if args.json:
                dump(entries)
            else:
                print(format_plan(entries))
                heads_up=format_balance(service.calendar_mix(everything)['warnings'])
                if heads_up:
                    print('\n'+heads_up)
        elif args.command=='plan-set': dump(service.plan_set(args.key,args.when))
        elif args.command=='plan-shift': dump(service.plan_shift(args.days,args.from_key))
        elif args.command=='review':
            require_terminal('La revisione',both=True)
            dump(review_plan(service,show_preview=open_file,since=args.since,until=args.until))
            print('\nPer vedere a che punto sei: repertica-instagram status')
        elif args.command=='schedule-plan':
            results=service.schedule_plan(dry_run=args.dry_run)
            dump(results if args.json else summarize_schedule(results))
            if any(row['result']=='errore' for row in results):
                return 3
        elif args.command=='bind-urls':
            urls=json.loads(args.urls_json.read_text(encoding='utf-8'))
            dump(service.bind_public_urls(args.draft_id,urls))
        elif args.command=='approve':
            require_terminal('L\'approvazione')
            result=service.get_draft(args.draft_id)
            print('ANTEPRIMA:',result['manifest']['preview'])
            print('CAPTION:\n'+result['manifest']['caption'])
            print('SLIDE:',len(result['manifest']['images']))
            if result['manifest'].get('notes'):
                print('NOTA DA LEGGERE:\n'+result['manifest']['notes'])
            if result['manifest'].get('public_urls'):
                print('URL ESTERNI DA VERIFICARE (in ordine):')
                for i,url in enumerate(result['manifest']['public_urls'],1):
                    print(f'  {i:02d}: {url}')
                print('Attenzione: gli URL esterni devono mostrare esattamente le immagini approvate e restare immutabili.')
            blockers=service.approval_blockers(args.draft_id)
            if blockers:
                raise ValueError('Approvazione bloccata: '+'; '.join(blockers))
            text=input(f'Per approvare digita esattamente APPROVO {args.draft_id}: ').strip()
            if text!=f'APPROVO {args.draft_id}':
                print('Nessuna approvazione salvata')
                return 1
            service.approve(args.draft_id)
            print('Bozza approvata. Codex/Claude Code possono ora pubblicarla o programmarla.')
        elif args.command=='inspect': dump(service.get_draft(args.draft_id))
        elif args.command=='drafts': dump(service.drafts_view(args.state,args.limit))
        elif args.command=='publish':
            urls=json.loads(args.urls.read_text(encoding='utf-8')) if args.urls else None
            dump(service.publish(args.draft_id,urls))
        elif args.command=='schedule':
            urls=json.loads(args.urls.read_text(encoding='utf-8')) if args.urls else None
            dump(service.schedule(args.draft_id,args.datetime_iso,urls))
        elif args.command=='scheduled': dump(service.jobs_view(args.status,args.limit))
        elif args.command=='cancel': dump(service.cancel_scheduled(args.job_id))
        elif args.command=='resolve':
            require_terminal('La verifica',both=True)
            record=service.get_draft(args.draft_id)
            print('CAPTION:\n'+record['manifest']['caption'])
            print('Stato:',record['record']['publish_state'],'· ultimo errore:',record['record'].get('last_error'))
            if service.settings.meta_ready():
                try:
                    for post in service.meta().recent_media(5).get('data',[]):
                        print(' -',post.get('timestamp'),post.get('permalink'),(post.get('caption') or '')[:60].replace('\n',' '))
                except Exception as exc:
                    print('(Lettura dei post recenti non riuscita:',exc,')')
            print('Apri il profilo Instagram e controlla se questo carosello è davvero online.')
            answer=input(f'Digita ONLINE {args.draft_id} se è pubblicato, OFFLINE {args.draft_id} se non lo è: ').strip()
            if answer==f'ONLINE {args.draft_id}':
                media_id=input('ID numerico del post (INVIO se non lo conosci): ').strip() or None
                dump(service.resolve(args.draft_id,True,media_id))
            elif answer==f'OFFLINE {args.draft_id}':
                dump(service.resolve(args.draft_id,False))
            else:
                print('Nessuna modifica salvata')
                return 1
        elif args.command=='run-due':
            try:
                with keep_awake():                  # a PC that dozes off mid-upload leaves an uncertain post
                    try:
                        dump(service.run_due())
                    finally:                        # whatever happens to one account, the others get their turn
                        if not service.settings.account:
                            accounts.run_others(service)
                    if not service.settings.account:
                        backup.run_if_due(service.settings.data_dir)    # the daily copy, after the publishing
            except Exception as exc:                # no window to show it in: leave a line in the log
                service.log_failure(exc)
                raise
    except (ValueError,RuntimeError,FileNotFoundError,KeyError) as exc:
        print(f'Errore: {exc}',file=sys.stderr)
        return 2
    return 0


if __name__=='__main__':
    raise SystemExit(main())
