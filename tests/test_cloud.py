"""Cloud publishing, end to end: the real PC code talking to the real Worker code (cloud/), with a fake Instagram.

Needs Node 22 (for the Worker's own test server); skipped without it. No network beyond this computer.
"""
import json
import shutil
import subprocess
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.error import URLError
from urllib.request import Request, urlopen

from support import connected_settings, FakeUploader, make_post, meta_factory
from repertica_instagram import cloud
from repertica_instagram.service import Service

SERVER = Path(__file__).resolve().parents[1] / 'cloud' / 'test' / 'serve.mjs'
NODE = shutil.which('node')
PUBLIC = 'https://cloud.example'
KEY = 'k' * 40          # the one cloud/test/support.mjs expects


@unittest.skipUnless(NODE, 'Node non installato')
class CloudEndToEnd(unittest.TestCase):
    def setUp(self):
        self.server = subprocess.Popen([NODE, str(SERVER)], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                       stderr=subprocess.DEVNULL, text=True)
        self.addCleanup(self._stop)
        self.port = int(self.server.stdout.readline())
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.online = True
        self.sent_requests = []
        factory, self.posted_by_pc = meta_factory()
        self.toasts = []
        self.service = Service(connected_settings(Path(self.tmp.name) / 'data'), meta_factory=factory,
                               r2_factory=FakeUploader, cloud_factory=self._client,
                               notifier=lambda title, body: self.toasts.append((title, body)))
        cloud.write_config(self.service.store.base, PUBLIC, KEY)
        self.now = datetime.now(timezone.utc).replace(microsecond=0)
        self.posts = 0

    def _stop(self):
        self.server.stdin.close()
        self.server.wait(timeout=10)
        self.server.stdout.close()

    def _client(self, url, key):
        def opener(request, timeout=None):
            if not self.online:
                raise URLError('offline')
            self.sent_requests.append(request.data)
            local = Request(request.full_url.replace(PUBLIC, f'http://127.0.0.1:{self.port}'), data=request.data,
                            headers=dict(request.header_items()), method=request.get_method())
            return urlopen(local, timeout=timeout)
        return cloud.CloudClient(url, key, opener=opener)

    def _server(self, path, body=None):
        url = f'http://127.0.0.1:{self.port}{path}'
        data = None if body is None else json.dumps(body).encode()
        with urlopen(Request(url, data=data, method='POST' if path != '/_world' else 'GET'), timeout=20) as response:
            return json.loads(response.read())

    def cloud_minute(self, when):
        return self._server(f'/_run?now={int(when.timestamp())}')

    def queue(self, minutes):
        self.posts += 1
        folder = make_post(Path(self.tmp.name) / 'in', f'post{self.posts}', caption=f'Post numero {self.posts} #arte')
        draft = self.service.import_folder(folder)['id']
        self.service.approve(draft)
        job = self.service.schedule(draft, (self.now + timedelta(minutes=minutes)).isoformat())['job_id']
        return draft, job

    def status(self, job):
        return self.service.store.job(job)['status']

    def run_pc(self, minutes=0):
        return self.service.run_due(self.now + timedelta(minutes=minutes))

    def test_the_cloud_publishes_with_the_pc_off_and_the_pc_learns_about_it_later(self):
        draft, job = self.queue(30)
        self.assertEqual(self.run_pc(), [])                       # the PC copies the post, then is switched off
        self.cloud_minute(self.now + timedelta(minutes=30))
        self.assertEqual(self._server('/_world')['published'], 1)
        results = self.run_pc(600)                                # switched on again hours later
        self.assertEqual([r['status'] for r in results], ['published'])
        record = self.service.store.record(draft)
        self.assertEqual(record['publish_state'], 'published')
        self.assertEqual(record['media_id'], '90001')
        self.assertEqual(self.status(job), 'published')
        self.assertEqual(self.posted_by_pc, [], 'the PC never publishes while the cloud is connected')
        self.assertEqual(self.run_pc(605), [])

    def test_a_due_post_is_never_published_by_the_pc(self):
        self.queue(2)
        self.online = False
        self.run_pc(3)
        self.assertEqual(self.posted_by_pc, [])

    def test_a_cancelled_post_does_not_go_out(self):
        _, job = self.queue(30)
        self.run_pc()
        self.service.cancel_scheduled(job)
        self.cloud_minute(self.now + timedelta(minutes=31))
        self.assertEqual(self._server('/_world')['published'], 0)
        self.assertEqual(self.status(job), 'cancelled')

    def test_without_internet_a_cancellation_is_refused_not_faked(self):
        _, job = self.queue(30)
        self.run_pc()
        self.online = False
        with self.assertRaisesRegex(ValueError, 'resta programmato'):
            self.service.cancel_scheduled(job)
        self.assertEqual(self.status(job), 'scheduled')

    def test_cancelling_too_late_records_the_publication(self):
        draft, job = self.queue(2)
        self.run_pc()
        self.cloud_minute(self.now + timedelta(minutes=2))
        with self.assertRaisesRegex(ValueError, 'Troppo tardi'):
            self.service.cancel_scheduled(job)
        self.assertEqual(self.service.store.record(draft)['publish_state'], 'published')

    def test_changing_the_caption_removes_the_old_text_from_the_cloud(self):
        draft, _ = self.queue(30)
        self.run_pc()
        self.service.set_caption(draft, 'Testo nuovo', cancel_queue=True)
        self.cloud_minute(self.now + timedelta(minutes=31))
        self.assertEqual(self._server('/_world')['published'], 0)

    def test_files_changed_after_approval_are_withdrawn_from_the_cloud(self):
        draft, job = self.queue(30)
        self.run_pc()
        slide = Path(self.service.store.get(draft)['manifest']['images'][0])
        slide.write_bytes(slide.read_bytes() + b'x')
        self.run_pc(1)
        self.cloud_minute(self.now + timedelta(minutes=31))
        self.assertEqual(self._server('/_world')['published'], 0)
        self.assertEqual(self.status(job), 'failed')

    def test_an_uncertain_publication_asks_the_owner_to_look(self):
        draft, job = self.queue(2)
        self.run_pc()
        self._server('/_fail', {'media_publish': 'error'})
        self.cloud_minute(self.now + timedelta(minutes=2))
        self.run_pc(5)
        self.assertEqual(self.status(job), 'needs_review')
        self.assertEqual(self.service.store.record(draft)['publish_state'], 'needs_review')
        self.assertTrue(self.toasts)

    def test_a_long_queue_is_sent_in_batches_and_only_once(self):
        jobs = [self.queue(60 + i)[1] for i in range(23)]
        self.run_pc()
        def queue_requests():
            return [body for body in (json.loads(b) for b in self.sent_requests if b) if 'jobs' in body]
        self.assertEqual([len(b['jobs']) for b in queue_requests()], [20, 3])
        self.run_pc(1)
        self.assertEqual(queue_requests()[-1]['jobs'], [])
        self.assertEqual({self.status(j) for j in jobs}, {'scheduled'})

    def test_a_post_that_never_reached_the_cloud_in_time_is_missed(self):
        _, job = self.queue(2)
        self.service.r2_factory = lambda settings: (_ for _ in ()).throw(RuntimeError('R2 giù'))
        self.run_pc()
        self.assertEqual(self.status(job), 'scheduled')
        self.run_pc(200)
        self.assertEqual(self.status(job), 'missed')

    def test_publishing_by_hand_is_refused_while_the_post_is_in_the_cloud(self):
        draft, _ = self.queue(30)
        with self.assertRaisesRegex(ValueError, 'due volte'):
            self.service.publish(draft)

    def test_a_broken_connection_file_never_falls_back_to_publishing_from_the_pc(self):
        _, job = self.queue(2)
        cloud.config_path(self.service.store.base).write_text('rotto', encoding='utf-8')
        self.run_pc(3)
        self.assertEqual(self.posted_by_pc, [])
        self.assertEqual(self.status(job), 'scheduled')


if __name__ == '__main__':
    unittest.main()
