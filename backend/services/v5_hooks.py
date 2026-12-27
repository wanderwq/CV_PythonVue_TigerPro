"""Project-scoped transactional outbox. No outbound connection without an operator allowlist."""
import hashlib
import hmac
import http.client
import ipaddress
import json
import os
import threading
import time
from urllib.parse import urlsplit
from flask import current_app
from extensions import db
from models.project import ControlRecord
from services.v5_events import Entry, row, purge

DELAYS=(5,30,120,600,3600)
_lock=threading.Lock()


def target(value):
    # Operator pins the full origin; neither redirects nor proxies are followed.
    url=urlsplit(value)
    allow=current_app.config.get('V5_HOOK_ORIGINS',os.environ.get('V5_HOOK_ORIGINS','')).split(',')
    if (url.scheme+'://'+url.netloc not in allow or not url.hostname or
            url.username or url.password or url.query or url.fragment or len(value)>320 or
            any(ord(c)<33 or ord(c)>126 for c in value) or '\\' in value or
            url.scheme not in ('https','http')):
        raise ValueError('请使用已登记的 HTTPS 接收端，或联系平台管理员配置独立回调白名单')
    if url.scheme=='http':
        ip=ipaddress.ip_address(url.hostname)
        if not ip.is_private or ip.is_link_local or ip.is_unspecified or ip.is_multicast:
            raise ValueError('仅允许已登记的内网 HTTP 地址')
    return url


def enqueue(scope,uid,info,cfg):
    delivery=os.urandom(16).hex()
    return row(scope,'delivery',uid,dict(body=dict(info,delivery=delivery),rev=cfg.data['rev'],
            due=int(time.time()),attempt=0,reason=''),'queued')


def send(cfg,data):
    url=target(cfg['url'])
    client=(http.client.HTTPSConnection if url.scheme=='https' else http.client.HTTPConnection)(
        url.hostname,url.port,timeout=4)
    raw=json.dumps(data,ensure_ascii=False,separators=(',',':')).encode()
    stamp=str(int(time.time()))
    sig=hmac.new(cfg['key'].encode(),stamp.encode()+b'.'+raw,hashlib.sha256).hexdigest()
    try:
        client.request('POST',url.path or '/',raw,{'Content-Type':'application/json',
            'X-Tiger-Time':stamp,'X-Tiger-Delivery':data['delivery'],'X-Tiger-Signature':sig})
        return client.getresponse().status
    finally:
        client.close()


def deliver():
    # Atomic conditional lease; never hold the fleet lock or DB transaction during I/O.
    at=int(time.time())
    queued=Entry.query.filter(Entry.kind=='delivery',Entry.state.in_(('queued','sending')),
        Entry.data['due'].as_integer()<=at)
    job=queued.order_by(Entry.id).first()
    if not job:
        return False
    pos=job.id
    cfg=ControlRecord.query.filter_by(org=job.org,project=job.project,kind='v5hook',subject='subscription').first()
    cfg=cfg.data if cfg else {}
    data=dict(job.data,due=at+60,attempt=job.data['attempt']+1,lease=os.urandom(8).hex())
    claimed=queued.filter(Entry.id==pos).update(dict(state='sending',data=data),synchronize_session=False)
    db.session.commit()
    if not claimed:
        return True
    status=0
    if not cfg.get('enabled') or cfg['rev']!=data['rev']:
        state='cancelled'
        data['reason']='订阅已停用或已更换'
    else:
        try:
            status=send(cfg,data['body'])
        except (OSError,http.client.HTTPException,ValueError):
            pass
        data['reason']='HTTP '+str(status) if status else '接收端不可达'
        state='done' if 200<=status<300 else 'failed'
        if status in (0,408,429) or status>=500:
            if data['attempt']<=len(DELAYS):
                state='queued'
                data['due']=at+DELAYS[data['attempt']-1]
    Entry.query.filter(Entry.id==pos,Entry.data['lease'].as_string()==data['lease']).update(
        dict(state=state,data=data),synchronize_session=False)
    db.session.commit()
    return True


def start():
    app=current_app._get_current_object()
    if app.testing or not _lock.acquire(blocking=False):
        return
    def work():
        last=0
        while True:
            try:
                with app.app_context():
                    if last<time.time()-600:
                        purge(int(time.time()))
                        db.session.commit()
                        last=time.time()
                    if deliver():
                        continue
            except Exception:
                app.logger.exception('事件队列处理失败')
            time.sleep(4)
    threading.Thread(target=work,daemon=True,name='project-notifications').start()
