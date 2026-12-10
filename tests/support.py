"""Shared helpers for tests: fake Meta/R2, calendar fixtures. No network, no real secrets."""
import struct
from dataclasses import replace
from pathlib import Path

from PIL import Image

from repertica_instagram.meta import MetaAPI, MetaError, MetaNetworkError, MetaPrePublishError
from repertica_instagram.service import Service
from repertica_instagram.settings import Settings


def settings_for(tmp, **changes):
    base = Settings(data_dir=Path(tmp), access_token='', ig_user_id='', expected_username='',
                    graph_version='v27.0', r2_account_id='', r2_access_key_id='', r2_secret_key='',
                    r2_bucket='', r2_public_base_url='', logo_path='', allow_replies=False)
    return replace(base, **changes)


def connected_settings(tmp, **changes):
    values = dict(access_token='FAKE_TOKEN', ig_user_id='180000000001',
                  expected_username='repertica', r2_account_id='acct', r2_access_key_id='key',
                  r2_secret_key='secret', r2_bucket='images',
                  r2_public_base_url='https://media.example.com')
    values.update(changes)
    return settings_for(tmp, **values)


def meta_factory(outcomes=None, posted=None, world=None):
    """Meta stand-in driven by a script: 'ok', 'identity_fail', 'pre' or 'uncertain'.

    The script is consumed one entry per publish attempt (identity_fail is consumed by
    the identity check that precedes it). ``world`` steers what Instagram "knows":
    {'insights': {media_id: {metric: value}}, 'fields': {media_id: {...}}, 'followers': int,
    'offline': bool, 'calls': []}. A media id without insights answers like a refused permission.
    """
    outcomes = [] if outcomes is None else outcomes
    posted = [] if posted is None else posted
    world = {} if world is None else world
    world.setdefault('insights', {})
    world.setdefault('fields', {})
    world.setdefault('followers', 1000)
    world.setdefault('offline', False)
    world.setdefault('calls', [])

    class FakeMeta:
        def __init__(self, settings):
            pass

        def check_identity(self):
            if outcomes and outcomes[0] == 'identity_fail':
                outcomes.pop(0)
                raise MetaError('rete assente')
            return {'user_id': '180000000001', 'username': 'repertica'}

        def profile(self, fields='user_id,username'):
            world['calls'].append(('profile', fields))
            if world['offline']:
                raise MetaNetworkError('rete assente')
            return {'user_id': '180000000001', 'username': 'repertica',
                    'followers_count': world['followers'], 'media_count': len(posted)}

        def media_insights(self, media_id, metrics=MetaAPI.PERFORMANCE_METRICS):
            world['calls'].append(('insights', media_id))
            if world['offline']:
                raise MetaNetworkError('rete assente')
            data = world['insights'].get(media_id)
            if data is None:
                return {'values': {}, 'unavailable': list(metrics), 'error': '(#10) Application does not have permission'}
            return {'values': dict(data), 'unavailable': [m for m in metrics if m not in data], 'error': None}

        def media_fields(self, media_id):
            if world['offline']:
                raise MetaNetworkError('rete assente')
            return dict(world['fields'].get(media_id, {}))

        def publish_photo(self, url, caption, user_tags=None):
            return self.publish_carousel([url], caption)

        def publish_story(self, url, video=False):
            return self.publish_carousel([url], '')

        def publish_reel(self, video_url, caption, cover_url=None):
            return self.publish_carousel([video_url] + ([cover_url] if cover_url else []), caption)

        def publish_carousel(self, urls, caption):
            step = outcomes.pop(0) if outcomes else 'ok'
            if step == 'pre':
                raise MetaPrePublishError('immagine non scaricabile')
            if step == 'uncertain':
                raise MetaError('timeout in media_publish')
            posted.append((urls, caption))
            return '1800000%04d' % len(posted)

    return FakeMeta, posted


class FakeUploader:
    def __init__(self, settings):
        self.deleted = []

    def upload(self, path, key):
        return 'https://media.example.com/' + key

    def upload_video(self, path, key):
        return 'https://media.example.com/' + key

    def delete(self, key):
        self.deleted.append(key)


def make_video(path, seconds=8, width=1080, height=1920, turned=False):
    """A tiny file with the structure of a phone video: data first, index at the end. It cannot be played."""
    def box(name, payload):
        return struct.pack('>I4s', 8 + len(payload), name) + payload

    start = box(b'ftyp', b'isom\0\0\0\0isomiso2')
    data = box(b'mdat', bytes(range(256)) * 4)
    movie = box(b'mvhd', struct.pack('>IIIII', 0, 0, 0, 1000, int(seconds * 1000)) + bytes(80))
    one = 0x00010000
    matrix = (0, one, 0, -one, 0, 0, 0, 0, 0x40000000) if turned else (one, 0, 0, 0, one, 0, 0, 0, 0x40000000)
    track = box(b'tkhd', bytes(40) + struct.pack('>9i', *matrix) + struct.pack('>II', width << 16, height << 16))
    offsets = box(b'stco', struct.pack('>III', 0, 1, len(start) + 8))
    track = box(b'trak', track + box(b'mdia', box(b'minf', box(b'stbl', offsets))))
    path = Path(path)
    path.write_bytes(start + data + box(b'moov', movie + track))
    return path


def ready_service(tmp, outcomes=None, world=None, **changes):
    factory, posted = meta_factory(outcomes, world=world)
    service = Service(connected_settings(tmp, **changes), meta_factory=factory, r2_factory=FakeUploader)
    return service, posted


def make_post(root, name, caption='Una caption di prova\n\n#repertica #arte', slides=3,
              note=None, size=(400, 500), mode='RGB'):
    """One calendar folder with solid-colour slides, caption.txt and an optional note."""
    folder = Path(root) / name
    folder.mkdir(parents=True)
    colours = ['#A85E49', '#24483F', '#D4AB7C', '#142629']
    for number in range(1, slides + 1):
        colour = colours[(number - 1) % len(colours)]
        image = Image.new(mode, size, colour if mode == 'RGB' else colour + '80')
        image.save(folder / f'{number:02d}.png')
    if caption is not None:
        (folder / 'caption.txt').write_text(caption, encoding='utf-8')
    if note:
        (folder / 'NOTA-prima-di-pubblicare.txt').write_text(note, encoding='utf-8')
    return folder
