"""AWS SigV4 R2 upload with Python standard library: no extra cloud SDK dependency."""
from __future__ import annotations

from datetime import datetime, timezone
from hashlib import sha256
from hmac import new as hmac_new
from pathlib import Path
import uuid
from urllib.parse import quote
from urllib.request import Request,urlopen
from urllib.error import HTTPError,URLError

from PIL import Image

from . import __version__
from .media import MAX_VIDEO_BYTES
from .settings import Settings
from .validate import validate_public_https_url


class R2Error(RuntimeError):
    """A hosting failure that says where it happened, so the owner is told what to fix.

    stage: 'storage' (the signed call to R2: keys, bucket), 'network' (R2 unreachable) or 'public'
    (the public address does not serve the image). code: the HTTP status, when there was one.
    """
    def __init__(self,message:str,*,stage:str,code:int|None=None):
        super().__init__(message)
        self.stage=stage
        self.code=code


def hmac_sha(key: bytes, data: str) -> bytes:
    return hmac_new(key,data.encode('utf-8'),'sha256').digest()


def sign_v4(method: str, canonical_path: str, body: bytes, date: datetime,
            host: str, access_key: str, secret: str, content_type: str = 'image/jpeg', body_hash: str | None = None):
    """Returns Authorization and required signed headers for a path-style R2 request."""
    stamp=date.strftime('%Y%m%dT%H%M%SZ')
    short=date.strftime('%Y%m%d')
    body_hash=body_hash or sha256(body).hexdigest()
    headers={'content-type':content_type, 'host':host,
             'x-amz-content-sha256':body_hash,'x-amz-date':stamp}
    signed=';'.join(sorted(headers))
    canonical_headers=''.join(f'{k}:{headers[k]}\n' for k in sorted(headers))
    canonical='\n'.join([method,canonical_path,'',canonical_headers,signed,body_hash])
    scope=f'{short}/auto/s3/aws4_request'
    string_to_sign='\n'.join(['AWS4-HMAC-SHA256',stamp,scope,sha256(canonical.encode()).hexdigest()])
    k_date=hmac_sha(('AWS4'+secret).encode(),short)
    k_region=hmac_sha(k_date,'auto')
    k_service=hmac_sha(k_region,'s3')
    k_signing=hmac_sha(k_service,'aws4_request')
    signature=hmac_new(k_signing,string_to_sign.encode(),'sha256').hexdigest()
    headers['authorization']=(f'AWS4-HMAC-SHA256 Credential={access_key}/{scope}, '
                              f'SignedHeaders={signed}, Signature={signature}')
    return headers


class R2Uploader:
    def __init__(self,settings:Settings,opener=None):
        if not settings.r2_ready():
            raise ValueError('R2 non configurato. Inserisci i 5 parametri R2 in .env o passa public_urls.')
        validate_public_https_url(settings.r2_public_base_url+'/test.jpg')
        self.settings=settings
        self.opener=opener or urlopen

    def _send(self, method:str, key:str, data, content_type:str='image/jpeg', body_hash:str|None=None, length:int|None=None):
        """Signed request on one object key; returns the escaped key. ``data``: bytes, or an open file with its
        ``length`` and ``body_hash``."""
        if not key or '..' in key or key.startswith('/'):
            raise ValueError('Chiave R2 non valida')
        esc_key='/'.join(quote(part,safe='') for part in key.split('/'))
        bucket=quote(self.settings.r2_bucket,safe='')
        path_part=f'/{bucket}/{esc_key}'
        host=f'{self.settings.r2_account_id}.r2.cloudflarestorage.com'
        url=f'https://{host}{path_part}'
        headers=sign_v4(method,path_part,data if body_hash is None else b'',datetime.now(timezone.utc),host,
                        self.settings.r2_access_key_id,self.settings.r2_secret_key,content_type,body_hash)
        if length is not None:
            headers['content-length']=str(length)
        req=Request(url,data=data or None,headers=headers,method=method)
        verb='upload' if method=='PUT' else 'delete'
        try:
            with self.opener(req,timeout=60 if length is None else 600) as resp:
                if resp.status not in (200,201,204):
                    raise R2Error(f'R2 {verb} HTTP {resp.status}',stage='storage',code=resp.status)
        except HTTPError as exc:
            raise R2Error(f'R2 {verb} HTTP {exc.code}; controlla bucket, access key, policy e dominio pubblico',
                          stage='storage',code=exc.code) from exc
        except (URLError,OSError) as exc:
            raise R2Error(f'R2 {verb}: rete non raggiungibile',stage='network') from exc
        return esc_key

    def upload(self, path:Path, key:str) -> str:
        data=path.read_bytes()
        if not data.startswith(b'\xff\xd8\xff'):
            raise ValueError('R2 accetta qui solo JPEG validi')
        if len(data)>30_000_000:
            raise ValueError('JPEG troppo grande (>30MB)')
        esc_key=self._send('PUT',key,data)
        return self.settings.r2_public_base_url+'/'+esc_key

    def upload_video(self, path:Path, key:str) -> str:
        """A reel's video, sent from the disk without loading it all in memory."""
        size=path.stat().st_size
        if size>MAX_VIDEO_BYTES:
            raise ValueError('Video troppo grande (oltre 300 MB)')
        digest=sha256()
        with path.open('rb') as file:
            head=file.read(12)
            if head[4:8] not in (b'ftyp',b'moov',b'mdat',b'wide',b'free',b'skip'):
                raise ValueError('Il file non è un video MP4/MOV')
            file.seek(0)
            for block in iter(lambda: file.read(1<<20), b''):
                digest.update(block)
        content_type='video/quicktime' if path.suffix.lower()=='.mov' else 'video/mp4'
        with path.open('rb') as body:
            esc_key=self._send('PUT',key,body,content_type,digest.hexdigest(),size)
        return self.settings.r2_public_base_url+'/'+esc_key

    def delete(self, key:str) -> None:
        """Remove one object (used only to clean up the hosting self-test)."""
        self._send('DELETE',key,b'')


def check_public_hosting(uploader, probe:Path, opener=urlopen) -> dict:
    """Round trip of the public image hosting: upload a tiny JPEG, fetch it over HTTPS from the
    public address, delete it. Touches nothing on Instagram.

    ``probe`` is where the test image is written first; it is removed again either way.
    """
    key=f'instagram/_healthcheck/{uuid.uuid4().hex[:12]}.jpg'
    try:
        Image.new('RGB',(64,80),'#A85E49').save(probe,'JPEG')
        url=uploader.upload(probe,key)
        try:
            request=Request(url,headers={'User-Agent':f'repertica-instagram-doctor/{__version__}'})
            try:
                with opener(request,timeout=30) as response:
                    content_type=response.headers.get('Content-Type','') if getattr(response,'headers',None) else ''
                    body=response.read(1_000_000)
            except HTTPError as exc:
                raise R2Error(f'Il dominio pubblico risponde HTTP {exc.code}: controlla R2_PUBLIC_BASE_URL e l\'accesso pubblico al bucket',
                              stage='public',code=exc.code) from exc
            except (URLError,OSError) as exc:
                raise R2Error('Il dominio pubblico non è raggiungibile: controlla R2_PUBLIC_BASE_URL',stage='public') from exc
            if not body.startswith(b'\xff\xd8\xff'):
                raise R2Error('Il dominio pubblico non restituisce il JPEG caricato',stage='public')
            if not content_type.lower().startswith('image/jpeg'):
                raise R2Error(f'Content-Type "{content_type}" invece di image/jpeg: Meta potrebbe rifiutare le immagini',stage='public')
        finally:
            try:
                uploader.delete(key)
            except (RuntimeError,AttributeError):
                pass   # leftover 64x80 test image: harmless, the doctor already said so
    finally:
        probe.unlink(missing_ok=True)
    return {'hosting':'ok','public_url_checked':url,'content_type':content_type}
