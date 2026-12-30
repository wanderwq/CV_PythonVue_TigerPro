"""Single-upstream worker. Bind a private Unix socket, never a network listener."""
import argparse
import base64
import hashlib
import json
import os
from pathlib import Path
import socketserver
import threading
import time
from urllib.parse import urlsplit

import requests


def clean(req,model):
    if req['purpose']=='models':
        return None
    payload=req['body']
    if req['purpose'] not in ('manual','application') or req['model']!=model or payload['model']!=model:
        raise ValueError()
    count=payload['max_tokens']
    msgs=payload['messages']
    if type(count)!=int or not 1<=count<=4096 or not isinstance(msgs,list) or len(msgs) not in (1,2):
        raise ValueError()
    safe=[]
    if len(msgs)==2:
        system=msgs[0]['content']
        if req['purpose']!='application' or msgs[0]['role']!='system' or not isinstance(system,str) or len(system)>2048:
            raise ValueError()
        safe.append(dict(role='system',content=system))
    text,image=msgs[-1]['content']
    content=text['text']
    url=image['image_url']['url']
    prefix='data:image/jpeg;base64,'
    if (msgs[-1]['role']!='user' or text['type']!='text' or image['type']!='image_url'
            or not isinstance(content,str) or not 0<len(content)<=8000
            or not isinstance(url,str) or not url.startswith(prefix) or len(url)>1750000):
        raise ValueError()
    raw=base64.b64decode(url[len(prefix):],validate=True)
    if not raw.startswith(b'\xff\xd8\xff') or not raw.endswith(b'\xff\xd9'):
        raise ValueError()
    safe.append(dict(role='user',content=[dict(type='text',text=content),
                        dict(type='image_url',image_url=dict(url=url))]))
    return dict(model=model,max_tokens=count,messages=safe)


class Worker(socketserver.StreamRequestHandler):
    gate=threading.Condition()
    busy=False
    queue=[]
    last=(None,None)

    @classmethod
    def next_request(cls):
        if not cls.queue:
            return None
        # FIFO within a tenant/device. Rotate tenants first and devices second.
        priority=max(t[0] for t in cls.queue)
        pending=[t for t in cls.queue if t[0]==priority]
        return next((t for t in pending if t[1]!=cls.last[0]),
                    next((t for t in pending if t[2]!=cls.last[1]),pending[0]))

    def run_model(self,req):
        cfg=self.server.cfg
        model=cfg['model']
        body=clean(req,model)
        # Restricted validation pools can be bound to one public JPEG.
        if body and cfg.get('sample_sha256'):
            image=body['messages'][-1]['content'][1]['image_url']['url'].split(',',1)[1]
            if (req['purpose']!='manual' or
                    hashlib.sha256(base64.b64decode(image)).hexdigest()!=cfg['sample_sha256']):
                raise ValueError()
        priority=req['purpose']=='application'
        with Worker.gate:
            ticket=(priority,req['org'],req['device'],object())
            if len(Worker.queue)>=32 or sum(t[:3]==ticket[:3] for t in Worker.queue)>=2:
                return dict(error='busy')
            Worker.queue.append(ticket)
            try:
                deadline=time.monotonic()+(8 if priority else 2)
                while Worker.busy or Worker.next_request() is not ticket:
                    if not Worker.gate.wait(max(0,deadline-time.monotonic())):
                        return dict(error='busy')
                if req['expires']<time.time():
                    return dict(error='expired')
                Worker.busy=True
                Worker.last=ticket[1:3]
            finally:
                Worker.queue.remove(ticket)
                Worker.gate.notify_all()
        try:
            with requests.Session() as s:
                s.trust_env=False
                if cfg.get('key_file'):
                    s.headers['Authorization']='Bearer '+Path(cfg['key_file']).read_text().strip()
                url=cfg['endpoint'].rstrip('/')+('/v1/chat/completions' if body else '/v1/models')
                with s.request('POST' if body else 'GET',url,json=body,timeout=(3,35),stream=True,
                               allow_redirects=False) as response:
                    if response.status_code!=200:
                        return dict(error='offline')
                    data=json.loads(response.raw.read(196609,decode_content=True))
            if req['expires']<time.time():
                return dict(error='expired')
            if not body:
                if model in [i['id'] for i in data['data']]:
                    return dict(data=[dict(id=model)])
                return dict(error='model')
            item=data['choices'][0]
            text=item['message']['content']
            if data.get('model',model)!=model or not isinstance(text,str) or not 0<len(text)<=65536:
                raise ValueError()
            self.tokens=int(data.get('usage',{}).get('total_tokens',0))
            return dict(model=model,choices=[dict(message=dict(content=text),finish_reason=item.get('finish_reason'))])
        finally:
            with Worker.gate:
                Worker.busy=False
                Worker.gate.notify_all()

    def handle(self):
        self.request.settimeout(8)
        start=time.monotonic()
        org=tokens=0
        purpose='denied'
        try:
            line=self.rfile.readline(2000000)
            if not line.endswith(b'\n'):
                raise ValueError()
            req=json.loads(line)
            org=int(req['org'])
            if req['purpose'] in ('models','application','manual'):
                purpose=req['purpose']
            if self.server.cfg.get('device') and req['device']!=self.server.cfg['device']:
                raise ValueError()
            reply=self.run_model(req)
            tokens=getattr(self,'tokens',0)
        except requests.RequestException:
            reply=dict(error='offline')
        except Exception:
            reply=dict(error='invalid')
        print(json.dumps(dict(org=org,purpose=purpose,ms=round((time.monotonic()-start)*1000),
                              tokens=tokens,status=reply.get('error','ok'))),flush=True)
        self.wfile.write(json.dumps(reply,ensure_ascii=False).encode()+b'\n')


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('config',type=Path)
    parser.add_argument('socket',type=Path)
    args=parser.parse_args()
    cfg=json.loads(args.config.read_text())
    url=urlsplit(cfg['endpoint'])
    if (url.scheme not in ('http','https') or not url.hostname or url.username or url.password or
            url.query or url.fragment or (cfg.get('key_file') and url.scheme!='https')):
        raise ValueError('invalid node configuration')
    os.umask(0o077)
    with socketserver.ThreadingUnixStreamServer(str(args.socket),Worker) as server:
        server.cfg=cfg
        try:
            server.serve_forever()
        finally:
            args.socket.unlink(missing_ok=True)
