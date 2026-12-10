import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from dataclasses import replace
from datetime import datetime, timezone, timedelta
from unittest.mock import patch
from PIL import Image

from repertica_instagram.settings import Settings
from repertica_instagram.render import draw_slide,render_carousel
from repertica_instagram.store import Store
from repertica_instagram.service import Service
from repertica_instagram.validate import validate_public_https_url,parse_datetime
from repertica_instagram.meta import MetaAPI
from repertica_instagram.r2 import R2Uploader
from repertica_instagram.mcp import rpc_response,TOOLS


SAMPLE=[
    {'layout':'cover','eyebrow':'Repertica Auctions','title':'L\'arte indipendente','body':'Una piattaforma per gli artisti.'},
    {'layout':'content','title':'Le tue opere','body':'Storie, possibilità, nuovi pubblici.'},
    {'layout':'cta','title':'Scopri Repertica','body':'auctions.repertica.com'},
]


def settings_for(tmp):
    return Settings(data_dir=Path(tmp),access_token='',ig_user_id='',expected_username='',graph_version='v27.0',
                    r2_account_id='',r2_access_key_id='',r2_secret_key='',r2_bucket='',r2_public_base_url='',
                    logo_path='',allow_replies=False)


class TestRendering(unittest.TestCase):
    def test_sizes_and_preview(self):
        with tempfile.TemporaryDirectory() as d:
            paths,prev=render_carousel(SAMPLE,Path(d))
            self.assertEqual(len(paths),3)
            self.assertTrue(Path(prev).is_file())
            with Image.open(paths[0]) as check:
                self.assertEqual(check.size,(1080,1350))
            self.assertTrue(Path(paths[0]).read_bytes().startswith(b'\xff\xd8\xff'))
    def test_square(self):
        im=draw_slide(SAMPLE[0],1,3,size='square')
        self.assertEqual(im.size,(1080,1080))
    def test_official_mark_default_and_custom_override(self):
        with tempfile.TemporaryDirectory() as d:
            logo=Path(d)/'brand.png'
            Image.new('RGBA',(100,100),'#ab8737').save(logo)
            with patch('repertica_instagram.render.bundled_mark_path',return_value=logo):
                rendered=draw_slide(SAMPLE[0],1,3)
                self.assertEqual(rendered.getpixel((115,112)),(171,135,55))
                custom=draw_slide(SAMPLE[0],1,3,logo_path=str(logo))
                self.assertEqual(custom.getpixel((115,112)),(171,135,55))

    def test_artwork_not_cropped(self):
        with tempfile.TemporaryDirectory() as d:
            img=Path(d)/'art.png'
            Image.new('RGB',(800,300),'red').save(img)
            rendered=draw_slide({'layout':'artwork','title':'Opera originale','image_path':str(img)},1,2)
            self.assertEqual(rendered.size,(1080,1350))
    def test_overlong_title(self):
        with self.assertRaises(ValueError):
            draw_slide({'layout':'cover','title':'x '*200},1,2)
    def test_no_crop_photo_is_preserved(self):
        with tempfile.TemporaryDirectory() as d:
            img=Path(d)/'test.png'
            Image.new('RGB',(100,900),'#bc642d').save(img)
            rendered=draw_slide({'layout':'artwork','title':'Opera','image_path':str(img)},1,2)
            self.assertEqual(rendered.getpixel((550,500)),(188,100,45))


class TestStore(unittest.TestCase):
    def test_approval_is_bound_to_files(self):
        with tempfile.TemporaryDirectory() as d:
            service=Service(settings_for(d))
            draft=service.create_carousel(SAMPLE,'Caption')
            with self.assertRaisesRegex(ValueError,'approvata'):
                service.store.ensure_approved(draft['id'])
            service.store.approve(draft['id'])
            service.store.ensure_approved(draft['id'])
            with open(draft['images'][0],'ab') as out:out.write(b'TAMPER')
            with self.assertRaisesRegex(ValueError,'modificata'):
                service.store.ensure_approved(draft['id'])

    def test_approval_is_also_bound_to_preview(self):
        with tempfile.TemporaryDirectory() as d:
            service=Service(settings_for(d))
            draft=service.create_carousel(SAMPLE,'Caption')
            service.store.approve(draft['id'])
            with open(draft['preview'],'ab') as out:out.write(b'PREVIEW-TAMPER')
            with self.assertRaisesRegex(ValueError,'modificata'):
                service.store.ensure_approved(draft['id'])

    def test_schedule_prevents_duplicates_and_cancel(self):
        with tempfile.TemporaryDirectory() as d:
            svc=Service(settings_for(d))
            draft=svc.create_carousel(SAMPLE,'Caption')
            svc.store.approve(draft['id'])
            one=svc.store.schedule(draft['id'],(datetime.now(timezone.utc)+timedelta(days=1)).isoformat())
            with self.assertRaisesRegex(ValueError,'già programmata'):
                svc.store.schedule(draft['id'],(datetime.now(timezone.utc)+timedelta(days=2)).isoformat())
            svc.store.cancel_job(one)
            self.assertEqual(svc.store.list_jobs()[0]['status'],'cancelled')

    def test_atomic_claim(self):
        with tempfile.TemporaryDirectory() as d:
            svc=Service(settings_for(d))
            draft=svc.create_carousel(SAMPLE,'Caption')
            svc.store.approve(draft['id'])
            svc.store.claim_publish(draft['id'])
            with self.assertRaisesRegex(ValueError,'stato'):
                svc.store.claim_publish(draft['id'])
            svc.store.finish_publish(draft['id'],'1800000000000')
            self.assertEqual(svc.store.record(draft['id'])['publish_state'],'published')


class TestApprovedHostedURLs(unittest.TestCase):
    def test_external_urls_must_be_bound_before_approval(self):
        with tempfile.TemporaryDirectory() as d:
            svc=Service(settings_for(d))
            draft=svc.create_carousel(SAMPLE,'Caption')
            urls=['https://media.example.com/%d.jpg' % n for n in range(3)]
            svc.store.approve(draft['id'])
            with self.assertRaisesRegex(ValueError,'URL non approvati'):
                svc.ensure_hosting(draft['images'],urls)
            result=svc.bind_public_urls(draft['id'],urls)
            self.assertEqual(result['public_urls'],urls)
            with self.assertRaisesRegex(ValueError,'non approvata'):
                svc.store.ensure_approved(draft['id'])
            svc.store.approve(draft['id'])
            manifest=svc.get_draft(draft['id'])['manifest']
            self.assertEqual(manifest['public_urls'],urls)
            self.assertEqual(svc.ensure_hosting(draft['images'],None,manifest['public_urls']),urls)
            with self.assertRaisesRegex(ValueError,'non approvati'):
                svc.ensure_hosting(draft['images'],['https://evil.example.com/a.jpg']*3,urls)
            # Silent mutation of the approved URLs also blocks publication.
            path=Path(d)/'drafts'/draft['id']/'manifest.json'
            manifest['public_urls'][0]='https://evil.example.com/fake.jpg'
            path.write_text(json.dumps(manifest),encoding='utf-8')
            with self.assertRaisesRegex(ValueError,'modificata'):
                svc.store.ensure_approved(draft['id'])

    def test_urls_cannot_be_rebound_while_job_is_scheduled(self):
        with tempfile.TemporaryDirectory() as d:
            svc=Service(settings_for(d))
            draft=svc.create_carousel(SAMPLE,'Caption')
            urls=['https://media.example.com/a.jpg']*3
            svc.bind_public_urls(draft['id'],urls)
            svc.store.approve(draft['id'])
            when=(datetime.now(timezone.utc)+timedelta(days=1)).isoformat()
            job=svc.store.schedule(draft['id'],when,urls)
            with self.assertRaisesRegex(ValueError,'annulla'):
                svc.bind_public_urls(draft['id'],['https://media.example.com/b.jpg']*3)
            svc.store.cancel_job(job)
            svc.bind_public_urls(draft['id'],['https://media.example.com/b.jpg']*3)
            with self.assertRaisesRegex(ValueError,'approvata'):
                svc.store.ensure_approved(draft['id'])

    def test_mock_publication_uses_exact_approved_urls(self):
        with tempfile.TemporaryDirectory() as d:
            s=replace(settings_for(d),access_token='FAKE_TOKEN',ig_user_id='180000000001')
            posted=[]
            class Meta:
                def __init__(self,settings): pass
                def check_identity(self): return {'username':'repertica'}
                def publish_carousel(self,urls,caption): posted.append((urls,caption));return '180000009999'
            svc=Service(s,meta_factory=Meta)
            draft=svc.create_carousel(SAMPLE,'Caption')
            urls=['https://media.example.com/a.jpg']*3
            svc.bind_public_urls(draft['id'],urls)
            svc.store.approve(draft['id'])
            result=svc.publish(draft['id'])
            self.assertEqual(result['media_id'],'180000009999')
            self.assertEqual(posted,[ (urls,'Caption') ])


class TestMeta(unittest.TestCase):
    def test_uses_user_id_not_app_scoped_id(self):
        s=replace(settings_for('/tmp'),access_token='FAKE_TOKEN',ig_user_id='180000000001',expected_username='repertica')
        requests=[]
        class R:
            def __init__(self,data):self.data=data
            def __enter__(self):return self
            def __exit__(self,*args):return None
            def read(self,*args):return json.dumps(self.data).encode()
        def opener(request,timeout):
            requests.append(request)
            return R({'id':'999','user_id':'180000000001','username':'repertica'})
        api=MetaAPI(s,opener=opener)
        self.assertEqual(api.check_identity()['user_id'],s.ig_user_id)
        self.assertIn('fields=user_id%2Cusername',requests[0].full_url)
        self.assertNotIn('FAKE_TOKEN',requests[0].full_url)

    def test_carousel_flow_creates_children_then_parent_then_publishes(self):
        s=replace(settings_for('/tmp'),access_token='FAKE_TOKEN',ig_user_id='180000000001')
        requests=[]
        class R:
            def __init__(self,data):self.data=data
            def __enter__(self):return self
            def __exit__(self,*args):return None
            def read(self,*args):return json.dumps(self.data).encode()
        def opener(request,timeout):
            requests.append((request.get_method(),request.full_url,request.data.decode() if request.data else None))
            if request.get_method()=='GET':return R({'status_code':'FINISHED'})
            if 'media_publish' in request.full_url:return R({'id':'111222333444'})
            return R({'id':str(len([r for r in requests if r[0]=='POST']))})
        api=MetaAPI(s,opener=opener,sleep=lambda _:None)
        media_id=api.publish_carousel(['https://images.example.com/a.jpg','https://images.example.com/b.jpg'],'Caption')
        self.assertEqual(media_id,'111222333444')
        self.assertEqual(len([r for r in requests if r[0]=='POST']),4)
        self.assertIn('media_type=CAROUSEL',requests[4][2])

    def test_artist_tags_are_sent_on_the_corresponding_carousel_item(self):
        from urllib.parse import parse_qs
        s=replace(settings_for('/tmp'),access_token='FAKE_TOKEN',ig_user_id='180000000001')
        requests=[]
        class R:
            def __init__(self,data): self.data=data
            def __enter__(self): return self
            def __exit__(self,*args): return None
            def read(self,*args): return json.dumps(self.data).encode()
        def opener(request,timeout):
            requests.append((request.get_method(),request.full_url,request.data.decode() if request.data else None))
            if request.get_method()=='GET': return R({'status_code':'FINISHED'})
            if 'media_publish' in request.full_url: return R({'id':'111222333444'})
            return R({'id':str(len([r for r in requests if r[0]=='POST']))})
        api=MetaAPI(s,opener=opener,sleep=lambda _:None)
        api.publish_carousel(['https://images.example.com/a.jpg','https://images.example.com/b.jpg'], 'Caption',
                             user_tags=[{'slide':2,'username':'artist_name','x':0.5,'y':0.65}])
        posts=[parse_qs(r[2]) for r in requests if r[0]=='POST']
        self.assertNotIn('user_tags',posts[0])
        self.assertEqual(json.loads(posts[1]['user_tags'][0]),[{'username':'artist_name','x':0.5,'y':0.65}])
        self.assertNotIn('user_tags',posts[2])


class TestR2(unittest.TestCase):
    def test_signed_upload(self):
        with tempfile.TemporaryDirectory() as d:
            file=Path(d)/'slide.jpg'
            Image.new('RGB',(20,20),'white').save(file,'JPEG')
            s=replace(settings_for(d),r2_account_id='acct123',r2_access_key_id='KEYID',
                r2_secret_key='SECRET',r2_bucket='images',r2_public_base_url='https://media.example.com')
            got=[]
            class R:
                status=200
                def __enter__(self):return self
                def __exit__(self,*args):return None
            def opener(request,timeout):
                got.append(request)
                return R()
            u=R2Uploader(s,opener=opener)
            self.assertEqual(u.upload(file,'instagram/slide-01.jpg'),'https://media.example.com/instagram/slide-01.jpg')
            self.assertTrue(got[0].get_header('Authorization').startswith('AWS4-HMAC-SHA256'))


class TestMCP(unittest.TestCase):
    def test_handshake_and_tools(self):
        with tempfile.TemporaryDirectory() as d:
            service=Service(settings_for(d))
            handshake=rpc_response({'jsonrpc':'2.0','id':1,'method':'initialize','params':{'protocolVersion':'2025-11-25'}},service)
            self.assertEqual(handshake['result']['protocolVersion'],'2025-11-25')
            legacy_fallback=rpc_response({'jsonrpc':'2.0','id':20,'method':'initialize','params':{'protocolVersion':'2026-07-28'}},service)
            self.assertEqual(legacy_fallback['result']['protocolVersion'],'2025-11-25')
            listing=rpc_response({'jsonrpc':'2.0','id':2,'method':'tools/list'},service)
            self.assertGreaterEqual(len(listing['result']['tools']),10)
            status=rpc_response({'jsonrpc':'2.0','id':3,'method':'tools/call','params':{'name':'repertica_instagram_status','arguments':{}}},service)
            self.assertFalse(status['result']['isError'])
            post=rpc_response({'jsonrpc':'2.0','id':4,'method':'tools/call','params':{'name':'repertica_publish_carousel','arguments':{'draft_id':'fake'}}},service)
            self.assertTrue(post['result']['isError'])

    def test_modern_protocol_discovery_tools_and_validation(self):
        with tempfile.TemporaryDirectory() as d:
            service=Service(settings_for(d))
            env={'io.modelcontextprotocol/protocolVersion':'2026-07-28',
                 'io.modelcontextprotocol/clientCapabilities':{},
                 'io.modelcontextprotocol/clientInfo':{'name':'Codex','version':'1.0'}}
            def call(method, req_id, **params):
                return rpc_response({'jsonrpc':'2.0','id':req_id,'method':method,
                                     'params':{**params,'_meta':env}},service)
            discovery=call('server/discover',1)
            self.assertIn('2026-07-28',discovery['result']['supportedVersions'])
            self.assertEqual(discovery['result']['resultType'],'complete')
            self.assertIn('io.modelcontextprotocol/serverInfo',discovery['result']['_meta'])
            self.assertEqual(discovery['result']['cacheScope'],'private')
            listing=call('tools/list',2)
            self.assertIn('repertica_create_carousel',[x['name'] for x in listing['result']['tools']])
            self.assertEqual(listing['result']['resultType'],'complete')
            status=call('tools/call',3,name='repertica_instagram_status',arguments={})
            self.assertFalse(status['result']['isError'])
            self.assertEqual(status['result']['resultType'],'complete')
            missing=rpc_response({'jsonrpc':'2.0','id':4,'method':'server/discover','params':{}},service)
            self.assertEqual(missing['error']['code'],-32602)
            wrong_version=rpc_response({'jsonrpc':'2.0','id':5,'method':'tools/list',
                                         'params':{'_meta':{'io.modelcontextprotocol/protocolVersion':'2099-01-01'}}},service)
            self.assertEqual(wrong_version['error']['code'],-32602)
            self.assertIsNone(rpc_response({'jsonrpc':'2.0','method':'notifications/initialized'},service))

    def test_urls_block_local(self):
        for url in ('http://example.com/a.jpg','https://localhost/a.jpg','https://127.0.0.1/a.jpg','https://192.168.1.50/a.jpg'):
            with self.assertRaises(ValueError):validate_public_https_url(url)
        self.assertEqual(validate_public_https_url('https://media.repertica.com/image.jpg'),'https://media.repertica.com/image.jpg')

    def test_scheduling_requires_timezone(self):
        with self.assertRaises(ValueError):parse_datetime('2026-12-10T18:00:00')


if __name__=='__main__':unittest.main()

class TestEndToEndService(unittest.TestCase):
    def test_approved_draft_publishes_once_via_mock_r2(self):
        with tempfile.TemporaryDirectory() as d:
            s=replace(settings_for(d),access_token='FAKE_TOKEN',ig_user_id='180000000001',
                      r2_account_id='acct',r2_access_key_id='akey',r2_secret_key='asecret',
                      r2_bucket='images',r2_public_base_url='https://media.example.com')
            publish_events=[]
            class FakeMeta:
                def __init__(self,settings):pass
                def check_identity(self):return {'user_id':'180000000001','username':'repertica'}
                def publish_carousel(self,urls,caption):
                    publish_events.append((urls,caption))
                    return '180012341234'
            class FakeUploader:
                def __init__(self,settings):pass
                def upload(self,path,key):return 'https://media.example.com/'+key
            service=Service(s,meta_factory=FakeMeta,r2_factory=FakeUploader)
            draft=service.create_carousel(SAMPLE,'Test posting')
            with self.assertRaisesRegex(ValueError,'approvata'):
                service.publish(draft['id'])
            service.store.approve(draft['id'])
            result=service.publish(draft['id'])
            self.assertEqual(result['state'],'published')
            self.assertEqual(len(publish_events),1)
            self.assertEqual(len(publish_events[0][0]),3)
            with self.assertRaisesRegex(ValueError,'già pubblicata'):
                service.publish(draft['id'])

    def test_scheduled_job_is_executed_when_due(self):
        with tempfile.TemporaryDirectory() as d:
            s=replace(settings_for(d),access_token='FAKE_TOKEN',ig_user_id='180000000001')
            class FakeMeta:
                def __init__(self,settings):pass
                def check_identity(self):return {'user_id':'180000000001','username':'repertica'}
                def publish_carousel(self,urls,caption):return '180000005555'
            service=Service(s,meta_factory=FakeMeta)
            draft=service.create_carousel(SAMPLE,'Caption')
            urls=['https://public.example.com/a.jpg']*3
            service.bind_public_urls(draft['id'],urls)
            service.store.approve(draft['id'])
            job_id=service.store.schedule(draft['id'],(datetime.now(timezone.utc)-timedelta(minutes=1)).isoformat(),urls)
            results=service.run_due()
            self.assertEqual(results[0]['status'],'published')
            self.assertEqual(results[0]['job_id'],job_id)
            self.assertEqual(service.run_due(),[])
