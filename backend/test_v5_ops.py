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


def test_replayed_envelopes_must_match_the_original_body(ctx):
    event = dict(kind="event", id="e"*32, time=100, camera="camera", label="原始事件")
    sync(ctx, [event])
    ack = sync(ctx, [dict(event, label="不同事件"), dict(event, kind="missed"), event])["acks"]
    assert [a["result"] for a in ack] == ["rejected", "rejected", "ok"]
    case = ev.Entry.query.filter_by(kind="event").one()
    op = dict(id="d"*32, base=1, action="resolve", verdict="valid")
    assert ev.change(case, op, "operator") == "ok"
    db.session.commit()
    with pytest.raises(ValueError):
        ev.change(case, dict(op, verdict="false_positive"), "operator")
    with pytest.raises(ValueError):
        ev.change(case, op, "different")
    assert ev.change(case, dict(op, time=200), "operator") == "ok"
    assert case.data["revision"] == 2 and case.data["verdict"] == "valid"
    assert ev.Entry.query.filter_by(kind="notice").count() == 2


def make_sample():
    stream=io.BytesIO()
    Image.new("RGB",(10,10),"blue").save(stream,"JPEG")
    at=int(time.time())
    policy=dict(enabled=True,cameras=["camera"],epoch="p1",purposes=["missed"],until=at+600,daily=20,limit=100)
    policy["from"]=at-10
    item=dict(id="5"*32,kind="sample",purpose="missed",camera="camera",time=at,epoch="p1",
              image=base64.b64encode(stream.getvalue()).decode())
    return item,policy


def test_revoke_keeps_registry_but_blocks_new_uploads(ctx):
    item,p = make_sample()
    assert sync(ctx,[item],p)["acks"][0]["result"] == "ok"
    assert sync(ctx,[dict(item,note="altered")],p)["acks"][0]["result"] == "rejected"
    assert sync(ctx,[dict(item,id="3"*32,digest="0"*64)],p)["acks"][0]["result"] == "rejected"
    sample=ev.Entry.query.filter_by(kind="sample").one()
    original=sample.data["digest"]
    assert ev.revoke(ev.context(sample),"p1",17,int(time.time()),"撤销") == 1
    db.session.commit()
    ref=sample.data["cleanupRequest"]
    assert ev.revoke(ev.context(sample),"p1",17,int(time.time()),"撤销") == 0
    assert sample.data["cleanupRequest"] == ref and sample.data["cleanup"] == "pending"
    assert sample.data["digest"] == original and ev.revoked(sample)
    out=sync(ctx,[dict(item,id="6"*32),item],p)
    assert out["revoked"]==["p1"]
    assert [x["result"] for x in out["acks"]]==["rejected","ok"]
    assert ev.Entry.query.filter_by(kind="sample").count()==1
    other=SimpleNamespace(org=ctx.org,project=4,id="1"*32)
    assert sync(other,[item],p)["acks"][0]["result"] == "ok"
    sync(other,[],dict(enabled=False,epoch="p1"))
    assert ev.Entry.query.filter_by(kind="sample",project=4).one().data["revoked"]


def test_binding_ownership_after_transfer_and_rebind(ctx):
    from services import fleet
    from models.project import FleetNode,FleetJob
    node=FleetNode(id=ctx.id,project=ctx.project,org=ctx.org,seq=1)
    def change(seq,op,pid,**fields):
        job=FleetJob(id=f"{seq:032x}",device=ctx.id,project=pid,author=1,op=op,
                     seq=seq,created=seq,due=0,state="done",detail=dict(order=dict(Org=ctx.org,**fields)))
        db.session.add(job)
        node.seq=seq
        db.session.commit()
        return job
    db.session.add(node)
    first=change(1,"bind",1)
    old=ControlRecord(org=ctx.org,project=1,kind="v5binding",subject=node.id,actor=0,
                      data=dict(order=first.id,binding="1"*32))
    db.session.add(old)
    event=dict(kind="event",id="c"*32,camera="demo",time=10)
    sync(ctx,[event])
    case=ev.Entry.query.filter_by(kind="event").one()
    assert fleet.owns_event(node,case)
    assert fleet.binding_matches(node,first,"1"*32,old)
    assert not fleet.binding_matches(node,first,"2"*32,old)
    move=change(2,"move",1,Destination=2)
    assert fleet.assignment(node) is None
    node.project=2
    assert fleet.assignment(node)==move
    assert not fleet.owns_event(node,case)
    assert not fleet.binding_matches(node,move,"1"*32)
    assert fleet.binding_matches(node,move,"2"*32)
    reply=ev.accept(node,dict(binding="2"*32,items=[event,dict(event,id="d"*32,time=12)]),20,not_before=10)
    assert [r["result"] for r in reply["acks"]]==["rejected","ok"]
    change(3,"unbind",2)
    assert fleet.assignment(node) is None
    node.project=1
    rebound=change(4,"bind",1)
    assert not fleet.binding_matches(node,rebound,"1"*32,old)
    assert fleet.binding_matches(node,rebound,"3"*32,old)
    assert not fleet.owns_event(node,case)


def test_alias_snapshot_has_no_credentials_and_is_binding_scoped(ctx):
    camera,task="a"*32,"c"*32
    snapshot=dict(revision=2,cameras={camera:"南门相机","c"*32:"rtsp://user:secret@example"},
                  tasks={task:dict(ID=task,Name="安全巡检",Camera=camera,Settings=dict(url="PRIVATE"))})
    event=dict(id="3"*32,kind="event",time=100,camera=camera,task=task)
    ev.accept(ctx,dict(binding="1"*32,items=[event]),101,snapshot=snapshot)
    db.session.commit()
    saved=ev.Entry.query.filter_by(kind="event").one()
    assert saved.data["cameraName"]=="南门相机" and saved.data["taskName"]=="安全巡检"
    stored=ev.Entry.query.filter_by(kind="aliases").one().data
    assert "PRIVATE" not in str(stored) and "rtsp" not in str(stored)
    ev.accept(ctx,dict(binding="2"*32,items=[event]),102)
    db.session.commit()
    other=ev.Entry.query.filter_by(binding="2"*32,kind="event").one()
    assert other.data["cameraName"]==other.data["taskName"]==""
    sync(ctx,[dict(event,id="4"*32,cameraName="https://private",taskName="password secret")])
    blocked=ev.Entry.query.filter_by(uid="4"*32,kind="event").one()
    assert not blocked.data["cameraName"] and not blocked.data["taskName"]
    assert "private" not in str(blocked.data)
    item,p=make_sample()
    item.update(camera=camera,task=task,cameraName="南门相机",taskName="安全巡检")
    sync(ctx,[item],dict(p,cameras=[camera]))
    sample=ev.Entry.query.filter_by(kind="sample").one()
    assert (sample.data["cameraName"],sample.data["taskName"])==("南门相机","安全巡检")


def test_sample_api_cleanup_is_idempotent_and_requires_matching_scope(ctx, monkeypatch):
    import importlib.util
    import sys
    from pathlib import Path
    from flask import current_app
    from werkzeug.exceptions import Forbidden
    from models.project import Activity
    monkeypatch.setitem(sys.modules,"routes.projects",SimpleNamespace(project_for=lambda pid:None))
    spec=importlib.util.spec_from_file_location("v5_operations_routes",Path(__file__).parent/"routes"/"v5_ops.py")
    ops=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(ops)
    monkeypatch.setattr(ops,"current_user",lambda:SimpleNamespace(id=17))
    monkeypatch.setattr(ops,"can_review",lambda:True)
    monkeypatch.setattr(ops,"scope",lambda pid,*args:dict(org=ctx.org,project=pid))
    item,p=make_sample()
    sync(ctx,[item,dict(item,id="6"*32)],p)
    waiting,accepted=ev.Entry.query.filter_by(kind="sample").order_by(ev.Entry.id).all()
    accepted.state="accepted"
    accepted.content=None
    accepted.size=0
    accepted.data=dict(accepted.data,dataset=4,file="kept.jpg")
    db.session.commit()
    ev.revoke(ev.context(waiting),"p1",17,int(time.time()),"撤销")
    db.session.commit()
    with current_app.test_request_context(json=dict(digest=waiting.data["digest"],action="accept")):
        with pytest.raises(Forbidden):
            ops.sample_view.__wrapped__(1,waiting.id)
        with pytest.raises(Forbidden):
            ops.review.__wrapped__(1,waiting.id)
    with current_app.test_request_context(json=dict(digest=waiting.data["digest"],action="reject")):
        ops.review.__wrapped__(1,waiting.id)
        ops.review.__wrapped__(1,waiting.id)
        assert waiting.content is None and waiting.data["cleanup"]=="processed"
    with current_app.test_request_context(json=dict(reference="CASE-5",note="已完成业务复核")):
        with pytest.raises(Forbidden):
            ops.cleanup.__wrapped__(2,accepted.id)
        ops.cleanup.__wrapped__(1,accepted.id)
        ops.cleanup.__wrapped__(1,accepted.id)
    assert accepted.data["file"]=="kept.jpg" and accepted.data["cleanup"]=="processed"
    assert Activity.query.count()==1
    with current_app.test_request_context(json=dict(reference="CASE-6",note="覆盖旧结论")):
        with pytest.raises(ValueError):
            ops.cleanup.__wrapped__(1,accepted.id)
