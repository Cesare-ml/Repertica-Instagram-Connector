"""Builds a believable FICTIONAL archive to try the desktop app on: calendar folders plus a data folder.

    python tools/make_demo_archive.py <cartella-nuova>

Nothing here touches the real data folder or any real account: the data lives under ``<target>\\dati`` and the
engine is driven with fake Instagram/R2 stand-ins (no network). Run the app on it with these variables:

    REPERTICA_DATA_DIR=<target>\\dati  IG_ACCESS_TOKEN=DEMO IG_USER_ID=1 IG_EXPECTED_USERNAME=repertica_demo
    R2_ACCOUNT_ID=demo R2_ACCESS_KEY_ID=demo R2_SECRET_ACCESS_KEY=demo R2_BUCKET=demo R2_PUBLIC_BASE_URL=https://demo.invalid

(``--print-env`` prints them). The fake token cannot publish anything: every network call would fail.
A folder is only ever deleted when it holds the marker file this tool wrote, so a real archive is never wiped.
"""
from __future__ import annotations

import argparse
import csv
import json
import shutil
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'src'), str(ROOT / 'tests')]

from repertica_instagram.service import Service          # noqa: E402
from support import FakeUploader, connected_settings, meta_factory   # noqa: E402

MARKER = 'DEMO-ARCHIVE.txt'
DEMO_ENV = {
    'IG_ACCESS_TOKEN': 'DEMO', 'IG_USER_ID': '1', 'IG_EXPECTED_USERNAME': 'repertica_demo', 'R2_ACCOUNT_ID': 'demo',
    'R2_ACCESS_KEY_ID': 'demo', 'R2_SECRET_ACCESS_KEY': 'demo', 'R2_BUCKET': 'demo', 'R2_PUBLIC_BASE_URL': 'https://demo.invalid',
}
SLOTS = [('1', 'mattina', '09:00'), ('2', 'pranzo', '13:00'), ('3', 'sera', '18:30')]
TOPICS = [
    ('Come fissare il prezzo di un\'opera', 'prezzi'), ('Il registro delle opere che ti salva la vita', 'archivio'),
    ('Certificato di autenticità: cosa scrivere', 'certificati'), ('Fotografare le opere: 5 regole semplici', 'fotografia'),
    ('Dallo studio alla galleria: la scheda opera', 'archivio'), ('Aste online per artisti: come funzionano', 'aste'),
    ('Conto vendita: cosa mettere nel contratto', 'contratti'), ('Etichette e QR: ogni opera ritrovabile', 'archivio'),
    ('Quanto chiedere per una stampa in tiratura', 'prezzi'), ('Il catalogo ragionato spiegato bene', 'archivio'),
    ('Spedire un\'opera senza ansia', 'logistica'), ('Chi sono i tuoi collezionisti (e come tenerli)', 'relazioni'),
    ('Scadenze, commissioni, IVA: il promemoria', 'fisco'), ('Una mostra in 6 settimane: il piano', 'mostre'),
    ('Titolo, anno, tecnica: la scheda perfetta', 'archivio'), ('Prezzo d\'asta e prezzo di mercato', 'aste'),
    ('Come rispondere a «mi fa uno sconto?»', 'prezzi'), ('Backup dell\'archivio: la regola 3-2-1', 'archivio'),
    ('Raccontare un\'opera in 3 frasi', 'comunicazione'), ('Biografia d\'artista che si legge davvero', 'comunicazione'),
    ('Edizioni, firme e numerazione', 'certificati'), ('Il portfolio che apre le porte', 'comunicazione'),
    ('Prestito d\'opera: la lettera giusta', 'contratti'), ('Fine anno: l\'inventario in un pomeriggio', 'archivio'),
]
PALETTES = [('#A85E49', '#142629'), ('#24483F', '#D4AB7C'), ('#142629', '#A85E49'), ('#D4AB7C', '#24483F'), ('#3E2B2B', '#D4AB7C')]


def font(size: int, bold: bool = True):
    names = ['georgiab.ttf', 'georgia.ttf'] if bold else ['georgia.ttf']
    for name in names + ['segoeuib.ttf', 'arialbd.ttf']:
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            continue
    return ImageFont.load_default(size)


def wrap(draw: ImageDraw.ImageDraw, text: str, face, width: int) -> list[str]:
    lines, line = [], ''
    for word in text.split():
        trial = f'{line} {word}'.strip()
        if draw.textlength(trial, font=face) <= width or not line:
            line = trial
        else:
            lines.append(line)
            line = word
    return lines + [line] if line else lines


def slide(path: Path, title: str, kicker: str, number: int, total: int, palette) -> None:
    top, bottom = (tuple(int(p[i:i + 2], 16) for i in (1, 3, 5)) for p in palette)
    image = Image.new('RGB', (1080, 1350))
    draw = ImageDraw.Draw(image)
    for y in range(1350):
        mix = y / 1349
        draw.line([(0, y), (1080, y)], fill=tuple(round(top[c] * (1 - mix) + bottom[c] * mix) for c in range(3)))
    light = '#F4EFE6'
    draw.text((90, 96), kicker.upper(), font=font(34, False), fill='#D4AB7C')
    face = font(92 if number == 1 else 70)
    y = 330 if number == 1 else 400
    for line in wrap(draw, title, face, 900):
        draw.text((90, y), line, font=face, fill=light)
        y += round(face.size * 1.22)
    draw.text((90, 1230), 'repertica', font=font(40), fill=light)
    draw.text((990, 1236), f'{number}/{total}', font=font(34, False), fill='#D4AB7C', anchor='ra')
    image.save(path)


def make_calendar(calendar: Path, first_day: datetime, days: int = 8) -> list[tuple[str, str]]:
    """Folders G01..G<days> with three posts each, plus two undated evergreen posts. Returns (key, title) pairs."""
    calendar.mkdir(parents=True)
    rows, made, topic = [], [], 0
    for day in range(days):
        date = (first_day + timedelta(days=day)).strftime('%Y-%m-%d')
        for number, part, hour in SLOTS:
            title, pillar = TOPICS[topic % len(TOPICS)]
            topic += 1
            folder = calendar / f'G{day + 1:02d}_{date}' / f'{number}_{part}_{pillar}-{topic:02d}'
            make_post(folder, title, pillar, topic)
            rows.append(['Lun', date, hour, 'carosello', title, '5', f'{folder.parent.name}/{folder.name}'])
            made.append((f'G{day + 1:02d}-{number}', title))
    for letter, (title, pillar) in zip('AB', TOPICS[-2:]):
        make_post(calendar / f'BONUS-{letter}_sempreverde-{pillar}', title, pillar, 90 + ord(letter))
        made.append((f'BONUS-{letter}', title))
    with (calendar / 'CALENDARIO.csv').open('w', encoding='utf-8-sig', newline='') as handle:
        writer = csv.writer(handle, delimiter=';')
        writer.writerow(['giorno', 'data', 'ora', 'formato', 'titolo', 'slide', 'cartella'])
        writer.writerows(rows)
    return made


def make_post(folder: Path, title: str, pillar: str, seed: int) -> None:
    folder.mkdir(parents=True)
    palette = PALETTES[seed % len(PALETTES)]
    texts = [title, 'Perché conta più di quanto pensi', 'Cosa fare, passo per passo', 'L\'errore che si vede subito', 'Salva il post e mandalo a un collega']
    for number, text in enumerate(texts, 1):
        slide(folder / f'{number:02d}.png', text, pillar if number == 1 else f'{pillar} · {number - 1}', number, len(texts), palette)
    (folder / 'caption.txt').write_text(
        f'{title}\n\nUn piccolo promemoria per chi vive di arte: poche abitudini, scritte una volta, ti fanno risparmiare ore.\n'
        f'Scorri fino in fondo e dimmi nei commenti qual è la tua.\n\n#artisti #{pillar} #repertica #arteContemporanea', encoding='utf-8')


def demo_automations(service: Service) -> None:
    """Three comment automations on the demo posts (one working, one waiting for the owner, one paused) with a believable
    history: answered, waiting, refused, "check on Instagram", skipped. Everything is invented; nothing is sent anywhere."""
    from repertica_instagram.automations import activation_phrase, user_key
    from repertica_instagram.gui_bridge import Bridge

    now = datetime.now(timezone.utc).replace(microsecond=0)
    stamp = now.isoformat()
    bridge = Bridge(service, now=lambda: now)

    def call(method, **params):
        reply = bridge.handle({'id': 1, 'method': method, 'params': params})
        assert reply['ok'], reply
        return reply['result']

    posts = list(reversed(service.store.published_posts()))                    # newest first, like the profile
    assert len(posts) >= 3, posts
    media = [row['media_id'] for row in posts]
    labels = [service.store.get(row['id'])['manifest']['caption'].strip().split('\n', 1)[0] for row in posts]

    def definition(name, media_id, label, **changes):
        base = {'name': name, 'media_id': media_id, 'media_label': label, 'match_mode': 'ANY_TERM', 'keywords': ['info'],
                'dm_text': 'Ciao {{username}}!', 'destination_url': '', 'destination_title': '', 'reply_enabled': False,
                'reply_variants': [], 'dedupe_mode': 'ONCE_PER_USER', 'starts_at': '', 'ends_at': '', 'include_existing': False}
        return {**base, **changes}

    def start(item):
        shown = call('automation', automation_id=item['id'])['item']
        return call('automation_activate', automation_id=item['id'], phrase=activation_phrase(item['id']), seen_digest=shown['digest'])['item']

    asta = call('automation_save', data=definition(
        "Link all'asta", media[0], labels[0], keywords=['info', 'asta', 'link'],
        dm_text='Ciao {{username}}! Ecco il link per partecipare all\'asta: {{link}}', destination_url='https://repertica.com/asta',
        destination_title='Asta di dicembre', reply_enabled=True,
        reply_variants=['Ti ho scritto in privato!', 'Controlla i messaggi: ti ho mandato il link', '{{username}}, guarda i messaggi privati']))['item']
    call('automation_save', data=definition(
        'Prezzi in privato', media[1], labels[1], match_mode='ANY_TERM', keywords=['prezzo', 'quanto costa'],
        dm_text='Ciao {{username}}, qui trovi il listino aggiornato: {{link}}', destination_url='https://repertica.com/listino',
        destination_title='Listino'))
    guida = call('automation_save', data=definition(
        'Guida alla scheda opera', media[2], labels[2], keywords=['guida'],
        dm_text='Ciao {{username}}! La guida in PDF: {{link}}', destination_url='https://repertica.com/guida',
        destination_title='Guida'))['item']
    start(asta)
    start(guida)
    call('automation_pause', automation_id=guida['id'])

    # The history of the running one, written the way the runner writes it (the runner itself needs a real Meta).
    store = service.automations
    item = store.get(asta['id'])

    def comment(number, username, text, minutes_ago):
        when = (now - timedelta(minutes=minutes_ago)).isoformat()
        return {'id': f'1790000009{number:04d}', 'username': username, 'text': text, 'timestamp': when}

    def event_id(comment_id):
        return next(row['id'] for row in store.events_for(item['id'], 50) if row['comment_id'] == comment_id)

    def record(number, username, text, minutes_ago, **options):
        c = comment(number, username, text, minutes_ago)
        key = user_key(c)
        outcome = store.record_comment(item, c, now_iso=stamp, user_key=key, claim=f'u:{key}', reply_wanted=True, **options)
        return c, outcome

    c, _ = record(1, 'anna_b', "Vorrei info sull'asta!", 190, state='queued', keyword='info')
    store.update_event(event_id(c['id']), stamp, state='done', dm_state='sent', dm_text="Ciao anna_b! Ecco il link per partecipare all'asta: https://repertica.com/asta",
                       dm_at=(now - timedelta(minutes=186)).isoformat(), dm_message_id='demo-m1', reply_state='sent',
                       reply_text='Ti ho scritto in privato!', reply_at=(now - timedelta(minutes=185)).isoformat())
    c, _ = record(2, 'marco.pittore', 'link?', 120, state='queued', keyword='link')
    store.update_event(event_id(c['id']), stamp, state='done', dm_state='sent', dm_text="Ciao marco.pittore! Ecco il link per partecipare all'asta: https://repertica.com/asta",
                       dm_at=(now - timedelta(minutes=116)).isoformat(), dm_message_id='demo-m2', reply_state='sent',
                       reply_text='Controlla i messaggi: ti ho mandato il link', reply_at=(now - timedelta(minutes=116)).isoformat())
    c, _ = record(3, 'luca_art', 'info', 95, state='queued', keyword='info')
    store.update_event(event_id(c['id']), stamp, state='failed', dm_state='failed', reply_state='skipped', reason='META_REFUSED',
                       detail="Meta API HTTP 400 (code 100, subcode 2534014): Questa persona non può ricevere messaggi dall'app", attempts=1)
    c, _ = record(4, 'sara.studio', 'link please', 40, state='queued', keyword='link')
    store.update_event(event_id(c['id']), stamp, state='uncertain', dm_state='uncertain', reply_state='pending', reason='UNCERTAIN',
                       detail='La connessione è caduta mentre il messaggio partiva', attempts=1)
    record(5, 'galleria_nord', 'Quando inizia? info', 4, state='queued', keyword='info')
    record(6, 'repertica_demo', "Scrivete 'info' per il link!", 230, state='skipped', keyword='info', reason='SELF_COMMENT')
    record(7, 'anna_b', 'info anche per un amico', 150, state='queued', keyword='info')        # same person: skipped as a duplicate

    store.media_replace([
        {'id': media[0], 'caption': labels[0], 'media_type': 'CAROUSEL_ALBUM', 'product_type': 'FEED',
         'timestamp': (now - timedelta(days=3)).isoformat(), 'permalink': 'https://www.instagram.com/p/DEMO1/', 'comments_count': 7},
        {'id': '17900000000009999', 'caption': 'Dietro le quinte: lo studio prima della mostra', 'media_type': 'VIDEO', 'product_type': 'REELS',
         'timestamp': (now - timedelta(days=1)).isoformat(), 'permalink': 'https://www.instagram.com/reel/DEMO2/', 'comments_count': 2}], stamp)
    store.state_set('catalog_at', stamp)
    store.state_set('last_run', {'at': (now - timedelta(minutes=3)).isoformat(), 'polled': 2, 'new': 1, 'sent': 0, 'replied': 0,
                                 'uncertain': 0, 'failed': 0, 'skipped': 0})


# What each kind of post "does" in the demo: people reached, then shares, saves and new followers per person reached.
DEMO_FORMATS = {
    'meme-carosello': (950, .034, .021, .0045), 'tip': (430, .008, .031, .0012),
    'originale': (610, .013, .011, .0015), 'dietro-le-quinte': (300, .004, .006, .0008),
}
# Posts published before the calendar starts: (days ago, kind, how well this one did).
DEMO_HISTORY = [
    (40, 'tip', 1.0), (37, 'meme-carosello', .8), (34, 'originale', 1.15), (31, 'tip', 1.4), (28, 'meme-carosello', .9),
    (25, 'dietro-le-quinte', .7), (22, 'tip', 1.2), (19, 'originale', 1.05), (16, 'meme-carosello', .85),
    (14, 'dietro-le-quinte', 1.6), (12, 'meme-carosello', .95), (10, 'tip', 1.1), (9, 'originale', .75), (8, 'meme-carosello', 1.3),
]


def demo_results(service: Service, target: Path) -> None:
    """Numbers for the Results screen: a few weeks of published posts old enough to compare at 7 days, the calendar's
    first posts still young (some without numbers yet), and the follower count growing. All invented."""
    now = datetime.now(timezone.utc).replace(microsecond=0)

    def publish(draft_id, when, media_id):
        with service.store.connect() as con:
            con.execute("UPDATE drafts SET publish_state='published',media_id=?,published_at=? WHERE id=?",
                        (media_id, when.isoformat(), draft_id))

    def readings(draft_id, media_id, published, fmt, strength):
        reach, shares, saves, follows = DEMO_FORMATS[fmt]
        age = (now - published).total_seconds() / 3600
        for milestone, growth in ((24, .6), (72, .85), (168, 1.0), (336, 1.07), (720, 1.12)):
            if milestone > age:
                break
            seen = round(reach * strength * growth)
            metrics = {'reach': seen, 'views': round(seen * 1.4), 'shares': round(seen * shares * strength),
                       'saved': round(seen * saves), 'follows': round(seen * follows * strength),
                       'comments': round(seen * .006), 'likes': round(seen * .07)}
            service.store.snapshot_add(draft_id, media_id, (published + timedelta(hours=milestone, minutes=20)).isoformat(),
                                       milestone, milestone + .3, metrics, [], {}, None)

    for number, (days_ago, fmt, strength) in enumerate(DEMO_HISTORY, 1):
        title, pillar = TOPICS[number % len(TOPICS)]
        slot, hour = (('mattina', 8), ('pranzo', 12), ('sera', 17))[number % 3]         # UTC, about Italian winter time
        published = (now - timedelta(days=days_ago)).replace(hour=hour, minute=1, second=0)
        folder = target / 'storico' / f'{number:02d}'
        make_post(folder, title, pillar, 40 + number)
        draft_id = service.import_folder(folder)['id']
        media_id = f'1790000003{number:04d}'
        service.store.plan_upsert(f'S{number:02d}', '', draft_id, published.isoformat(), f'demo-history:{number}')
        publish(draft_id, published, media_id)
        service.tag_post(draft_id, {'format': fmt, 'slot': slot, 'pillar': pillar})
        readings(draft_id, media_id, published, fmt, strength)

    plan = {entry['key']: entry for entry in service.plan()}
    for key, fmt, slot in (('G01-1', 'tip', 'mattina'), ('G01-2', 'meme-carosello', 'pranzo'), ('G01-3', 'originale', 'sera'),
                           ('G02-1', 'meme-carosello', 'mattina'), ('G02-3', 'tip', 'sera')):
        draft_id = plan[key]['draft_id']
        published = datetime.fromisoformat(plan[key]['planned_at_utc']) + timedelta(minutes=1)
        media_id = service.store.record(draft_id)['media_id']
        publish(draft_id, published, media_id)
        service.tag_post(draft_id, {'format': fmt, 'slot': slot})
        readings(draft_id, media_id, published, fmt, 1.0)

    for days_ago in range(20, -1, -1):
        service.store.account_snapshot_add((now - timedelta(days=days_ago)).isoformat(),
                                           96 + (20 - days_ago) * 2 - days_ago % 3, 19)
    (service.store.base / 'insights-status.json').write_text(
        json.dumps({'at': (now - timedelta(minutes=40)).isoformat(), 'ok': True, 'error': None, 'stored': 2}), encoding='utf-8')


def build(target: Path, days: int = 8) -> None:
    data, calendar = target / 'dati', target / 'calendario'
    target.mkdir(parents=True, exist_ok=True)
    (target / MARKER).write_text('Archivio dimostrativo: tutto inventato, si può cancellare.\n', encoding='utf-8')
    today = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
    keys = make_calendar(calendar, today - timedelta(days=2), days)
    settings = connected_settings(data, expected_username='repertica_demo')
    factory, _ = meta_factory()
    service = Service(settings, meta_factory=factory, r2_factory=FakeUploader)
    results = service.import_calendar(calendar, 'calendario')
    bad = [r for r in results if r['status'] not in ('imported', 'unchanged')]
    assert not bad, bad
    plan = {entry['key']: entry for entry in service.plan()}

    def at(key):
        return plan[key]['planned_at_utc']

    # History: day 1 went out, day 2 went out except the lunch post (the PC was off).
    for key in ('G01-1', 'G01-2', 'G01-3', 'G02-1', 'G02-2', 'G02-3'):
        service.approve(plan[key]['draft_id'])
        service.store.schedule(plan[key]['draft_id'], at(key), None)
        planned = datetime.fromisoformat(at(key))
        service.run_due(planned + (timedelta(hours=3) if key == 'G02-2' else timedelta(minutes=1)))
    # Today and tomorrow: approved and queued; one approved but not queued; one whose date moved after queueing.
    for key in ('G04-1', 'G04-2', 'G04-3', 'G05-1', 'G05-2'):
        service.approve(plan[key]['draft_id'])
    service.schedule_plan(keys=['G04-1', 'G04-3', 'G05-1', 'G05-2'])
    later = datetime.fromisoformat(at('G05-2')) + timedelta(hours=2)
    service.store.plan_set_time('G05-2', later.isoformat())                   # now "orario cambiato"
    # A note to read, a caption the owner reworded, a placeholder that blocks approval, a draft outside the calendar.
    folder = next(calendar.glob('G06_*/3_sera_*'))
    (folder / 'NOTA-prima-di-pubblicare.txt').write_text('Controlla che il prezzo citato nella terza slide sia ancora quello di listino.', encoding='utf-8')
    service.import_calendar(calendar, 'calendario')
    plan = {entry['key']: entry for entry in service.plan()}
    service.set_caption(plan['G07-1']['draft_id'], 'Versione rivista a mano: più corta e più diretta.\n\n#artisti #repertica')
    blocked = plan['G08-2']
    service.set_caption(blocked['draft_id'], 'Questo mese abbiamo raggiunto [N] opere catalogate. Chiudiamo a €[FINAL]! #repertica')
    loose = target / 'fuori-calendario' / 'bozza'
    make_post(loose, 'Bozza creata dall\'assistente, fuori calendario', 'archivio', 5)
    service.import_folder(loose)
    demo_automations(service)
    demo_results(service, target)
    (data / 'run-due-heartbeat.txt').write_text(datetime.now(timezone.utc).isoformat(), encoding='utf-8')
    counts = {}
    for entry in service.plan():
        counts[entry['state']] = counts.get(entry['state'], 0) + 1
    print(f'Archivio dimostrativo pronto in {target}')
    print('Stati:', counts)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('target', type=Path)
    parser.add_argument('--force', action='store_true', help='Ricrea un archivio dimostrativo già presente (solo se porta il file marcatore)')
    parser.add_argument('--print-env', action='store_true', help='Stampa le variabili da impostare per usare l\'archivio')
    parser.add_argument('--days', type=int, default=8, help='Giorni di calendario, 3 post al giorno (default 8; 90 per provare un calendario pieno)')
    args = parser.parse_args()
    if not 8 <= args.days <= 120:
        parser.error('--days va da 8 a 120')
    target = args.target.resolve()
    if args.print_env:
        for key, value in {'REPERTICA_DATA_DIR': str(target / 'dati'), **DEMO_ENV}.items():
            print(f'{key}={value}')
        return 0
    if target.exists() and any(target.iterdir()):
        if not (target / MARKER).is_file():
            print(f'{target} non è vuota e non è un archivio dimostrativo: non la tocco.', file=sys.stderr)
            return 2
        if not args.force:
            print(f'{target} esiste già: usa --force per ricrearla.', file=sys.stderr)
            return 2
        shutil.rmtree(target)
    build(target, args.days)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
