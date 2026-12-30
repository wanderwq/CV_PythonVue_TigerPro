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
from sqlalchemy.exc import IntegrityError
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


def alias_name(value):
    """Only an explicit, short business label can leave the signed device channel."""
    if not isinstance(value,str) or not re.fullmatch(r'[\w \-()（）·#]{1,60}',value):
        return ''
    if re.search(r'rtsp|rtmp|https?|://|密[码钥]|秘钥|口令|授权码|token|password|passwd|secret|credential|url',value,re.I):
        return ''
    return value.strip()


def snapshot_names(sc, snapshot):
    """Store a binding-local projection, never source URLs, settings or camera credentials."""
    prior=log(sc,'aliases').filter_by(uid='current').first()
    previous=prior.data if prior else {}
    if not isinstance(snapshot,dict):
        return previous
    rev=snapshot.get('revision')
    cameras,tasks=snapshot.get('cameras'),snapshot.get('tasks')
    if (type(rev)!=int or rev<0 or rev<=previous.get('revision',-1) or
            not isinstance(cameras,dict) or not isinstance(tasks,dict) or len(cameras)>256 or len(tasks)>48):
        return previous
    names={i:alias_name(name) for i,name in cameras.items() if isinstance(i,str) and HEX.fullmatch(i)}
    task_names={}
    for key,task in tasks.items():
        if (isinstance(key,str) and HEX.fullmatch(key) and isinstance(task,dict) and task.get('ID')==key
                and isinstance(task.get('Camera'),str) and task['Camera'] in names):
            task_names[key]=dict(camera=task['Camera'],name=alias_name(task.get('Name')))
    projected=dict(revision=rev,cameras=names,tasks=task_names)
    if prior:
        prior.data=projected
    else:
        row(sc,'aliases','current',projected)
    return projected


def aliases(item, snapshot, event=None):
    camera,task=clean(item.get('camera')),clean(item.get('task'))
    linked=event or {}
    if linked and (linked.get('camera')!=camera or linked.get('app')!=clean(item.get('app'))
                   or linked.get('version')!=clean(item.get('version')) or linked.get('time')!=int(item['time'])):
        linked={}
    task=task or linked.get('task','')
    mapped=(snapshot or {}).get('tasks',{}).get(task,{})
    camera_name=(snapshot or {}).get('cameras',{}).get(camera,'')
    task_name=mapped.get('name','') if mapped.get('camera')==camera else ''
    return dict(cameraName=alias_name(item.get('cameraName',linked.get('cameraName',camera_name))),
                taskName=alias_name(item.get('taskName',linked.get('taskName',task_name))))


def fingerprint(data):
    raw = json.dumps(data, sort_keys=True, ensure_ascii=True, separators=(',', ':'), allow_nan=False)
    return hashlib.sha256(raw.encode()).hexdigest()


def replay(prior, signature, expected):
    if not prior:
        return False
    value = prior.data.get('_fingerprint')
    # Rows written before V5.0.5 have only the normalized business fields.
    if (value != signature if value else any(prior.data.get(k) != v for k, v in expected.items())):
        raise ValueError('同一编号已关联不同内容，请核对原记录')
    return True


def revoke(sc, epoch, actor, at, reason):
    """Block new sends and put already uploaded candidates on a traceable hold."""
    if not epoch:
        return 0
    mark = log(sc, 'revoked').filter_by(uid=epoch).first()
    if not mark:
        mark = row(sc, 'revoked', epoch, dict(actor=actor, time=at, reason=reason))
    key = mark.data.get('request') or os.urandom(16).hex()
    n = 0
    for item in log(sc, 'sample').filter(Entry.data['epoch'].as_string() == epoch,
                                         Entry.state.in_(('waiting', 'accepted'))):
        if item.data.get('revoked'):
            continue
        item.data = dict(item.data, revoked=True, cleanup='pending', cleanupRequest=key,
                         cleanupReason=reason, cleanupAt=at)
        n += 1
    mark.data = dict(mark.data, request=key, affected=mark.data.get('affected', 0) + n)
    return n


def revoked(item):
    return bool(item.data.get('revoked') or
                log(context(item), 'revoked').filter_by(uid=item.data['epoch']).first())


def summary(case):
    return dict(eventId=case.uid,status=case.state,**{k:case.data[k] for k in (
        'revision','owner','verdict','conflict')})


def notify(case, reason='', recipient=None):
    """Role-limited reminders never enter the external delivery queue."""
    if case.data.get('test'):
        return
    uid = case.uid + '-' + str(case.data['revision'])
    info = dict(event=case.uid,case=case.id,status=case.state,version=case.data['revision'],
                occurred=case.data['time'],project=case.project,device=case.device[-6:])
    if reason:
        info.update(reason=reason, audience='member' if recipient else 'supervisor')
        if recipient:
            info['recipient'] = recipient
        row(context(case),'notice',uid,info)
        return
    row(context(case),'notice',uid,info)
    config = ControlRecord.query.filter_by(org=case.org,project=case.project,kind='v5hook',subject='subscription').first()
    if config and config.data.get('enabled'):
        from services.v5_hooks import enqueue
        enqueue(context(case),uid,info,config)


def visible_notices(scope, uid, supervisor):
    public = func.coalesce(Entry.data['audience'].as_string(),'project')=='project'
    mine = db.and_(Entry.data['audience'].as_string()=='member', Entry.data['recipient'].as_integer()==uid)
    allowed = db.or_(public, mine)
    if supervisor:
        allowed = db.or_(allowed, Entry.data['audience'].as_string()=='supervisor')
    return log(scope,'notice').filter(allowed)


def can_handoff(case, actor, supervisor):
    return (not case.data['conflict'] and case.state in ('pending','claimed','processing')
            and (supervisor or case.data['owner']==actor))


def change(case, op, actor, supervisor=False, *, assignee=None):
    sc = context(case)
    prior = log(sc,'action').filter_by(uid=op['id']).first()
    action, note = op.get('action'), clean(op.get('note'),300)
    verdict = op.get('verdict','')
    expected = dict(event=case.uid, actor=actor, action=action, note=note,
                    verdict=clean(verdict), base=op.get('base'))
    if action == 'transfer':
        expected['recipient'] = op.get('recipient')
    signature = fingerprint(dict(expected, note=op.get('note', ''), verdict=verdict))
    if replay(prior, signature, expected):
        return prior.state
    d = dict(case.data)
    goal = {'claim':'claimed','start':'processing','resolve':'resolved',
            'close':'closed','note':case.state,'reopen':'pending','review':'resolved',
            'transfer':'claimed','escalate':case.state}.get(action)
    if (not goal or action in ('reopen','review') and not supervisor or
            action in ('review','resolve') and verdict not in ('valid','false_positive','unknown','uncertain') or
            not isinstance(op.get('note',''),str) or
            action in ('reopen','note','review','transfer','escalate') and not note):
        raise ValueError('请检查操作权限、结论与备注')
    if action in ('transfer','escalate'):
        if not can_handoff(case, actor, supervisor) or op.get('base') != d['revision']:
            raise ValueError('当前负责人或版本已变化，请刷新后操作')
        if action=='transfer':
            if not assignee or type(op.get('recipient')) is not int or op['recipient'] != assignee['id']:
                raise ValueError('请选择有事件处置权限的项目成员')
            target='云端 #'+str(assignee['id'])
            if target in (actor,d['owner']):
                raise ValueError('请选择其他项目成员')
            expected.update(previousOwner=d['owner'],recipientName=assignee['name'],newOwner=target)
        elif d.get('severity')=='urgent':
            raise ValueError('此事件已标为紧急')
    if action=='review' and not (d['conflict'] or d.get('reviewRequired')):
        raise ValueError('当前事件无需复核')
    if action=='close' and d.get('severity')=='urgent' and (d.get('reviewRequired') or not d.get('reviewedBy')):
        raise ValueError('紧急事件须先由项目负责人复核')
    same = (goal==case.state and action in ('resolve','close') and
            (not verdict or d['verdict']==verdict))
    legal = {'claim':['pending'],'start':['claimed','pending'],'resolve':['pending','processing','claimed'],
             'close':['resolved'],'reopen':['closed','resolved'],'review':[case.state],'note':[case.state],
             'transfer':[case.state],'escalate':[case.state]}
    conflict = (action!='note' and not same and (
        op.get('base')!=d['revision'] or case.state not in legal[action] or
        d['conflict'] and action!='review' or
        d['owner'] and d['owner']!=actor and action not in ('review','reopen') and not supervisor))
    result = 'conflict' if conflict else 'ok'
    row(sc,'action',op['id'],dict(expected, _fingerprint=signature,
        time=op.get('time',int(time.time()))),result)
    if not same and action!='note':
        if conflict:
            d['conflict']=True
        else:
            case.state=goal
            if action in ('resolve','review'):
                d['verdict']=verdict
            if action=='review':
                d.update(conflict=False, reviewRequired=False, reviewedBy=actor)
            if action=='reopen':
                d.update(owner='',ownerName='',verdict='',reviewedBy='',reviewRequired=False)
            elif action=='escalate':
                d['severity']='urgent'
            elif action=='transfer':
                d.update(owner=target, ownerName=assignee['name'])
            elif action not in ('close','review'):
                if d['owner']!=actor:
                    d['ownerName']=''
                d['owner']=actor
            if action=='resolve' and d.get('severity')=='urgent':
                d.update(reviewRequired=True,reviewedBy='')
        d['revision']+=1
        case.data=d
        row(sc,'change',op['id'],summary(case))
        if conflict:
            notify(case,'conflict')
        elif action=='transfer':
            notify(case,'transfer',assignee['id'])
        elif action=='escalate':
            notify(case,'urgent')
        elif d.get('reviewRequired'):
            notify(case,'review')
        else:
            notify(case)
    return result


def capacity(org):
    return db.session.query(func.count(Entry.id),func.coalesce(func.sum(Entry.size),0)).filter(
        Entry.org==org,Entry.kind=='sample',Entry.state=='waiting').one()


def sample(sc, item, policy, at, names=None):
    prior=log(sc,'sample').filter_by(uid=item['id']).first()
    epoch=clean(item.get('epoch'))
    purpose=item.get('purpose')
    timestamp=int(item['time'])
    if not isinstance(item.get('image'), str) or not 0<len(item['image'])<240000:
        raise ValueError('样本过大或为空')
    buf=base64.b64decode(item['image'],validate=True)
    original=hashlib.sha256(buf).hexdigest()
    if item.get('digest',original)!=original:
        raise ValueError('样本摘要与图像不一致')
    keys=('eventId','app','version','label','note','camera','purpose')
    meta={k:clean(item.get(k)) for k in keys}
    source=dict({k:item.get(k) for k in keys},epoch=epoch,time=timestamp,digest=original)
    source.update({k:item[k] for k in ('task','cameraName','taskName') if k in item})
    signature=fingerprint(source)
    if prior and prior.data.get('_fingerprint') and replay(prior,signature,{}):
        return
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
    if not prior and (used.count()>=int(policy['limit']) or used.filter(Entry.stamp>=start_day).count()>=int(policy['daily'])):
        raise ValueError('现场上传数量已用尽')
    with Image.open(io.BytesIO(buf)) as im:
        if im.format!='JPEG' or max(im.size)>2048:
            raise ValueError('样本格式错误')
        out=io.BytesIO()
        im.convert('RGB').save(out,'JPEG',quality=90)
    buf=out.getvalue()
    expected=dict(meta,epoch=epoch,time=timestamp,digest=hashlib.sha256(buf).hexdigest())
    if replay(prior,signature,expected):
        return
    count,size=capacity(sc['org'])
    if count>=2000 or size+len(buf)>10**9:
        raise ValueError('待审区已满，请先审核')
    event=log(sc,'event').filter_by(uid=meta['eventId']).first() if meta['eventId'] else None
    expected.update(aliases(item,names,event.data if event else {}))
    expected.update(task=clean(item.get('task')))
    row(sc,'sample',item['id'],dict(expected,_fingerprint=signature),'waiting',buf)


def consume(sc, item, policy, at, names=None):
    kind, uid=item['kind'],item['id']
    if kind=='sop':
        from services.sop_cycles import ingest
        return ingest(sc,item)
    if kind in ('event','missed'):
        fields=('task','camera','app','version','label','note','score')
        data={k:clean(item.get(k)) for k in fields}
        data.update(time=int(item['time']),test=item.get('test') is True,kind=kind)
        source={k:item.get(k) for k in (*fields,'time','test','kind','eventId')}
        source.update({k:item[k] for k in ('cameraName','taskName') if k in item})
        if 'severity' in item:
            source['severity']=item['severity']
        signature=fingerprint(source)
        if replay(log(sc,'event').filter_by(uid=uid).first(),signature,data):
            return 'ok'
        data.update(aliases(item,names))
        data.update(_fingerprint=signature,revision=1,conflict=False,owner='',verdict='',
                    severity='urgent' if item.get('severity')=='urgent' else 'normal',reviewRequired=False)
        case=row(sc,'event',uid,data,'pending')
        db.session.flush()
        row(sc,'change','event:'+uid,summary(case))
        notify(case)
    elif kind=='action':
        if item.get('action') not in ('claim','start','resolve','close','note'):
            raise ValueError('此操作需在云端由授权人员处理')
        case=log(sc,'event').filter_by(uid=item['eventId']).first()
        if not case:
            raise ValueError('无匹配事件')
        return change(case,item,'现场 · '+clean(item['actor'],50))
    elif kind=='sample':
        sample(sc,item,policy,at,names)
    else:
        raise ValueError('未知类型')
    return 'ok'


def accept(node, sync, at, *, not_before=None, snapshot=None):
    """Never let rejected media prevent command receipts or unrelated event acknowledgements."""
    binding=sync.get('binding')
    if not isinstance(binding,str) or not HEX.fullmatch(binding):
        return
    sc=dict(org=node.org,project=node.project,device=node.id,binding=binding)
    policy=sync.get('policy') or {}
    if not isinstance(policy,dict) or not isinstance(sync.get('items'),list):
        return
    names=snapshot_names(sc,snapshot)
    out=dict(binding=binding,acks=[],changes=[],revoked=[])
    cur=sync.get('cursor')
    cur=cur if type(cur)==int and 0<=cur<2**63 else 0
    prev=log(sc,'policy').filter_by(uid='current').first()
    filtered={k:policy.get(k) for k in ('epoch','enabled','from','until','limit','daily','cameras','purposes','app','version','start','end')}
    if not prev:
        row(sc,'policy','current',filtered)
    elif prev.data!=filtered:
        old=prev.data
        if (old.get('enabled') is True and type(old.get('until')) is int and at < old['until']
                and (filtered.get('enabled') is not True or filtered.get('epoch')!=old.get('epoch'))):
            revoke(sc,clean(old.get('epoch')),0,at,'现场策略已撤销或更换')
        prev.data=filtered
    epoch=clean(policy.get('epoch'))
    if epoch and log(sc,'revoked').filter_by(uid=epoch).first():
        out['revoked']=[policy['epoch']]
    for item in (sync.get('items') or [])[:32]:
        if not isinstance(item,dict) or not isinstance(item.get('id'),str) or not HEX.fullmatch(item['id']):
            continue
        try:
            with db.session.begin_nested():
                if not_before is not None and int(item['time']) <= not_before:
                    raise ValueError('迁移前的记录仅可留在原项目')
                result=consume(sc,item,policy,at,names)
            ack=dict(id=item['id'],result=result)
        except (ValueError,KeyError,TypeError,OSError,OverflowError,IntegrityError,Image.DecompressionBombError) as exc:
            ack=dict(id=item['id'],result='rejected',reason=clean(exc) if isinstance(exc,ValueError) else '信息不完整')
        out['acks'].append(ack)
    updates=log(sc,'change').filter(Entry.id>cur).order_by(Entry.id).limit(60).all()
    out.update(cursor=updates[-1].id if updates else cur,changes=[e.data for e in updates])
    return out


def purge(at):
    Entry.query.filter(Entry.kind=='sample',Entry.state=='waiting',Entry.stamp<=at-SAMPLE_TTL).update(
        {Entry.content:None,Entry.size:0,Entry.state:'expired'},synchronize_session=False)
    # Bound changes to the same retention interval as events.
    Entry.query.filter(Entry.kind.in_(('event','action','notice','change','read','sop','sop-resolution')),
                       Entry.stamp<at-90*DAY).delete(synchronize_session=False)
