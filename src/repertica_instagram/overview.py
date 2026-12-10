"""One screen for the owner: is it working, what is waiting, what goes out next."""
from __future__ import annotations

from datetime import datetime, timezone

from .service import Service

MARKS={'ok':'[ok]  ','warn':'[!]   ','fail':'[FAIL]'}
NEXT_SHOWN=6
STATE_NAMES={
    'to_approve':'da approvare','approved':'approvati, non in coda','scheduled':'in coda','reschedule_needed':'orario cambiato',
    'running':'in invio','missed':'saltati (in ritardo)','failed':'falliti','needs_review':'da verificare sul profilo',
    'published':'pubblicati','blocked':'bloccati (segnaposto o file mancanti)',
}


def overview(service:Service, now:datetime|None=None, entries:list[dict]|None=None) -> dict:
    """The readiness checklist, the calendar counts and the next posts, from one read of the calendar.

    ``entries``: the calendar plan, when the caller already has it (computing it reads every draft).
    """
    now=now or datetime.now(timezone.utc)
    entries=service.plan(now) if entries is None else entries
    readiness=service.readiness(now,entries)
    coming=sorted((e for e in entries if e['state']=='scheduled' and not e['past']),key=lambda e:e['planned_at_utc'])
    published=sorted((e for e in entries if e['state']=='published'),key=lambda e:e['planned_at_utc'] or '')
    problems=[e for e in entries if e['state'] in ('missed','failed','needs_review','reschedule_needed')]
    labels=service.store.tags_for(('title',))
    def brief(entry):
        title=labels.get(entry['draft_id'],{}).get('title') or entry['caption_preview']
        return {'key':entry['key'],'planned_at':entry['planned_at'],'state':entry['state'],'title':title[:60]}
    local=now.astimezone(service.tz)
    return {'at':now.isoformat(timespec='seconds'),'local_time':local.strftime('%Y-%m-%d %H:%M'),
            'timezone':service.settings.timezone,
            'ready':readiness['ready_for_scheduled_posts'],'checks':readiness['checks'],
            'calendar':readiness['plan'],'in_calendar':len(entries),
            'next_posts':[brief(e) for e in coming[:NEXT_SHOWN]],'scheduled_total':len(coming),
            'last_published':[brief(e) for e in published[-3:]],'needs_attention':[brief(e) for e in problems[:NEXT_SHOWN]]}


def format_overview(data:dict) -> str:
    # The owner reads the clock in the same zone as the calendar (the hours below are local too).
    lines=[f'REPERTICA INSTAGRAM - stato {data["local_time"]} ({data["timezone"]})','']
    for check in data['checks']:
        extra=f'\n         -> {check["action"]}' if check['action'] and check['status']!='ok' else ''
        lines.append(f' {MARKS[check["status"]]} {check["detail"]}{extra}')
    lines.append('')
    if data['calendar']:
        parts=[f'{count} {STATE_NAMES.get(state,state)}' for state,count in sorted(data['calendar'].items())]
        lines.append(f'Calendario: {data["in_calendar"]} post - '+', '.join(parts))
    else:
        lines.append('Calendario: vuoto - importa le cartelle con import-calendar')
    if data['next_posts']:
        lines.append(f'Prossimi invii ({data["scheduled_total"]} in coda):')
        lines+=[f'  {p["planned_at"][:16].replace("T"," ")}  {p["key"]:<7} {p["title"]}' for p in data['next_posts']]
    else:
        lines.append('Prossimi invii: nessun post in coda')
    if data['needs_attention']:
        lines.append('Da guardare:')
        lines+=[f'  {p["key"]:<7} {STATE_NAMES.get(p["state"],p["state"])}  {p["title"]}' for p in data['needs_attention']]
    if data['last_published']:
        lines.append('Ultimi pubblicati:')
        lines+=[f'  {p["planned_at"][:16].replace("T"," ")}  {p["key"]:<7} {p["title"]}' for p in data['last_published']]
    lines.append('')
    lines.append('ESITO: '+('pronto, gli invii programmati partono da soli' if data['ready']
                            else 'NON ancora pronto - risolvi le righe [FAIL] qui sopra'))
    return '\n'.join(lines)
