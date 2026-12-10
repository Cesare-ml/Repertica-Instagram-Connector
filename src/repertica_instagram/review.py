"""Interactive walk-through of the calendar for the owner (human-only).

Every draft still needs its own typed phrase ``APPROVO <id>``: this module only saves the
owner from running ``approve`` thirty times by hand. There is no "approve all", no default
answer and no way to pass the phrase on the command line, and the CLI refuses to start it
without an interactive terminal.
"""
from __future__ import annotations

from typing import Callable

from .service import Service, select_entries, summarize_schedule

STATE_LABELS={
    'to_approve':'da approvare','approved':'approvata (non programmata)','scheduled':'programmata',
    'reschedule_needed':'orario cambiato: riesegui schedule-plan','running':'in invio',
    'missed':'saltata (in ritardo)','failed':'fallita (nulla pubblicato)',
    'needs_review':'da verificare sul profilo','published':'pubblicata','blocked':'BLOCCATA',
}


def format_plan(entries:list[dict]) -> str:
    if not entries:
        return 'Il calendario è vuoto: importa le cartelle con import-calendar.'
    lines=[f'{"CHIAVE":<8} {"QUANDO":<17} {"STATO":<34} NOTE']
    for e in entries:
        when=(e['planned_at'] or 'senza data')[:16].replace('T',' ')
        flags=[]
        if e['notes']: flags.append('nota!')
        if e['blockers']: flags.append(e['blockers'][0])
        if e.get('past') and e['state'] in ('to_approve','approved','blocked'): flags.append('data passata')
        lines.append(f'{e["key"]:<8} {when:<17} {STATE_LABELS.get(e["state"],e["state"]):<34} {"; ".join(flags)}')
    return '\n'.join(lines)


def queue_approved(service:Service, keys:list[str], say:Callable[[str],None]=print) -> list[str]:
    """Put the posts just approved in the queue, so approving is the last thing the owner does.

    Only those posts: a post cancelled on purpose earlier is never queued again behind the owner's back.
    Queueing is local; it needs Instagram and the image hosting to be connected, otherwise it waits.
    """
    if not keys:
        return []
    if not (service.settings.meta_ready() and service.settings.r2_ready()):
        say('Approvate, ma non ancora in coda: mancano il collegamento Instagram (scripts\\Collega-Instagram.cmd) '
            'e/o R2 (scripts\\Collega-R2.cmd). Quando sono a posto: repertica-instagram schedule-plan')
        return []
    summary=summarize_schedule(service.schedule_plan(keys=keys))
    queued=summary['queued']
    say(f'In coda {len(queued)} post: partono da soli all\'orario previsto, con il PC acceso.')
    for reason,count in summary['skipped_by_reason'].items():
        say(f'  non in coda ({count}): {reason}')
    for error in summary['errors']:
        say(f'  ERRORE {error["key"]}: {error["reason"]}')
    return queued


def review_plan(service:Service, *, ask:Callable[[str],str]=input, say:Callable[[str],None]=print,
                show_preview:Callable[[str],None]|None=None, since:str|None=None, until:str|None=None,
                queue:bool=True) -> dict:
    entries=select_entries(service.plan(),since,until)
    blocked=[e for e in entries if e['state']=='blocked']
    pending=[e for e in entries if e['state']=='to_approve']
    for entry in blocked:
        say(f'NON APPROVABILE {entry["key"]}: '+'; '.join(entry['blockers']))
    if not pending:
        say('Nessuna bozza in attesa di approvazione.')
        return {'approved':[],'skipped':[],'blocked':[e['key'] for e in blocked],'queued':[]}
    approved,skipped=[],[]
    for index,entry in enumerate(pending,1):
        draft=service.get_draft(entry['draft_id'])['manifest']
        say('')
        say(f'=== [{index}/{len(pending)}] {entry["key"]} - {entry["planned_at"] or "senza data"} - bozza {entry["draft_id"]} ===')
        say(f'Slide: {len(draft["images"])}   Anteprima: {draft["preview"]}')
        say('--- CAPTION ---')
        say(draft['caption'])
        if entry['notes']:
            say('--- ATTENZIONE: NOTA DA LEGGERE PRIMA DI APPROVARE ---')
            say(entry['notes'])
        if show_preview:
            show_preview(draft['preview'])
        answer=ask(f'Per approvare digita esattamente APPROVO {entry["draft_id"]} - INVIO salta - Q esce: ').strip()
        if answer==f'APPROVO {entry["draft_id"]}':
            service.approve(entry['draft_id'])
            approved.append(entry['key'])
            say('Approvata.')
        elif answer.lower()=='q':
            skipped.extend(e['key'] for e in pending[index-1:])
            break
        else:
            skipped.append(entry['key'])
            say('Saltata: nessuna approvazione salvata.')
    say('')
    queued=queue_approved(service,approved,say) if queue else []
    return {'approved':approved,'skipped':skipped,'blocked':[e['key'] for e in blocked],'queued':queued}
