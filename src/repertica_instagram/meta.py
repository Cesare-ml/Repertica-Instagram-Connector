"""Official Meta Instagram API. No scraping, password sharing, or unofficial endpoints.

Two official setups issue the token, chosen by ``Settings.api_mode`` (pinned in .env by ``connect``):
``instagram`` = Instagram Login (graph.instagram.com, Instagram user token renewed every 60 days) and
``unified`` = Unified Login (graph.facebook.com, business integration system user token). Meta no longer
lets NEW apps set up the first one. Publishing, insights and comments use the same paths in both: only the
host, the way the account is identified and the token lifetime differ.
"""
from __future__ import annotations

from urllib.parse import urlencode
from urllib.request import Request, urlopen
from urllib.error import HTTPError, URLError
import errno
import json
import socket
import ssl
import time

from .settings import Settings
from .validate import validate_public_https_url, validate_media_id, validate_user_tags


class MetaError(RuntimeError):
    """A refusal or a failure talking to Meta.

    ``status`` / ``code`` / ``subcode`` / ``kind`` carry what Meta answered (HTTP status and the Graph error
    numbers), when it did: the automations need them to tell "try again later" from "this will never work".
    """

    def __init__(self, message: str = '', *, status: int | None = None, code: int | None = None,
                 subcode: int | None = None, kind: str | None = None):
        super().__init__(message)
        self.status = status
        self.code = code
        self.subcode = subcode
        self.kind = kind


class MetaNetworkError(MetaError):
    """Transport problem (offline, timeout, DNS): transient, worth trying again later.

    ``before_send``: the request provably never left this PC (no name resolution, connection refused or never
    established), so repeating it cannot double anything. Left False when that is not certain: a timeout while
    waiting for the answer may have come after Meta acted on the request.
    """

    def __init__(self, message: str = '', *, before_send: bool = False, **extra):
        super().__init__(message, **extra)
        self.before_send = before_send


def request_never_sent(exc: BaseException) -> bool:
    """True when this transport error can only have happened before the request reached Meta."""
    reason = exc.reason if isinstance(exc, URLError) and not isinstance(exc, HTTPError) else None
    if reason is None:                  # a bare timeout / reset while reading the answer: Meta may have acted
        return False
    if isinstance(reason, (socket.gaierror, ConnectionRefusedError, ssl.SSLCertVerificationError, TimeoutError)):
        return True                     # urllib wraps only the connect-and-send step in URLError; a read timeout is raised bare
    return getattr(reason, 'errno', None) in (errno.ENETUNREACH, errno.EHOSTUNREACH, errno.ENETDOWN) \
        or getattr(reason, 'winerror', None) in (10050, 10051, 10065)


class MetaPrePublishError(MetaError):
    """Failure BEFORE the final media_publish request was sent.

    Nothing can be live on Instagram when this is raised (only unpublished containers,
    which Meta discards after 24 hours), so the caller may safely try again later.
    """


class MetaAPI:
    def __init__(self, settings: Settings, opener=None, sleep=time.sleep):
        if not settings.meta_ready():
            raise ValueError('IG_ACCESS_TOKEN e IG_USER_ID mancanti: configura .env')
        self.settings=settings
        self._opener=opener or urlopen
        self._sleep=sleep

    def _request(self, method: str, path: str, params: dict | None = None, versioned: bool = True, as_json: bool = False):
        """One call. ``as_json``: send ``params`` as a JSON body (the messaging endpoints expect that)."""
        path=path.lstrip('/')
        prefix=f'{self.settings.graph_version}/' if versioned else ''
        base=f'https://{self.settings.graph_host}/{prefix}{path}'
        body=None
        headers={'Authorization': 'Bearer '+self.settings.access_token,
                 'Accept':'application/json'}
        if method=='GET':
            if params: base += '?' + urlencode(params)
        elif as_json:
            body=json.dumps(params or {}, ensure_ascii=False).encode('utf-8')
            headers['Content-Type']='application/json'
        else:
            body=urlencode(params or {}, doseq=True).encode('utf-8')
            headers['Content-Type']='application/x-www-form-urlencoded'
        req=Request(base,headers=headers,data=body,method=method)
        try:
            with self._opener(req, timeout=30) as resp:
                value=json.loads(resp.read(2_000_000).decode('utf-8'))
        except HTTPError as exc:
            response=exc.read(5000).decode('utf-8',errors='replace')
            error={}
            try:
                error=json.loads(response).get('error',{})
                detail=f'{error.get("type", "API error")}: {error.get("message", "Unknown error")} (code {error.get("code", "?")})'
            except (ValueError,TypeError,AttributeError):
                detail='Risposta non JSON'
            raise MetaError(f'Meta API HTTP {exc.code}: {str(detail).replace(self.settings.access_token, "[REDACTED]")}',
                            status=exc.code,**self._error_fields(error)) from exc
        except (URLError,TimeoutError,OSError) as exc:
            raise MetaNetworkError(f'Connessione a Meta non riuscita: {type(exc).__name__}',
                                   before_send=request_never_sent(exc)) from exc
        except (ValueError,UnicodeDecodeError) as exc:
            raise MetaError('Risposta Meta non valida') from exc
        if not isinstance(value,dict):
            raise MetaError('Risposta API non valida')
        if 'error' in value:
            error=value['error'] if isinstance(value['error'],dict) else {}
            raise MetaError('Errore Meta: '+str(error.get('message','unknown')).replace(self.settings.access_token,'[REDACTED]'),
                            **self._error_fields(error))
        return value

    @staticmethod
    def _error_fields(error) -> dict:
        """The Graph error numbers worth keeping (all optional, all integers or text)."""
        if not isinstance(error,dict):
            return {}
        def number(value):
            return value if isinstance(value,int) and not isinstance(value,bool) else None
        kind=error.get('type')
        return {'code':number(error.get('code')),'subcode':number(error.get('error_subcode')),
                'kind':kind if isinstance(kind,str) else None}

    # Fields that exist only with Instagram Login: Unified Login names the account `id` and has no account_type.
    LOGIN_ONLY_FIELDS=('user_id','account_type')

    def profile(self, fields='user_id,username,account_type,media_count,followers_count'):
        if self.settings.api_mode=='unified':
            return self._unified_profile(fields)
        response=self._request('GET','me',{'fields':fields})
        # Meta examples vary between a profile object and {data:[profile]}; handle both.
        if isinstance(response.get('data'),list) and response['data']:
            return response['data'][0]
        return response

    def _unified_profile(self, fields):
        """With a system user token /me is the system user, so the account is addressed by its id.

        That id is the same number Instagram Login calls ``user_id``; it is returned under both names.
        """
        asked=[f.strip() for f in fields.split(',') if f.strip() and f.strip() not in self.LOGIN_ONLY_FIELDS]
        response=self._request('GET',self.settings.ig_user_id,{'fields':','.join(['id']+[f for f in asked if f!='id'])})
        response['user_id']=response.get('id')
        return response

    def assigned_accounts(self) -> list[dict]:
        """Unified Login: the Instagram professional accounts the owner shared with this token."""
        rows=self._request('GET','me/assigned_instagram_accounts',{'fields':'id,username','limit':100}).get('data')
        return [{'id':str(row['id']),'username':str(row.get('username') or '')}
                for row in rows if isinstance(row,dict) and row.get('id')] if isinstance(rows,list) else []

    def _unified_identity(self):
        match=next((a for a in self.assigned_accounts() if a['id']==str(self.settings.ig_user_id)),None)
        if not match:
            raise MetaError("Il token non dà accesso all'account IG_USER_ID: pubblicazione bloccata")
        username=match['username'] or str(self._unified_profile('username').get('username') or '')
        if self.settings.expected_username and username.lower()!=self.settings.expected_username.lower():
            raise MetaError(f'Account @{username or "?"} diverso da IG_EXPECTED_USERNAME: pubblicazione bloccata')
        return {'user_id':match['id'],'username':username,'account_type':None}

    def check_identity(self):
        if self.settings.api_mode=='unified':
            return self._unified_identity()
        # Request only the fields needed to identify the account. Follower
        # counts and other analytics can be permission-dependent.
        p=self.profile(fields='user_id,username,account_type')
        if str(p.get('user_id'))!=str(self.settings.ig_user_id):
            raise MetaError('ID account Meta differente da IG_USER_ID: pubblicazione bloccata')
        if self.settings.expected_username and p.get('username','').lower()!=self.settings.expected_username.lower():
            raise MetaError(f'Account @{p.get("username", "?")} diverso da IG_EXPECTED_USERNAME: pubblicazione bloccata')
        return p

    def recent_media(self,limit=12):
        limit=max(1,min(30,int(limit)))
        return self._request('GET',f'{self.settings.ig_user_id}/media',{'fields':'id,caption,media_type,timestamp,permalink,media_url,thumbnail_url','limit':limit})

    def comments(self,media_id,limit=25):
        validate_media_id(media_id)
        return self._request('GET',f'{media_id}/comments',{'fields':'id,username,text,timestamp,like_count','limit':max(1,min(50,int(limit)))})

    def reply_comment(self,comment_id,message):
        """The assistants' tool: refused unless REPERTICA_ALLOW_REPLIES=1 (see ``post_comment_reply``)."""
        validate_media_id(comment_id)
        if not self.settings.allow_replies:
            raise ValueError('Risposte disabilitate; imposta REPERTICA_ALLOW_REPLIES=1 solo dopo test')
        return self.post_comment_reply(comment_id,message)

    def post_comment_reply(self,comment_id,message):
        """A public reply under a comment. Used by the automations the owner activated in the app."""
        validate_media_id(comment_id)
        if not isinstance(message,str) or not 1<=len(message.strip())<=1000:
            raise ValueError('Risposta non valida (1-1000 caratteri)')
        return self._request('POST',f'{comment_id}/replies',{'message':message.strip()})

    # Comment fields, richest first: the commenter's scoped id is the stable key to answer once per person, but
    # not every Meta setup offers it on this read, so the plain username is the fallback.
    COMMENT_FIELDS=('id,text,timestamp,username,from{id,username}','id,text,timestamp,username')

    def list_comments(self,media_id,limit=50,after=None) -> dict:
        """One page of the top-level comments of a post, newest first (read-only).

        Returns ``{'data': [{'id','text','timestamp','username','user_id'}], 'next': cursor or None}``.
        """
        validate_media_id(media_id)
        params={'limit':max(1,min(50,int(limit)))}
        if after:
            params['after']=str(after)
        response=None
        for position,fields in enumerate(self.COMMENT_FIELDS):
            try:
                response=self._request('GET',f'{media_id}/comments',{**params,'fields':fields})
                break
            except MetaNetworkError:
                raise
            except MetaError as exc:
                if position==len(self.COMMENT_FIELDS)-1 or exc.code!=100:      # only "no such field" is worth a plainer request
                    raise
        rows=[]
        for item in (response or {}).get('data') or []:
            if not isinstance(item,dict) or not item.get('id'):
                continue
            who=item.get('from') if isinstance(item.get('from'),dict) else {}
            rows.append({'id':str(item['id']),'text':str(item.get('text') or ''),'timestamp':item.get('timestamp'),
                         'username':str(item.get('username') or who.get('username') or '') or None,
                         'user_id':str(who['id']) if who.get('id') else None})
        cursors=((response or {}).get('paging') or {}).get('cursors') or {}
        has_more=bool(((response or {}).get('paging') or {}).get('next'))
        return {'data':rows,'next':cursors.get('after') if has_more else None}

    def private_reply(self,comment_id,message) -> dict:
        """The direct message that answers a comment (Meta's "private reply"): one per comment, within 7 days.

        The call needs no recipient id: Meta delivers it to whoever wrote ``comment_id``.
        """
        validate_media_id(comment_id)
        text=message.strip() if isinstance(message,str) else ''
        if not text or len(text.encode('utf-8'))>1000:
            raise ValueError('Messaggio non valido (da 1 a 1000 byte)')
        result=self._request('POST',f'{self.settings.ig_user_id}/messages',
                             {'recipient':{'comment_id':comment_id},'message':{'text':text}},as_json=True)
        return {'recipient_id':result.get('recipient_id'),'message_id':result.get('message_id')}

    def media_catalog(self,limit=30) -> list[dict]:
        """The latest posts of the account with what a picker needs (read-only)."""
        limit=max(1,min(50,int(limit)))
        fields=('id,caption,media_type,media_product_type,timestamp,permalink,comments_count','id,caption,media_type,timestamp,permalink')
        response=None
        for position,wanted in enumerate(fields):
            try:
                response=self._request('GET',f'{self.settings.ig_user_id}/media',{'fields':wanted,'limit':limit})
                break
            except MetaNetworkError:
                raise
            except MetaError as exc:
                if position==len(fields)-1 or exc.code!=100:
                    raise
        return [{'id':str(item['id']),'caption':str(item.get('caption') or ''),'media_type':item.get('media_type'),
                 'product_type':item.get('media_product_type'),'timestamp':item.get('timestamp'),
                 'permalink':item.get('permalink'),'comments_count':item.get('comments_count')}
                for item in (response or {}).get('data') or [] if isinstance(item,dict) and item.get('id')]

    def insights(self,media_id,metrics):
        validate_media_id(media_id)
        if not isinstance(metrics,list) or not 1<=len(metrics)<=8:
            raise ValueError('metrics: elenco da 1 a 8 metriche')
        allowed={'reach','views','saved','shares','likes','comments','total_interactions','follows','profile_visits'}
        if any(m not in allowed for m in metrics):
            raise ValueError('Metrica non ammessa: '+str(metrics))
        return self._request('GET',f'{media_id}/insights',{'metric':','.join(metrics)})

    # Media-level metrics Meta documents for feed posts (carousels are feed posts).
    # `impressions` is deprecated for media created after 2024-07-02, so it is not requested.
    PERFORMANCE_METRICS=('reach','views','saved','shares','likes','comments','total_interactions','follows','profile_visits')

    @staticmethod
    def parse_insights(response: dict) -> dict:
        """{metric: integer}. Meta returns an EMPTY list, not zeros, when data is unavailable."""
        values={}
        for item in response.get('data') or []:
            if not isinstance(item,dict) or not isinstance(item.get('name'),str):
                continue
            found=None
            series=item.get('values')
            if isinstance(series,list) and series and isinstance(series[0],dict):
                found=series[0].get('value')
            if found is None and isinstance(item.get('total_value'),dict):
                found=item['total_value'].get('value')
            if isinstance(found,int) and not isinstance(found,bool):
                values[item['name']]=found
        return values

    def media_insights(self, media_id: str, metrics=PERFORMANCE_METRICS) -> dict:
        """Read-only. Returns {'values': {...}, 'unavailable': [...], 'error': str|None}.

        Needs the instagram_business_manage_insights permission. A metric that Meta does not
        offer for a post may fail the whole request, so on failure each metric is asked on its
        own (giving up after three failures in a row if nothing came back). Transport errors
        are not swallowed: the caller should try again later.
        """
        validate_media_id(media_id)
        metrics=list(metrics)
        try:
            values=self.parse_insights(self._request('GET',f'{media_id}/insights',{'metric':','.join(metrics)}))
            return {'values':values,'unavailable':[m for m in metrics if m not in values],'error':None}
        except MetaNetworkError:
            raise
        except MetaError as exc:
            last=str(exc)
        values={}; failures=0
        for metric in metrics:
            try:
                values.update(self.parse_insights(self._request('GET',f'{media_id}/insights',{'metric':metric})))
                failures=0
            except MetaNetworkError:
                raise
            except MetaError as exc:
                last=str(exc); failures+=1
                if failures>=3 and not values:
                    break
        return {'values':values,'unavailable':[m for m in metrics if m not in values],'error':None if values else last}

    def media_fields(self, media_id: str) -> dict:
        """Read-only counters on the media object itself (works even when insights do not)."""
        validate_media_id(media_id)
        try:
            return self._request('GET',media_id,{'fields':'like_count,comments_count,media_type,media_product_type,permalink,timestamp'})
        except MetaNetworkError:
            raise
        except MetaError:
            return self._request('GET',media_id,{'fields':'media_type,permalink,timestamp'})

    def publishing_limit(self):
        return self._request('GET',f'{self.settings.ig_user_id}/content_publishing_limit')

    def create_media(self,params):
        return self._request('POST',f'{self.settings.ig_user_id}/media',params)['id']

    # Meta suggests polling a container about once a minute for at most 5 minutes.
    # Images usually finish within seconds, so start quickly and back off.
    CONTAINER_WAITS=(2,4,8,15,30,45,60,60,60)

    # A video takes minutes to be processed: ask less often and for longer.
    REEL_WAITS=(5,10,20,30,60,60,60,60,60,60,60)

    def await_container(self,container_id,waits=None):
        for wait in (*(waits or self.CONTAINER_WAITS),None):
            result=self._request('GET',str(container_id),{'fields':'status_code'})
            status=result.get('status_code','')
            if status in ('FINISHED','PUBLISHED'):
                return status
            if status in ('ERROR','EXPIRED'):
                raise MetaError(f'Container {container_id}: {status}; {result.get("status", "")}')
            if status not in ('IN_PROGRESS',''):
                raise MetaError(f'Stato container inatteso: {status}')
            if wait is not None:
                self._sleep(wait)
        raise MetaError('Instagram non ha finito di preparare il contenuto in tempo: nessun post è stato pubblicato.')

    def publish_carousel(self,urls:list[str],caption:str,user_tags:list[dict]|None=None):
        """Only called after local approval & database claim by the service layer.

        Everything up to the final ``media_publish`` call only builds private containers;
        any failure there is raised as MetaPrePublishError (safe to retry later).
        A failure of ``media_publish`` itself stays an ordinary MetaError: it may or may
        not have gone through, so it is never retried automatically.
        """
        try:
            if not 2<=len(urls)<=20:
                raise ValueError('Carosello richiede 2-20 immagini')
            for url in urls: validate_public_https_url(url)
            user_tags=validate_user_tags(user_tags,len(urls))
            # Media images must remain publicly accessible when Meta fetches them.
            children=[]
            for number,url in enumerate(urls,1):
                params={'image_url':url,'is_carousel_item':'true'}
                slide_tags=[{k:tag[k] for k in ('username','x','y')} for tag in user_tags if tag['slide']==number]
                if slide_tags:
                    params['user_tags']=json.dumps(slide_tags,ensure_ascii=True)
                cid=self.create_media(params)
                self.await_container(cid)
                children.append(cid)
            container=self.create_media({'media_type':'CAROUSEL','children':','.join(children),'caption':caption})
            self.await_container(container)
        except (MetaError,ValueError) as exc:
            raise MetaPrePublishError(str(exc)) from exc
        return self._publish_container(container)

    def publish_photo(self,url:str,caption:str,user_tags:list[dict]|None=None):
        """A post with a single picture. Same promise as publish_carousel about retrying."""
        try:
            validate_public_https_url(url)
            params={'image_url':url,'caption':caption}
            tags=[{k:tag[k] for k in ('username','x','y')} for tag in validate_user_tags(user_tags,1)]
            if tags:
                params['user_tags']=json.dumps(tags,ensure_ascii=True)
            container=self.create_media(params)
            self.await_container(container)
        except (MetaError,ValueError) as exc:
            raise MetaPrePublishError(str(exc)) from exc
        return self._publish_container(container)

    def publish_reel(self,video_url:str,caption:str,cover_url:str|None=None):
        """A reel, also shown in the profile grid. Same promise as publish_carousel about retrying."""
        try:
            validate_public_https_url(video_url)
            params={'media_type':'REELS','video_url':video_url,'caption':caption,'share_to_feed':'true'}
            if cover_url:
                params['cover_url']=validate_public_https_url(cover_url)
            container=self.create_media(params)
            self.await_container(container,self.REEL_WAITS)
        except (MetaError,ValueError) as exc:
            raise MetaPrePublishError(str(exc)) from exc
        return self._publish_container(container)

    def publish_story(self,url:str,video:bool=False):
        """A story: a picture or a short video, with no text. Same promise as publish_carousel about retrying."""
        try:
            validate_public_https_url(url)
            container=self.create_media({'media_type':'STORIES','video_url' if video else 'image_url':url})
            self.await_container(container,self.REEL_WAITS if video else None)
        except (MetaError,ValueError) as exc:
            raise MetaPrePublishError(str(exc)) from exc
        return self._publish_container(container)

    def _publish_container(self,container):
        """The one irreversible call: any failure here is uncertain."""
        published=self._request('POST',f'{self.settings.ig_user_id}/media_publish',{'creation_id':container})
        if not published.get('id'):
            raise MetaError('Pubblicazione senza ID: verifica lo stato prima di ritentare')
        return published['id']

    def refresh_token(self):
        """Extend a still-valid long-lived token by 60 days (Meta: >=24 h old, not expired).

        Returns (new_token, expires_in_seconds). The token is never logged or returned
        in error messages. Instagram Login only: a Unified Login token belongs to a system user and
        its lifetime is set in the Meta configuration, so it is replaced by generating a new one.
        """
        if self.settings.api_mode=='unified':
            raise MetaError('Il token del login unificato non si rinnova da qui: genera un token nuovo su Meta e riesegui connect')
        response=self._request('GET','refresh_access_token',
                               {'grant_type':'ig_refresh_token','access_token':self.settings.access_token},
                               versioned=False)
        token=response.get('access_token')
        expires=response.get('expires_in')
        if not isinstance(token,str) or len(token)<20 or not isinstance(expires,int) or expires<=0:
            raise MetaError('Risposta di rinnovo token non valida: token invariato')
        return token,expires
