"""Cloud event workflow tests with SQLite, isolated Flask contexts and no network."""
import importlib.util
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from flask import Flask, current_app
from werkzeug.exceptions import Forbidden

from extensions import db
from models import Menu, User
from models.project import ControlRecord
from services import organization_auth, v5_events as ev


@pytest.fixture
def portal(tmp_path, monkeypatch):
    app = Flask(__name__, instance_path=str(tmp_path))
    app.config.update(TESTING=True,SQLALCHEMY_DATABASE_URI='sqlite:///'+str(tmp_path/'site.db'))
    db.init_app(app)
    with app.app_context():
        db.create_all()
        subject=SimpleNamespace(id=11,is_admin=False)
        project=SimpleNamespace(owner=11,members=[12,13,14],org=9001)
        projects=SimpleNamespace(project_for=lambda pid: project,
            _eligible_members=lambda org: User.query.filter_by(status='0',del_flag='0',dept_id=org))
        monkeypatch.setitem(sys.modules,'routes.projects',projects)
        monkeypatch.setattr(organization_auth,'org_map',lambda:{9001:SimpleNamespace(org_type='CUSTOMER')})
        monkeypatch.setattr(organization_auth,'primary_type',lambda typ:True)
        spec=importlib.util.spec_from_file_location('event_test_routes',Path(__file__).parent/'routes'/'v5_ops.py')
        api=importlib.util.module_from_spec(spec)
        spec.loader.exec_module(api)
        monkeypatch.setattr(api,'current_user',lambda:subject)
        monkeypatch.setattr(api,'scope',lambda pid:dict(project=pid,org=9001))
        monkeypatch.setattr(api,'can_review',lambda:False)
        monkeypatch.setattr(api.hooks,'start',lambda:None)
        read=Menu(menu_name='查看',perms='ai:edge:list')
        operate=Menu(menu_name='处置',perms='ai:edge:operate')
        for uid in (11,12,13,14,15):
            db.session.add(User(id=uid,username='member'+str(uid),nickname='操作员'+str(uid),
                                dept_id=9001,password_hash='!',status='1' if uid==14 else '0',
                                menus=[read] if uid==13 else [read,operate]))
        db.session.commit()
        yield SimpleNamespace(api=api,user=subject,node=SimpleNamespace(id='d'*32,org=9001,project=8))


def sync(portal, *items):
    res=ev.accept(portal.node,dict(binding='b'*32,items=list(items)),110)
    db.session.commit()
    return res


def call(portal, fn, *args, query='', body=None, project=8):
    with current_app.test_request_context('/'+query,method='GET' if body is None else 'POST',json=body):
        return getattr(portal.api,fn).__wrapped__(project,*args).get_json()['data']


def event(portal, **values):
    item=dict(kind='event',time=100,camera='cam',id='e'*32)
    item.update(values)
    assert sync(portal,item)['acks'][0]['result']=='ok'
    return ev.Entry.query.filter_by(kind='event',uid=item['id']).one()


def op(uid,action,base,**data):
    return dict(id=uid*32,base=base,action=action,**data)


def test_regular_counts_ignore_acceptance_cases_and_test_messages(portal):
    ordinary=event(portal)
    demo=event(portal,id='f'*32,test=True,severity='urgent')
    call(portal,'act',demo.id,body=op('1','resolve',1,verdict='valid'))
    prod=call(portal,'events')
    assert prod['totals']=={'pending':1,'review':0}
    assert [row['id'] for row in prod['rows']]==[ordinary.id]
    tests=call(portal,'events',query='?mode=test&conflicts=1&urgent=1')
    assert tests['total']==1 and tests['rows'][0]['id']==demo.id
    assert tests['totals']==prod['totals']
    assert len(call(portal,'messages')['rows'])==1
    assert call(portal,'events',project=9)['total']==0


def test_conflict_alert_is_internal_role_scoped_and_deduplicated(portal):
    c=event(portal)
    call(portal,'act',c.id,body=op('1','resolve',1,verdict='valid'))
    db.session.add(ControlRecord(project=8,org=9001,kind='v5hook',subject='subscription',actor=11,
                                 data=dict(enabled=True,rev='fixture',url='https://fixture.invalid',key='0'*32)))
    db.session.commit()
    offline=op('2','resolve',1,kind='action',eventId=c.uid,actor='现场',verdict='false_positive',note='内部意见')
    assert sync(portal,offline)['acks'][0]['result']=='conflict'
    assert sync(portal,offline)['acks'][0]['result']=='conflict'
    messages=call(portal,'messages')['rows']
    assert len(messages)==3
    assert call(portal,'events')['unread']==3
    notice=messages[0]
    assert notice['reason']=='conflict' and notice['case']==c.id
    assert '内部意见' not in str(notice)
    assert ev.Entry.query.filter_by(kind='delivery').count()==0
    portal.user.id=12
    assert notice['id'] not in [m['id'] for m in call(portal,'messages')['rows']]
    assert call(portal,'events')['unread']==2
    with pytest.raises(Forbidden):
        call(portal,'configure',body=dict(action='read',last=notice['id']))
    db.session.rollback()
    with pytest.raises(ValueError):
        call(portal,'act',c.id,body=op('3','review',3,verdict='valid',note='本人确认'))
    portal.user.id=11
    call(portal,'configure',body=dict(action='read',last=notice['id']))
    assert call(portal,'messages')['last']==notice['id']
    assert call(portal,'events')['unread']==0
    assert call(portal,'events')['totals']['review']==1
    call(portal,'act',c.id,body=op('4','review',3,verdict='valid',note='已核实录像'))
    assert call(portal,'events')['totals']['review']==0


def test_transfer_rechecks_active_project_members_and_shows_audit(portal):
    c=event(portal)
    allowed=call(portal,'detail',c.id)['people']
    assert allowed==[dict(id=12,name='操作员12')]
    for uid in (11,13,14,15):
        with pytest.raises(ValueError):
            call(portal,'act',c.id,body=op('2','transfer',1,recipient=uid,note='交班'))
    with pytest.raises(ValueError):
        call(portal,'act',c.id,body=op('2','transfer',1,recipient=12,note=''))
    target=db.session.get(User,12)
    target.status='1'
    db.session.commit()
    transfer=op('2','transfer',1,recipient=12,note='夜班交接')
    with pytest.raises(ValueError):
        call(portal,'act',c.id,body=transfer)
    target.status='0'
    db.session.commit()
    assert call(portal,'act',c.id,body=transfer)['case']['owner']=='云端 #12'
    assert call(portal,'act',c.id,body=transfer)['result']=='ok'
    with pytest.raises(ValueError):
        call(portal,'act',c.id,body=dict(transfer,note='覆盖原始交接原因'))
    assert len(call(portal,'messages')['rows'])==1
    portal.user.id=12
    message=call(portal,'messages')['rows'][0]
    assert message['recipient']==12 and message['reason']=='transfer'
    history=call(portal,'detail',c.id)['history']
    assert len(history)==1 and history[0]['recipient']==12 and history[0]['note']=='夜班交接'
    assert history[0]['actor']=='云端 #11' and history[0]['base']==1
    portal.user.id=13
    with pytest.raises(Forbidden):
        call(portal,'act',c.id,body=op('3','start',2))
    with pytest.raises(Forbidden):
        call(portal,'detail',c.id,project=9)
    offline=op('4','transfer',2,kind='action',eventId=c.uid,recipient=15,actor='admin',note='转去外部')
    assert sync(portal,offline)['acks'][0]['result']=='rejected'
    assert c.data['owner']=='云端 #12'


def test_urgent_cannot_close_without_a_separate_supervisor_review(portal):
    c=event(portal)
    portal.user.id=12
    call(portal,'act',c.id,body=op('1','claim',1))
    call(portal,'act',c.id,body=op('2','escalate',2,note='危险区域'))
    call(portal,'act',c.id,body=op('3','resolve',3,verdict='valid'))
    assert c.data['reviewRequired']
    with pytest.raises(ValueError,match='复核'):
        call(portal,'act',c.id,body=op('4','close',4))
    ack=sync(portal,op('5','close',4,actor='admin',kind='action',eventId=c.uid))
    assert ack['acks'][0]['result']=='rejected' and c.state=='resolved'
    portal.user.id=11
    assert call(portal,'messages')['rows'][0]['reason']=='review'
    review=op('7','review',4,verdict='valid',note='已复核')
    call(portal,'act',c.id,body=review)
    assert not c.data['reviewRequired'] and c.data['reviewedBy']=='云端 #11'
    assert c.data['owner']=='云端 #12'
    portal.user.id=12
    assert call(portal,'act',c.id,body=op('8','close',5))['case']['state']=='closed'
    portal.user.id=11
    call(portal,'act',c.id,body=op('9','reopen',6,note='新线索'))
    call(portal,'act',c.id,body=op('a','resolve',7,verdict='valid'))
    assert c.data['reviewRequired'] and not c.data.get('reviewedBy')
