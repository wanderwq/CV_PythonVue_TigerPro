from test_v5_ops import ctx, sync
from services import sop_cycles as sc, v5_events as ev


def item(**kwargs):
    return dict(dict(kind='sop',id='3'*32,time=100,cycle='a'*32,app='p5-10',version=1,mode='trial',test=True,
        task='4'*32,camera='5'*32,created=100,taskName='工位 A',eventId='',calibration='a'*16,
        status='completed',elapsedMs=5000,gapMs=0,reworks=0,verdict='',revision=2,
        steps=[dict(key=k,atMs=500,state='done',optional=False) for k in sc.STEPS],
        issues=[],timeline=[dict(message='步骤已完成',atMs=5000)]),**kwargs)


def test_isolation_and_replay(ctx):
    scope=dict(org=ctx.org,project=ctx.project)
    assert [a['result'] for a in sync(ctx,[item(),item()])['acks']]==['ok','ok']
    data=sc.overview(scope,True,'')
    assert data['window']==data['first']==1 and data['p95']==5000
    assert not sc.overview(scope,False,'')['rows']
    assert not sc.overview(dict(scope,project=2),True,'')['rows']
    assert sync(ctx,[item(steps=[])])['acks'][0]['result']=='rejected'
    assert sync(ctx,[item(revision=3,status='failed')])['acks'][0]['result']=='rejected'
    assert sync(ctx,[item(revision=3,verdict='false_positive')])['acks'][0]['result']=='ok'
    assert sync(ctx,[item()])['acks'][0]['result']=='ok'
    assert sc.overview(scope,True,'')['first']==0
    assert ev.Entry.query.filter_by(kind='event').count()==0


def test_production_interruptions_and_safety(ctx):
    scope=dict(org=ctx.org,project=ctx.project)
    run=item(mode='live',test=False,status='running')
    issue=dict(type='missing',step='kit',atMs=500)
    finish=dict(run,status='corrected',reworks=1,revision=6,issues=[issue,issue])
    stopped=dict(run,cycle='b'*32,status='interrupted',revision=4)
    assert all(x['result']=='ok' for x in sync(ctx,[run,finish,stopped])['acks'])
    data=sc.overview(scope,False,'4'*32)
    assert data['closed']==1 and data['stats']['interrupted']==1 and data['byType']['missing']==1
    assert data['first']==0 and data['pending']==2 and data['stations'][0]['taskName']=='工位 A'
    assert not sc.overview(scope,False,'',86400)['rows']
    bad=[item(test=False), item(timeline=[{'atMs':0,'message':'rtsp://private'}]),
         item(task='bad'),item(gapMs=6000),item(issues=[None])]
    assert all(a['result']=='rejected' for a in sync(ctx,bad)['acks'])


def test_extended_metrics_and_conflict(ctx):
    scope=dict(org=ctx.org,project=ctx.project)
    rows=[]
    for i in range(12):
        record=item(cycle='%032x'%(i+1),id='%032x'%(i+41),created=80000+i,
            eventId='c'*32,references=['c'*32],paused=False,pauseMs=100,
            steps=[dict(s,name=s['key']) for s in item()['steps']],
            attempts=[dict(step='main',number=1,atMs=3000,waitMs=1200,revoked=None)],
            controls=[dict(op='pause',atMs=100),dict(op='resume',atMs=200)],verdict='corrected')
        rows.append(record)
    assert all(i['result']=='ok' for i in sync(ctx,rows)['acks'])
    data=sc.overview(scope,True,'',79000,3600,page=2,size=10)
    assert data['matches']==12 and len(data['rows'])==2
    assert data['waits']==[dict(step='main',count=12,average=1200)]
    r=ev.log(scope,'sop').first()
    ev.row(ev.context(r),'event','c'*32,dict(revision=3,verdict='false_positive'))
    ev.db.session.flush()
    outcome=sc.decision(r)
    assert outcome['conflict']
    ev.row(ev.context(r),'sop-resolution',outcome['signature'],dict(verdict='confirmed'))
    ev.db.session.flush()
    assert not sc.decision(r)['conflict']
    assert sync(ctx,[dict(rows[0],pauseMs=6000)])['acks'][0]['result']=='rejected'


def test_project_shift_save_with_expired_actor(ctx,monkeypatch,tmp_path):
    import importlib.util
    import sys
    import pytest
    from pathlib import Path
    from flask import current_app
    from types import SimpleNamespace
    from models.project import ControlRecord
    monkeypatch.setitem(sys.modules,'routes.projects',SimpleNamespace(project_for=lambda pid:None))
    spec=importlib.util.spec_from_file_location('shift_ops',Path(__file__).parent/'routes'/'v5_ops.py')
    ops=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(ops)
    actor=ControlRecord(org=ctx.org,project=1,actor=1,kind='fixture',subject='operator',data={})
    ev.db.session.add(actor)
    ev.db.session.commit()
    monkeypatch.setattr(ops,'current_user',lambda:actor)
    monkeypatch.setattr(ops,'supervisor',lambda pid:True)
    monkeypatch.setattr(ops,'scope',lambda pid:dict(org=ctx.org,project=pid))
    monkeypatch.setattr(ops.fleet,'folder',lambda:tmp_path)
    payload=dict(revision=0,items=[dict(name='跨日',hour=20,minute=30,hours=12)])
    with current_app.test_request_context(json=payload):
        result=ops.schedule_sop.__wrapped__(1)
        assert result.json['data']==dict(payload,revision=1)
        with pytest.raises(ValueError):
            ops.schedule_sop.__wrapped__(1)
        assert ops.schedule_sop.__wrapped__(2).json['data']['revision']==1
