import base64
import io
import time
from types import SimpleNamespace
import pytest
from flask import Flask
from PIL import Image
from extensions import db
from models.project import BuildRun, ControlRecord
from services import v5_events as ev, v5_queue as q, v5_hooks as hooks

@pytest.fixture
def ctx(tmp_path):
    app=Flask(__name__,instance_path=str(tmp_path))
    app.config.update(TESTING=True,SQLALCHEMY_DATABASE_URI='sqlite:///'+str(tmp_path/'ops.db'))
    db.init_app(app)
    with app.app_context():
        db.create_all()
        yield SimpleNamespace(org=8101,project=1,id='b'*32)

def sync(node,items,policy=None,cursor=0):
    result=ev.accept(node,dict(binding='1'*32,items=items,policy=policy or {},cursor=cursor),int(time.time()))
    db.session.commit()
    return result

def test_offline_cursor_conflict(ctx):
    event=dict(kind='event',id='a'*32,time=100,camera='demo')
    reply=sync(ctx,[event,event])
    assert len(reply['changes'])==1 and ev.Entry.query.filter_by(kind='notice').count()==1
    case=ev.Entry.query.filter_by(kind='event').one()
    op=dict(id='c'*32,base=1,action='resolve',verdict='valid')
    assert ev.change(case,op,'cloud')=='ok'
    db.session.commit()
    offline=dict(kind='action',eventId=event['id'],actor='user',**dict(op,id='e'*32,verdict='false_positive'))
    r=sync(ctx,[offline],cursor=reply['cursor'])
    assert r['changes'][-1]['verdict']=='valid' and r['acks'][0]['result']=='conflict'
    assert not sync(ctx,[offline],cursor=r['cursor'])['changes']
    assert ev.change(case,dict(op,id='f'*32,base=3,action='review',note='与现场核对'),'owner',True)=='ok'
    db.session.commit()
    assert not case.data['conflict'] and case.data['revision']==4
    ctx.org=1111
    sync(ctx,[event])
    assert ev.Entry.query.filter_by(kind='event').count()==2

def test_media(ctx):
    data=io.BytesIO()
    Image.new('RGB',(10,10),'red').save(data,'JPEG')
    at=int(time.time())
    p=dict(enabled=True,cameras=['camera'],epoch='epoch',purposes=['missed'],until=at+100,daily=1,limit=2)
    p['from']=at-10
    sample=dict(id='5'*32,kind='sample',purpose='missed',camera='camera',time=at,epoch='epoch',image=base64.b64encode(data.getvalue()).decode())
    assert sync(ctx,[sample])['acks'][0]['result']=='rejected'
    assert sync(ctx,[sample],dict(p,until=at))['acks'][0]['result']=='rejected'
    assert sync(ctx,[sample],dict(p,cameras=['other']))['acks'][0]['result']=='rejected'
    assert sync(ctx,[sample],p)['acks'][0]['result']=='ok'
    assert sync(ctx,[sample],p)['acks'][0]['result']=='ok'
    assert sync(ctx,[dict(sample,id='4'*32)],p)['acks'][0]['result']=='rejected'
    assert ev.capacity(8101)[0]==1
    ev.purge(at+ev.SAMPLE_TTL+10)
    db.session.commit()
    assert not ev.Entry.query.filter_by(kind='sample').one().content

def test_train_fairness_and_crash(ctx):
    for org in [1,1,2]:
        db.session.add(BuildRun(org=org,project=1,author=1,plan={}))
    db.session.commit()
    with q.claim() as a:
        assert a.org==1
        with q.claim() as b:
            assert b.org==2
            b.state='ready'
            db.session.commit()
        lease=db.session.get(q.Lease,a.id)
        lease.expires=0
        db.session.commit()
        q.recover(int(time.time()))
        assert a.state=='training'
    q.recover(int(time.time()))
    assert a.state=='failed'
    with q.claim() as c:
        assert c.id==2

def test_callback_replay(ctx,monkeypatch):
    from flask import current_app
    current_app.config['V5_HOOK_ORIGINS']='https://notify.example'
    with pytest.raises(ValueError):
        hooks.target('http://127.0.0.1/')
    cfg=ControlRecord(org=8101,project=1,kind='v5hook',actor=1,subject='subscription',
        data=dict(rev='1',enabled=True,url='https://notify.example/event',key='x'*32))
    db.session.add(cfg)
    sync(ctx,[dict(kind='event',id='3'*32,time=100,camera='demo',image='never',note='never')])
    received=[]
    def send(cfg,data):
        received.append(data)
        return 503 if len(received)==1 else 200
    monkeypatch.setattr(hooks,'send',send)
    assert hooks.deliver()
    job=ev.Entry.query.filter_by(kind='delivery').one()
    assert job.state=='queued'
    job.data=dict(job.data,due=0)
    db.session.commit()
    assert hooks.deliver() and job.state=='done'
    assert received[0]==received[1] and 'never' not in str(received)
    assert not hooks.deliver()
