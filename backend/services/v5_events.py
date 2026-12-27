"""Signed edge inbox and project case journal. Mutations are serialized by fleet.serial."""
import base64
import hashlib
import io
import json
import os
import re
import time
from datetime import datetime
from pathlib import Path
from flask import current_app
from sqlalchemy import func
from PIL import Image
from extensions import db
from models.project import FleetNode, ControlRecord

HEX = re.compile('[0-9a-f]{32}')
DAY = 86400
SAMPLE_TTL = 7 * DAY
KINDS = ('missed','low_confidence','false_positive')


class Entry(db.Model):
    __tablename__ = 'v5_project_entry'
    id = db.Column(db.Integer, primary_key=True)
    org = db.Column(db.Integer, nullable=False, index=True)
    project = db.Column(db.Integer, nullable=False, index=True)
    device = db.Column(db.String(32), nullable=False)
    binding = db.Column(db.String(32), nullable=False)
    kind = db.Column(db.String(20), nullable=False)
    uid = db.Column(db.String(96), nullable=False)
    state = db.Column(db.String(20), nullable=False, default='')
    stamp = db.Column(db.BigInteger, nullable=False, default=lambda:int(time.time()))
    data = db.Column(db.JSON, nullable=False, default=dict)
    # Staging blobs are deliberately outside the customer's asset tree.
    content = db.Column(db.LargeBinary)
    size = db.Column(db.Integer, nullable=False, default=0)
    __table_args__ = (
        db.UniqueConstraint('org','project','device','binding','kind','uid'),
        db.Index('ix_v5_pending','kind','state','stamp'),
        db.Index('ix_v5_cursor','project','device','binding','kind','id'),
        {'sqlite_autoincrement':True})


def row(scope, kind, uid, data, state='', blob=None):
    result = Entry(**scope,kind=kind,uid=uid,data=data,state=state,content=blob,size=len(blob or b''))
    db.session.add(result)
    return result


def log(scope, kind):
    return Entry.query.filter_by(**scope,kind=kind)


def context(obj):
    return {k:getattr(obj,k) for k in ('org','project','device','binding')}


def clean(s, n=100):
    return str(s if s is not None else '').replace('\n',' ').strip()[:n]


def summary(case):
    return dict(eventId=case.uid,status=case.state,**{k:case.data[k] for k in (
        'revision','owner','verdict','conflict')})


def notify(case):
    if case.data.get('test'):
        return
    config = ControlRecord.query.filter_by(org=case.org,project=case.project,kind='v5hook',subject='subscription').first()
    uid = case.uid + '-' + str(case.data['revision'])
    info = dict(event=case.uid,case=case.id,status=case.state,version=case.data['revision'],
                occurred=case.data['time'],project=case.project,device=case.device[-6:])
    row(context(case),'notice',uid,info)
    if config and config.data.get('enabled'):
        from services.v5_hooks import enqueue
        enqueue(context(case),uid,info,config)


def change(case, op, actor, supervisor=False):
    sc = context(case)
    prior = log(sc,'action').filter_by(uid=op['id']).first()
    if prior:
        if prior.data['event']!=case.uid or prior.data['actor']!=actor:
            raise ValueError('处置编号已使用')
        return prior.state
    d = dict(case.data)
    action, note = op.get('action'), clean(op.get('note'),300)
    verdict = op.get('verdict','')
    goal = {'claim':'claimed','start':'processing','resolve':'resolved',
            'close':'closed','note':case.state,'reopen':'pending','review':'resolved'}.get(action)
    if (not goal or action in ('reopen','review') and not supervisor or
            action in ('review','resolve') and verdict not in ('valid','false_positive','unknown','uncertain') or
            action in ('reopen','note','review') and not note):
        raise ValueError('请检查操作权限、结论与备注')
    same = (goal==case.state and action in ('resolve','close') and
            (not verdict or d['verdict']==verdict))
    legal = {'claim':['pending'],'start':['claimed','pending'],'resolve':['pending','processing','claimed'],
             'close':['resolved'],'reopen':['closed','resolved'],'review':[case.state],'note':[case.state]}
    conflict = (action!='note' and not same and (
        op.get('base')!=d['revision'] or case.state not in legal[action] or
        d['conflict'] and action not in ('review','reopen') or
        d['owner'] and d['owner']!=actor and action not in ('review','reopen','close') and not supervisor))
    result = 'conflict' if conflict else 'ok'
    row(sc,'action',op['id'],dict(event=case.uid,actor=actor,action=action,note=note,
        verdict=clean(verdict),base=op.get('base'),time=op.get('time',int(time.time()))),result)
    if not same and action!='note':
        if conflict:
            d['conflict']=True
        else:
            case.state=goal
            if action in ('resolve','review'):
                d['verdict']=verdict
            if action in ('review','reopen'):
                d['conflict']=False
            if action=='reopen':
                d.update(owner='',verdict='')
            elif action!='close':
                d['owner']=actor
        d['revision']+=1
        case.data=d
        row(sc,'change',op['id'],summary(case))
        if not conflict:
            notify(case)
    return result


def capacity(org):
    return db.session.query(func.count(Entry.id),func.coalesce(func.sum(Entry.size),0)).filter(
        Entry.org==org,Entry.kind=='sample',Entry.state=='waiting').one()


def sample(sc, item, policy, at):
    if log(sc,'sample').filter_by(uid=item['id']).first():
        return
    epoch=clean(item.get('epoch'))
    purpose=item.get('purpose')
    timestamp=int(item['time'])
    if (not epoch or policy.get('enabled') is not True or epoch!=clean(policy.get('epoch')) or
            not int(policy.get('start',0))<=(timestamp+28800)%DAY//60<int(policy.get('end',1440)) or
            not int(policy.get('start',0))<=(at+28800)%DAY//60<int(policy.get('end',1440)) or
            any(policy.get(k) and policy[k]!=item.get(k) for k in ('app','version')) or
            purpose not in KINDS or purpose not in policy.get('purposes',[]) or
            item['camera'] not in policy.get('cameras',[]) or
            not int(policy['from'])<=timestamp<=at+60 or not int(policy['from'])<=at<int(policy['until']) or
            timestamp>=int(policy['until']) or log(sc,'revoked').filter_by(uid=epoch).first()):
        raise ValueError('现场许可已变化或超出范围')
    used = log(sc,'sample').filter(Entry.data['epoch'].as_string()==epoch)
    start_day=(at+28800)//DAY*DAY-28800
    if used.count()>=int(policy['limit']) or used.filter(Entry.stamp>=start_day).count()>=int(policy['daily']):
        raise ValueError('现场上传数量已用尽')
    if not 0<len(item['image'])<240000:
        raise ValueError('样本过大')
    buf=base64.b64decode(item['image'],validate=True)
    with Image.open(io.BytesIO(buf)) as im:
        if im.format!='JPEG' or max(im.size)>2048:
            raise ValueError('样本格式错误')
        out=io.BytesIO()
        im.convert('RGB').save(out,'JPEG',quality=90)
    buf=out.getvalue()
    count,size=capacity(sc['org'])
    if count>=2000 or size+len(buf)>10**9:
        raise ValueError('待审区已满，请先审核')
    meta={k:clean(item.get(k)) for k in ('eventId','app','version','label','note','camera','purpose')}
    row(sc,'sample',item['id'],dict(meta,epoch=epoch,time=timestamp,digest=hashlib.sha256(buf).hexdigest()),'waiting',buf)


def consume(sc, item, policy, at):
    kind, uid=item['kind'],item['id']
    if kind in ('event','missed'):
        if log(sc,'event').filter_by(uid=uid).first():
            return 'ok'
        data={k:clean(item.get(k)) for k in ('task','camera','app','version','label','note','score')}
        data.update(time=int(item['time']),test=item.get('test') is True,kind=kind,
                    revision=1,conflict=False,owner='',verdict='')
        case=row(sc,'event',uid,data,'pending')
        db.session.flush()
        row(sc,'change',uid,summary(case))
        notify(case)
    elif kind=='action':
        case=log(sc,'event').filter_by(uid=item['eventId']).first()
        if not case:
            raise ValueError('无匹配事件')
        return change(case,item,'现场 · '+clean(item['actor'],50))
    elif kind=='sample':
        sample(sc,item,policy,at)
    else:
        raise ValueError('未知类型')
    return 'ok'


def accept(node, sync, at):
    """Never let rejected media prevent command receipts or unrelated event acknowledgements."""
    binding=sync.get('binding')
    if not isinstance(binding,str) or not HEX.fullmatch(binding):
        return
    sc=dict(org=node.org,project=node.project,device=node.id,binding=binding)
    policy=sync.get('policy') or {}
    if not isinstance(policy,dict) or not isinstance(sync.get('items'),list):
        return
    out=dict(binding=binding,acks=[],changes=[],revoked=[])
    cur=sync.get('cursor')
    cur=cur if type(cur)==int and 0<=cur<2**63 else 0
    prev=log(sc,'policy').filter_by(uid='current').first()
    filtered={k:policy.get(k) for k in ('epoch','enabled','from','until','limit','daily','cameras','purposes','app','version','start','end')}
    if not prev:
        row(sc,'policy','current',filtered)
    elif prev.data!=filtered:
        prev.data=filtered
    epoch=clean(policy.get('epoch'))
    if epoch and log(sc,'revoked').filter_by(uid=epoch).first():
        out['revoked']=[policy['epoch']]
    for item in (sync.get('items') or [])[:32]:
        if not isinstance(item,dict) or not HEX.fullmatch(str(item.get('id'))):
            continue
        try:
            with db.session.begin_nested():
                result=consume(sc,item,policy,at)
            ack=dict(id=item['id'],result=result)
        except (ValueError,KeyError,TypeError,OSError,OverflowError,Image.DecompressionBombError) as exc:
            ack=dict(id=item['id'],result='rejected',reason=clean(exc) if isinstance(exc,ValueError) else '信息不完整')
        out['acks'].append(ack)
    updates=log(sc,'change').filter(Entry.id>cur).order_by(Entry.id).limit(60).all()
    out.update(cursor=updates[-1].id if updates else cur,changes=[e.data for e in updates])
    return out


def purge(at):
    Entry.query.filter(Entry.kind=='sample',Entry.state=='waiting',Entry.stamp<=at-SAMPLE_TTL).update(
        {Entry.content:None,Entry.size:0,Entry.state:'expired'},synchronize_session=False)
    # Bound changes to the same retention interval as events.
    Entry.query.filter(Entry.kind.in_(('event','action','notice','change','read')),
                       Entry.stamp<at-90*DAY).delete(synchronize_session=False)
