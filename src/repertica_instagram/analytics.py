"""Which carousels and which formats spread most. Pure functions: no network, no database.

Measuring rule (the owner's plan, "Come misurare"): look at shares, saves and new followers
per person reached, not at likes. A post's ``score`` is the weighted number of those actions
per 100 people reached. Its ``viral_index`` combines how far it travelled with how much people
did with it, each relative to the typical post (the median) of the same comparison:

    viral_index = sqrt(reach / median reach  *  score / median score)

1.0 is a typical post; 2.0 reached and moved people about twice as much as typical.
Posts are compared at the same age (a milestone, 7 days by default) because Instagram's
numbers only ever grow. Nothing here proves why a post did well; it ranks what happened.
"""
from __future__ import annotations

from datetime import datetime
from math import sqrt
from statistics import median
from zoneinfo import ZoneInfo
import re

MILESTONES = (24, 72, 168, 336, 720)       # hours after publication at which a reading is taken
DEFAULT_MILESTONE = 168                    # the owner's rule: judge a format after 7 days
SCORE_WEIGHTS = {'shares': 5.0, 'saved': 3.0, 'follows': 8.0, 'comments': 1.5}   # likes: 0 on purpose
RATE_KEYS = ('shares', 'saved', 'follows', 'comments', 'likes')
AUTO_DIMENSIONS = ('weekday', 'hour', 'slides', 'caption_length', 'cta', 'question')
# Labels that are free text or the app's own bookkeeping: grouping posts by them says nothing about what works.
HIDDEN_LABELS = ('title', 'hypothesis', 'notes', 'fixed_date')
EXAMPLES = 3                               # posts quoted per group
LISTED = 10                                # waiting / no-data posts named in a report (the rest is only counted)
WEEKDAYS = ('lun', 'mar', 'mer', 'gio', 'ven', 'sab', 'dom')
CTA = re.compile(r'\b(save|send|share|tag|salva|manda|invia|condividi|tagga)\b', re.IGNORECASE)

CAVEATS = [
    'Pochi post: a meno di 5 per gruppo una classifica è un indizio, non una prova.',
    'Formato, giorno e ora dei post cambiano insieme: non si può isolare la causa di un risultato. Per fascia, ora, giorno, slide ecc. '
    'il rapporto mostra anche il confronto a parità di formato (median_vs_format); la classifica dei formati invece non è corretta per orario.',
    'I dati di Instagram arrivano con fino a 48 ore di ritardo e la copertura (reach) è una stima di Meta.',
    'I numeri di ogni post sono letti alla stessa età (milestone) per un confronto equo; una lettura in ritardo è segnalata.',
    'I nuovi follower per post dipendono dalla disponibilità della metrica "follows" e non da una causa certa.',
]


def confidence(n: int) -> str:
    return 'solida' if n >= 5 else 'indicativa' if n >= 3 else 'aneddotica'


def has_data(snapshot: dict) -> bool:
    return bool(snapshot['metrics']) or any(isinstance(v, int) for v in snapshot['fields'].values())


def pick_snapshot(snapshots: list[dict], milestone: int):
    """Earliest reading at or after the milestone age (closest to a fair comparison)."""
    usable = [s for s in snapshots if has_data(s)]
    old = [s for s in usable if s['age_hours'] >= milestone]
    return min(old, key=lambda s: s['age_hours']) if old else None


def caption_features(caption: str) -> dict:
    length = len(caption)
    return {
        'caption_length': '<300' if length < 300 else '300-500' if length <= 500 else '>500',
        'cta': 'salva/manda' if CTA.search(caption[-300:]) else 'nessuna',
        'question': 'sì' if '?' in caption else 'no',
    }


def post_row(post: dict, snapshot: dict, tags: dict, tz: ZoneInfo, milestone: int) -> dict:
    metrics = dict(snapshot['metrics'])
    fields = snapshot['fields']
    # The media object's own counters back up likes/comments when the insights call lacks them.
    if 'likes' not in metrics and isinstance(fields.get('like_count'), int):
        metrics['likes'] = fields['like_count']
    if 'comments' not in metrics and isinstance(fields.get('comments_count'), int):
        metrics['comments'] = fields['comments_count']
    base, basis = metrics.get('reach'), 'reach'
    if not base:
        base, basis = metrics.get('views'), 'views'
    if not base:
        base, basis = None, None
    per_1000 = {k: round(metrics[k] / base * 1000, 2) for k in RATE_KEYS if k in metrics} if base else {}
    present = [k for k in SCORE_WEIGHTS if k in metrics]
    score = round(sum(w * metrics.get(k, 0) for k, w in SCORE_WEIGHTS.items()) / base * 100, 3) if base and present else None
    published = datetime.fromisoformat(post['published_at']).astimezone(tz)
    features = {'weekday': WEEKDAYS[published.weekday()], 'hour': f'{published.hour:02d}', 'slides': str(post['slides']),
                **caption_features(post['caption'])}
    return {
        'key': post.get('key') or post['draft_id'], 'draft_id': post['draft_id'], 'title': post.get('title') or '',
        'media_id': post['media_id'], 'published_at': published.isoformat(timespec='minutes'),
        'age_hours': round(snapshot['age_hours'], 1), 'late': snapshot['age_hours'] > milestone * 1.5,
        'metrics': metrics, 'base': base, 'basis': basis, 'per_1000': per_1000, 'score': score,
        'missing': [k for k in SCORE_WEIGHTS if k not in metrics], 'tags': tags, 'features': features,
    }


def add_indexes(rows: list[dict]) -> dict:
    reaches = [r['base'] for r in rows if r['base']]
    scores = [r['score'] for r in rows if r['score'] is not None]
    med_reach = median(reaches) if reaches else None
    med_score = median(scores) if scores else None
    for r in rows:
        reach_idx = r['base'] / med_reach if r['base'] and med_reach else None
        score_idx = r['score'] / med_score if r['score'] is not None and med_score else None
        if reach_idx is not None and score_idx is not None:
            viral = sqrt(reach_idx * score_idx)
        elif reach_idx is not None and not med_score:
            viral = reach_idx            # nobody earned shares/saves yet: distance is all there is
        else:
            viral = None
        r['reach_index'] = round(reach_idx, 2) if reach_idx is not None else None
        r['score_index'] = round(score_idx, 2) if score_idx is not None else None
        r['viral_index'] = round(viral, 2) if viral is not None else None
    return {'median_reach': med_reach, 'median_score': round(med_score, 3) if med_score is not None else None}


def analyze(posts: list[dict], snapshots: dict[str, list[dict]], tags: dict[str, dict], tz: ZoneInfo,
            milestone: int | str = 'auto') -> dict:
    """Rows for every post that has a reading at the milestone age, best first."""
    candidates = [DEFAULT_MILESTONE, 72, 24] if milestone == 'auto' else [int(milestone)]
    best = None
    for m in candidates:
        rows, waiting, no_data = [], [], []
        for post in posts:
            snaps = snapshots.get(post['draft_id'], [])
            snap = pick_snapshot(snaps, m)
            if snap is None:
                empty = bool(snaps) and not any(has_data(s) for s in snaps)
                (no_data if empty else waiting).append(
                    {'key': post.get('key') or post['draft_id'], 'title': post.get('title') or '', 'readings': len(snaps),
                     'reason': 'Meta non ha restituito dati (controlla il permesso per leggere gli insight: '
                               'instagram_manage_insights, o instagram_business_manage_insights con Instagram Login)'
                               if empty else f'non ancora una lettura a {m} ore'})
                continue
            rows.append(post_row(post, snap, tags.get(post['draft_id'], {}), tz, m))
        if best is None or len(rows) > len(best[1]):
            best = (m, rows, waiting, no_data)
        if len(rows) >= 3:
            best = (m, rows, waiting, no_data)
            break
    m, rows, waiting, no_data = best
    medians = add_indexes(rows)
    rows.sort(key=lambda r: (r['viral_index'] is None, -(r['viral_index'] or 0)))
    return {'milestone_hours': m, 'requested': milestone, 'rows': rows, 'waiting': waiting, 'no_data': no_data,
            'medians': medians, 'comparable': len(rows) >= 2, 'thin': len(rows) < 3}


def dimension_value(row: dict, dimension: str):
    return row['tags'].get(dimension, row['features'].get(dimension))


def example(row: dict) -> dict:
    return {'key': row['key'], 'title': row['title'][:70], 'viral_index': row['viral_index']}


def concentration(pairs: list[tuple[str, str]], threshold: float = 0.65, min_posts: int = 5) -> list[dict]:
    """Formats that mostly share one time slot (about twice the share chance gives with three slots): their
    results cannot be told apart from the slot's.

    ``pairs`` is one (format, slot) per post, published or planned.
    """
    counts: dict[str, dict[str, int]] = {}
    for fmt, slot in pairs:
        slots = counts.setdefault(fmt, {})
        slots[slot] = slots.get(slot, 0) + 1
    out = []
    for fmt, slots in sorted(counts.items()):
        total = sum(slots.values())
        slot, top = max(slots.items(), key=lambda item: (item[1], item[0]))
        if total >= min_posts and top / total >= threshold:
            out.append({'format': fmt, 'slot': slot, 'share': round(top / total, 2), 'n': total,
                        'why': f'{round(top / total * 100)}% dei {total} post «{fmt}» esce in fascia {slot}: '
                               'formato e fascia non si separano nei risultati'})
    return out


def format_balance(warnings: list[dict]) -> str:
    """Plain-text heads-up for the terminal ('' when the mix is fine)."""
    if not warnings:
        return ''
    lines = ['ATTENZIONE: formato e fascia oraria sono troppo legati per leggerne gli effetti separatamente:']
    lines += [f'  - {w["why"]}' for w in warnings]
    lines.append('  Per capire quale dei due conta, ruota questi formati su fasce diverse (plan-set).')
    return '\n'.join(lines)


def format_of(row: dict):
    value = row['tags'].get('format')
    return None if value is None else str(value)


def format_baseline(rows: list[dict]) -> dict[str, float]:
    """Typical viral index of each format (needs 3+ posts of it), to compare other dimensions like for like.

    Formats and time slots are planned together, so a slot that happens to carry the strong format
    looks strong on its own. Dividing every post by the median of its own format removes that.
    """
    by_format: dict[str, list[float]] = {}
    for row in rows:
        fmt = format_of(row)
        if fmt is not None and row['viral_index'] is not None:
            by_format.setdefault(fmt, []).append(row['viral_index'])
    return {fmt: median(values) for fmt, values in by_format.items() if len(values) >= 3 and median(values) > 0}


def group_rows(rows: list[dict], dimension: str, baseline: dict[str, float] | None = None, examples: bool = True) -> list[dict]:
    """Posts grouped by one label or feature, best group first.

    With ``baseline`` (see format_baseline), every group of a dimension other than the format also gets
    ``median_vs_format``: its posts' viral index divided by the typical index of their own format, so 1.0
    means "as good as other posts of the same formats" whatever formats happened to fall in the group.
    """
    buckets: dict[str, list[dict]] = {}
    for row in rows:
        value = dimension_value(row, dimension)
        if value is not None and row['viral_index'] is not None:
            buckets.setdefault(str(value), []).append(row)
    compare = baseline is not None and dimension != 'format'
    groups = []
    for value, found_items in buckets.items():
        items = sorted(found_items, key=lambda i: -i['viral_index'])
        per_1000 = {}
        for key in RATE_KEYS:
            found = [i['per_1000'][key] for i in items if key in i['per_1000']]
            if found:
                per_1000[key] = round(median(found), 2)
        group = {
            'dimension': dimension, 'value': value, 'n': len(items), 'confidence': confidence(len(items)),
            'median_viral_index': round(median(i['viral_index'] for i in items), 2),
            'best_viral_index': items[0]['viral_index'],
            'median_reach': median(i['base'] for i in items if i['base']) if any(i['base'] for i in items) else None,
            'median_per_1000': per_1000,
        }
        if compare:
            relative = [i['viral_index'] / baseline[format_of(i)] for i in items if format_of(i) in baseline]
            group['median_vs_format'] = round(median(relative), 2) if relative and len(relative) * 2 >= len(items) else None
        if examples:
            # What a group is made of, without listing hundreds of posts: its best three (what to imitate)
            # and, once there are enough to contrast, its weakest one.
            group['examples'] = [example(i) for i in items[:EXAMPLES]]
            group['weakest'] = example(items[-1]) if len(items) > EXAMPLES else None
        groups.append(group)
    groups.sort(key=lambda g: (-rank_value(g), -g['n'], g['value']))
    return groups


def grouped(rows: list[dict], dimensions: list[str] | None = None) -> dict[str, list[dict]]:
    """The posts grouped every way that has something to show: by the labels they carry, then by the automatic features."""
    if not dimensions:
        labels = sorted({key for row in rows for key in row['tags'] if key not in HIDDEN_LABELS})
        dimensions = [*labels, *AUTO_DIMENSIONS]
    baseline = format_baseline(rows)
    found = {d: group_rows(rows, d, baseline, examples=d not in (*AUTO_DIMENSIONS, 'slot')) for d in dimensions}
    return {dimension: groups for dimension, groups in found.items() if groups}


def rank_value(group: dict) -> float:
    """What a group is ranked by: the like-for-like value when there is one, else the plain median."""
    adjusted = group.get('median_vs_format')
    return adjusted if adjusted is not None else group['median_viral_index']


def signals(groups_by_dimension: dict[str, list[dict]]) -> list[dict]:
    """Rule-based hints. Hypotheses to test, not conclusions."""
    out = []
    for dimension, groups in groups_by_dimension.items():
        if len(groups) < 2:
            continue                      # nothing to contrast with
        for g in groups:
            vi, n = rank_value(g), g['n']
            like_for_like = g.get('median_vs_format') is not None
            how = f'indice mediano {vi}' + (' a parità di formato' if like_for_like else '')
            if n >= 3 and vi >= 1.25:
                kind, why = 'double_down', f'{n} post con {how}: sopra la media'
            elif n < 3 and vi >= 1.5:
                kind, why = 'test_again', f'solo {n} post ma {how}: da riprovare per confermare'
            elif n >= 3 and vi <= 0.75:
                kind, why = 'retire_candidate', f'{n} post con {how}: sotto la media'
            else:
                continue
            out.append({'type': kind, 'dimension': dimension, 'value': g['value'], 'n': n,
                        'median_viral_index': vi, 'like_for_like': like_for_like, 'confidence': g['confidence'], 'why': why})
    order = {'double_down': 0, 'test_again': 1, 'retire_candidate': 2}
    out.sort(key=lambda s: (order[s['type']], -s['median_viral_index']))
    return out


def slim(row: dict) -> dict:
    """A row without the bulky parts, for top/bottom lists."""
    return {k: row[k] for k in ('key', 'title', 'published_at', 'age_hours', 'late', 'base', 'basis', 'score',
                                'reach_index', 'score_index', 'viral_index', 'per_1000', 'tags', 'missing')}


SIGNAL_LABELS = {'double_down': 'RIFARE', 'test_again': 'RIPROVARE', 'retire_candidate': 'METTERE IN PAUSA'}


def format_report(report: dict) -> str:
    """Plain-text version of ``Service.report`` for the terminal."""
    lines = []
    hours = report['milestone_hours']
    days = f'{hours / 24:g} giorni' if hours >= 24 else f'{hours} ore'
    provisional = ' (PROVVISORIO: i post non hanno ancora 7 giorni)' if report.get('provisional') else ''
    lines.append(f'PRESTAZIONI DEI CAROSELLI · lettura a {hours} ore ({days}){provisional}')
    lines.append(f'{report["posts_compared"]} post confrontati su {report["posts_published"]} pubblicati')
    lines.append('Regola: condivisioni, salvataggi e nuovi follower per persona raggiunta; i like non pesano.')
    lines.append('Indice virale 1.0 = post tipico, 2.0 = circa il doppio per copertura e per azioni.')
    if not report['posts_compared']:
        lines.append('\nNessun post ancora confrontabile.')
    else:
        lines.append('\nCLASSIFICA DEI POST')
        for number, row in enumerate(report['top_posts'], 1):
            rates = row['per_1000']
            lines.append(f' {number}. {str(row["key"]):<8} {row["title"][:38]:<38} indice {row["viral_index"]}  copertura {row["base"]}'
                         f'  per 1000: condiv. {rates.get("shares", "-")} salv. {rates.get("saved", "-")} follow {rates.get("follows", "-")}'
                         + ('  [lettura in ritardo]' if row['late'] else ''))
        for row in report['bottom_posts']:
            lines.append(f' …  {str(row["key"]):<8} {row["title"][:38]:<38} indice {row["viral_index"]}  copertura {row["base"]}')
        for dimension, groups in report['groups'].items():
            lines.append(f'\n{dimension.upper()}')
            for g in groups:
                like_for_like = f'  a parità di formato {g["median_vs_format"]}' if g.get('median_vs_format') is not None else ''
                lines.append(f'  {g["value"][:30]:<30} n={g["n"]} ({g["confidence"]})  indice mediano {g["median_viral_index"]}'
                             f'{like_for_like}  copertura mediana {g["median_reach"]}')
                if g.get('examples') and dimension in ('format', 'hook', 'pillar'):
                    lines.append('      migliori: ' + ' · '.join(f'{e["key"]} «{e["title"][:34]}» {e["viral_index"]}' for e in g['examples']))
        if report['signals']:
            lines.append('\nSEGNALI (ipotesi da verificare, non certezze)')
            for s in report['signals']:
                lines.append(f'  {SIGNAL_LABELS[s["type"]]:<17} {s["dimension"]}={s["value"]}: {s["why"]} [{s["confidence"]}]')
    for name, label in (('waiting', 'in attesa'), ('no_data', 'senza dati')):
        listed, total = report[name], report.get(f'{name}_total', len(report[name]))
        for item in listed:
            lines.append(f' {label}: {item["key"]} - {item["reason"]}')
        if total > len(listed):
            lines.append(f' {label}: e altri {total - len(listed)} post')
    lines.append('\nAVVERTENZE')
    lines += [f' - {c}' for c in report['caveats']]
    return '\n'.join(lines)
