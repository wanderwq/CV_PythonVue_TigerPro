"""Project-bound event, sample review, rollout and self-service operations."""
import base64
import hashlib
import os
import re
import time
from pathlib import Path
from flask import Blueprint, current_app, jsonify, request, send_file
from werkzeug.exceptions import Forbidden
from sqlalchemy.exc import IntegrityError
from extensions import db
from models.project import ControlRecord, FleetNode, FleetJob, DeviceClaim, Activity
from models.training import TrainingDataset
from services import customer_policy
from security import current_user, permission_required, has_perm
from routes.projects import project_for
from services import account_preview, asset_access, resource_hub, customer_limits, fleet
from services import v5_events as ev, v5_hooks as hooks
from services.v5_events import Entry

v5_ops_bp=bp=Blueprint('v5_ops',__name__,url_prefix='/api/ai/projects/<int:pid>/operations')


@bp.errorhandler(ValueError)
@bp.errorhandler(IntegrityError)
@bp.errorhandler(OSError)
def invalid(exc):
    db.session.rollback()
    return jsonify(code=409,message=str(exc) if isinstance(exc,ValueError) else '文件或版本发生冲突，请核对后刷新'),409


def scope(pid,perm='ai:edge:operate',manage=False):
    resource_hub.enabled(request.method!='GET')
    p=project_for(pid,manage)
    account_preview.account_info(p.org,pid,project_for,manage)
    if not has_perm(current_user(),perm):
        raise Forbidden('请联系管理员申请项目操作权限')
    return dict(org=p.org,project=pid)


def ok(data):
    return jsonify(code=0,data=data)


def body():
    d=request.get_json()
    if not isinstance(d,dict):
        raise ValueError('请求数据无效')
    return d


def get(sc,kind,i):
    obj=ev.log(sc,kind).filter_by(id=account_preview.integer(i,1)).first()
    if not obj:
        raise Forbidden('记录不在当前项目')
    return obj


def public(item):
    data = {k:v for k,v in item.data.items() if not k.startswith('_')}
    return dict(data,id=item.id,uid=item.uid,device=item.device,state=item.state,stamp=item.stamp)


def can_review():
    return customer_policy.manager() if customer_policy.profile() else has_perm(current_user(),'ai:training:edit')


def supervisor(pid):
    return customer_policy.manager() if customer_policy.profile() else (current_user().is_admin or project_for(pid).owner==current_user().id)


def event_actor():
    return '云端 #'+str(current_user().id)


def duty_members(pid):
    """Resolve assignment rights in the project's own organization, never
    against the calling supervisor's selected login identity."""
    from models import User
    from models.organization import OrgGrant, OrgMembership
    from routes.projects import _eligible_members
    from security import _match
    from services.organization_auth import (grant_effective, managed, org_map,
                                             primary_type, role_allowed)
    p=project_for(pid)
    ids={p.owner,*(p.members or [])}
    if not p.org:
        return []
    org=org_map().get(p.org)
    result=[]
    config=ControlRecord.query.filter_by(org=p.org,project=0,kind="customer-config",subject="company").first()
    if config:
        from services.customer_policy import describe, allowed
        entries=ControlRecord.query.filter_by(org=p.org,project=0,kind="customer-member")
        for entry in entries:
            rights=describe(entry,config)
            u=db.session.get(User,int(entry.subject))
            if (u and u.id!=current_user().id and u.status==u.del_flag=='0' and not rights['reset']
                    and rights['enabled'] and allowed(rights,pid) and 'events' in rights['features']):
                result.append(dict(id=u.id,name=u.nickname or u.username))
        return result
    members=_eligible_members(p.org).filter(User.id.in_(ids)).order_by(User.id)
    for u in members:
        if u.id==current_user().id:
            continue
        if managed(u):
            grants=OrgGrant.query.join(OrgMembership).filter(
                OrgMembership.user_id==u.id,OrgMembership.org_id==p.org)
            roles=[g.role for g in grants if grant_effective(g)]
            menus=[]
        elif org and primary_type(org.org_type):
            roles=[r for r in u.roles if role_allowed(r,org.org_type)]
            menus=list(u.menus)
        else:
            continue
        perms={m.perms for m in menus+[m for r in roles for m in r.menus] if m.status=='0' and m.perms}
        if u.is_admin or all(_match(perm,perms) for perm in ('ai:edge:list','ai:edge:operate')):
            result.append(dict(id=u.id,name=u.nickname or u.username))
    return result


@bp.get('/events')
@permission_required('ai:edge:list')
def events(pid):
    sc=scope(pid)
    hooks.start()
    all_cases=ev.log(sc,'event')
    is_test=Entry.data['test'].as_boolean().is_(True)
    production=all_cases.filter(~is_test)
    totals=dict(production.with_entities(Entry.state,db.func.count()).group_by(Entry.state).all())
    needs_review=db.or_(Entry.data['conflict'].as_boolean().is_(True),
                        Entry.data['reviewRequired'].as_boolean().is_(True))
    totals['review']=production.filter(needs_review).count()
    q=all_cases.filter(is_test) if request.args.get('mode')=='test' else production
    if request.args.get('urgent')=='1':
        q=q.filter(Entry.data['severity'].as_string()=='urgent')
    if request.args.get('state'):
        q=q.filter_by(state=request.args['state'])
    if request.args.get('device'):
        q=q.filter_by(device=request.args['device'])
    if request.args.get('conflicts')=='1':
        q=q.filter(needs_review)
    if request.args.get('search'):
        text=request.args['search'].strip()[:80]
        q=q.filter(db.or_(*(Entry.data[k].as_string().contains(text,autoescape=True)
                            for k in ('task','taskName','app','camera','cameraName','label','owner','ownerName'))))
    page=max(1,request.args.get('page',1,type=int))
    items=q.order_by(Entry.id.desc()).offset((page-1)*25).limit(25)
    leader=supervisor(pid)
    uid=current_user().id
    read=ev.log(sc,'read').filter_by(uid=str(uid)).first()
    after=read.data['last'] if read else 0
    unread=ev.visible_notices(sc,uid,leader).filter(Entry.id>after).count()
    return ok(dict(rows=[public(x) for x in items],total=q.count(),totals=totals,unread=unread,
                   supervisor=leader,review=can_review()))


@bp.get('/events/<int:i>')
@permission_required('ai:edge:list')
def detail(pid,i):
    case=get(scope(pid),'event',i)
    sc=ev.context(case)
    history=ev.log(sc,'action').filter(Entry.data['event'].as_string()==case.uid).order_by(Entry.id)
    node=FleetNode.query.filter_by(id=case.device,project=pid,org=case.org).first()
    claim=db.session.get(DeviceClaim,case.device)
    image=None
    if node and fleet.now()-node.seen<25 and not (claim and claim.frozen) and fleet.owns_event(node,case):
        archive=ControlRecord.query.filter_by(org=case.org,project=pid,kind='events',subject=node.id).first()
        if archive and archive.data.get('binding')==case.binding:
            valid=fleet.approved_events(node.status,archive.data.get('events',[]))
            image=next((x.get('image') for x in valid if x.get('eventId')==case.uid),None)
    policy=customer_policy.profile()
    if policy and 'images' not in policy['features']:
        image=None
    actor=event_actor()
    handoff=ev.can_handoff(case,actor,supervisor(pid))
    people=[u for u in duty_members(pid) if '云端 #'+str(u['id'])!=case.data['owner']] if handoff else []
    res=ok(dict(case=public(case),history=[public(x) for x in history],image=image,
                handoff=handoff,people=people,actor=actor))
    res.headers['Cache-Control']='private, no-store'
    return res


@bp.post('/events/<int:i>/actions')
@permission_required('ai:edge:list')
def act(pid,i):
    sc=scope(pid)
    d=body()
    if not isinstance(d.get('id'),str) or not ev.HEX.fullmatch(d['id']) or type(d.get('base'))!=int:
        raise ValueError('缺少操作编号或版本')
    with fleet.serial():
        case=get(sc,'event',i)
        d['time']=fleet.now()
        leader=supervisor(pid)
        actor=event_actor()
        if (not leader and case.data['owner'] and case.data['owner']!=actor and
                d['base']==case.data['revision'] and d.get('action') in ('claim','start','resolve','close')):
            raise Forbidden('此事件由其他人员负责，请先联系负责人转交')
        recipient=None
        if d.get('action')=='transfer':
            recipient=next((u for u in duty_members(pid) if u['id']==d.get('recipient')),None)
            if not recipient:
                raise ValueError('转交对象不可用，请重新选择项目内有处置权限的成员')
        result=ev.change(case,d,actor,leader,assignee=recipient)
        db.session.commit()
        return ok(dict(result=result,case=public(case)))


def draft_path(ds,pid):
    asset_access.require_owner(ds)
    base=Path(current_app.config['UPLOAD_FOLDER']).resolve()/'datasets'
    path=base/str(ds.id)
    if (ds.status!='draft' or (path/'raw/images').resolve()!=path/'raw/images' or
            not (path/'.project').is_file() or (path/'.project').read_text().strip()!=str(pid)):
        raise ValueError('仅可选择当前项目未冻结的草稿')
    return path/'raw'


@bp.get('/samples')
@permission_required('ai:edge:list')
def samples(pid):
    sc=scope(pid,'ai:training:edit')
    targets=[]
    for ds in TrainingDataset.query.filter_by(status='draft',work_org=sc['org']):
        try:
            draft_path(ds,pid)
        except (ValueError,Forbidden):
            continue
        targets.append(dict(id=ds.id,name=ds.name))
    count,size=ev.capacity(sc['org'])
    items=ev.log(sc,'sample')
    if request.args.get('cleanup')=='pending':
        items=items.filter(Entry.data['cleanup'].as_string()=='pending')
    total=items.count()
    page=max(1,request.args.get('page',1,type=int))
    items=items.order_by(Entry.id.desc()).offset((page-1)*100).limit(100)
    policies=[]
    for p in ev.log(sc,'policy').all():
        epoch=ev.clean(p.data.get('epoch'))
        if epoch:
            policies.append(dict(public(p),revoked=bool(ev.log(ev.context(p),'revoked').filter_by(uid=epoch).first())))
    return ok(dict(rows=[public(x) for x in items],count=count,size=size,targets=targets,policies=policies,
                   total=total,cleanupAllowed=supervisor(pid) and has_perm(current_user(),'ai:edge:manage')))


@bp.post('/policy/<int:i>/revoke')
@permission_required('ai:edge:list')
def revoke(pid,i):
    sc=scope(pid,'ai:edge:manage',True)
    with fleet.serial():
        policy=get(sc,'policy',i)
        epoch=ev.clean(policy.data.get('epoch'))
        if not epoch or epoch!=ev.clean(body().get('epoch')):
            raise ValueError('现场许可已经变化，请刷新')
        binding=ev.context(policy)
        ev.revoke(binding,epoch,current_user().id,fleet.now(),'云端已撤销回流许可')
        db.session.commit()
    return ok(True)


@bp.get('/samples/<int:i>')
@permission_required('ai:edge:list')
def sample_view(pid,i):
    sample=get(scope(pid,'ai:training:edit'),'sample',i)
    if ev.revoked(sample):
        raise Forbidden('许可已撤销，样本不再提供预览')
    if not sample.content or sample.stamp<=fleet.now()-ev.SAMPLE_TTL:
        raise ValueError('此样本已清理')
    res=ok(dict(image=base64.b64encode(sample.content).decode(),digest=sample.data['digest']))
    res.headers['Cache-Control']='no-store'
    return res


@bp.post('/samples/<int:i>/review')
@permission_required('ai:edge:list')
def review(pid,i):
    sc=scope(pid,'ai:training:edit')
    d=body()
    with fleet.serial():
        sample=get(sc,'sample',i)
        if d.get('digest')!=sample.data['digest']:
            raise ValueError('请先核对脱敏预览')
        if sample.state!='waiting':
            expected={'accept':'accepted','reject':'rejected'}.get(d.get('action'))
            if (sample.state!=expected or sample.data.get('reviewer')!=current_user().id or
                    (expected=='accepted' and (sample.data.get('deletedDatasetId')
                                                 or sample.data.get('dataset')!=d.get('dataset')))):
                raise ValueError('审核结论已变化，请刷新后核对')
            return ok(public(sample))
        if not sample.content or sample.stamp<=fleet.now()-ev.SAMPLE_TTL:
            raise ValueError('待审样本已过期')
        data=dict(sample.data,reviewer=current_user().id,reviewed=fleet.now(),comment=ev.clean(d.get('comment')))
        if d.get('action')=='reject':
            if ev.revoked(sample):
                data.update(revoked=True,cleanup='processed',cleanupBy=current_user().id,
                            cleanupNote='已驳回并清理待审副本',processedAt=fleet.now())
            sample.state,sample.data,sample.content,sample.size='rejected',data,None,0
            db.session.commit()
        elif d.get('action')=='accept':
            if ev.revoked(sample):
                raise Forbidden('回流许可已撤销，无法加入训练集')
            if hashlib.sha256(sample.content).hexdigest()!=sample.data['digest']:
                raise ValueError('暂存样本内容异常，请重新核对')
            ds=TrainingDataset.query.filter_by(work_org=sc['org'],id=account_preview.integer(d.get('dataset'),1)).first()
            if not ds:
                raise Forbidden()
            raw=draft_path(ds,pid)
            with customer_limits.staging(sc['org'],raw) as temp:
                db.session.refresh(ds)
                if draft_path(ds,pid)!=raw or ds.work_org!=sc['org']:
                    raise ValueError('目标草稿发生变化，请重新核对')
                name='review_'+sample.data['digest']+'.jpg'
                new=not (raw/'images'/name).exists()
                if new:
                    (temp/'images').mkdir(exist_ok=True)
                    (temp/'images'/name).write_bytes(sample.content)
                elif hashlib.sha256((raw/'images'/name).read_bytes()).hexdigest()!=sample.data['digest']:
                    raise ValueError('已有同名文件内容不同')
                with customer_limits.publish(sc['org'],raw,temp):
                    path=raw/'images'/name
                    if path.resolve()!=path or hashlib.sha256(path.read_bytes()).hexdigest()!=data['digest']:
                        raise ValueError('样本写入后校验失败')
                    data.update(dataset=ds.id,added=sample.size if new else 0,file=name)
                    sample.state,sample.data,sample.content,sample.size='accepted',data,None,0
                    db.session.add(Activity(project=pid,author=current_user().id,action='脱敏样本已入库',
                        info=dict(datasetId=ds.id,file=name,sample=i,added=data['added'])))
                    db.session.commit()
        else:
            raise ValueError('请选择审核动作')
        return ok(public(sample))


@bp.post('/samples/<int:i>/cleanup')
@permission_required('ai:edge:list')
def cleanup(pid,i):
    sc=scope(pid,'ai:edge:manage',True)
    if not can_review():
        raise Forbidden('需要样本审核权限')
    d=body()
    note=ev.clean(d.get('note'),300)
    ref=ev.clean(d.get('reference'),120)
    if not note or not ref:
        raise ValueError('请填写处理结果与凭证编号')
    with fleet.serial():
        item=get(sc,'sample',i)
        if not item.data.get('cleanupRequest') or item.state not in ('accepted','expired'):
            raise ValueError('待审样本请通过驳回清理；已入库样本须有可核实的处理申请')
        if item.data.get('cleanup')=='processed':
            if (item.data.get('cleanupBy')!=current_user().id or item.data.get('cleanupNote')!=note or
                    item.data.get('cleanupReference')!=ref):
                raise ValueError('该申请已有处理凭证，请刷新后查看')
            return ok(public(item))
        if item.data.get('cleanup')!='pending':
            raise ValueError('无待处理申请')
        item.data=dict(item.data,cleanup='processed',cleanupBy=current_user().id,
                       cleanupNote=note,cleanupReference=ref,processedAt=fleet.now())
        db.session.add(Activity(project=pid,author=current_user().id,action='已登记回流样本处理凭证',
            info=dict(sample=i,request=item.data['cleanupRequest'],reference=ref,
                      datasetId=item.data.get('dataset') or item.data.get('deletedDatasetId'))))
        db.session.commit()
        return ok(public(item))


@bp.get('/notifications')
@permission_required('ai:edge:list')
def messages(pid):
    sc=scope(pid)
    uid=str(current_user().id)
    seen=ev.log(sc,'read').filter_by(uid=uid).first()
    after=seen.data['last'] if seen else 0
    cfg=ControlRecord.query.filter_by(**sc,kind='v5hook',subject='subscription').first()
    items=ev.visible_notices(sc,current_user().id,supervisor(pid)).order_by(Entry.id.desc()).limit(100)
    result=dict(rows=[public(x) for x in items],last=after)
    if supervisor(pid):
        result.update(config={k:cfg.data[k] for k in ('enabled','url')} if cfg else {},
            deliveries=[public(x) for x in ev.log(sc,'delivery').order_by(Entry.id.desc()).limit(30)])
    return ok(result)


@bp.post('/notifications')
@permission_required('ai:edge:list')
def configure(pid):
    sc=scope(pid)
    d=body()
    uid=current_user().id
    with fleet.serial():
        if d.get('action')=='read':
            mark=ev.log(sc,'read').filter_by(uid=str(uid)).first()
            if not mark:
                mark=ev.row(dict(sc,device='',binding=''),'read',str(uid),dict(last=0))
            end=ev.visible_notices(sc,uid,supervisor(pid)).filter_by(
                id=account_preview.integer(d.get('last'),1)).first()
            if not end:
                raise Forbidden('消息不在当前可见范围')
            mark.data=dict(last=max(mark.data['last'],end.id))
        else:
            project_for(pid,True)
            cfg=ControlRecord.query.filter_by(**sc,kind='v5hook',subject='subscription').first()
            if d.get('action')=='save':
                if not cfg:
                    cfg=ControlRecord(**sc,kind='v5hook',subject='subscription',actor=uid,data={})
                    db.session.add(cfg)
                if d.get('enabled') is True:
                    hooks.target(d.get('url',''))
                    key=d.get('key') or cfg.data.get('key')
                    if not isinstance(key,str) or not 24<=len(key)<=200:
                        raise ValueError('请提供至少 24 位的接收端签名密钥')
                    cfg.data=dict(url=d['url'],enabled=True,key=key,rev=os.urandom(16).hex())
                else:
                    cfg.data=dict(enabled=False,url='',rev=os.urandom(16).hex())
                cfg.actor=uid
            elif d.get('action')=='test' and cfg and cfg.data.get('enabled'):
                hooks.enqueue(dict(sc,device='',binding=''),os.urandom(16).hex(),dict(test=True,project=pid),cfg)
            elif d.get('action')=='retry' and cfg and cfg.data.get('enabled'):
                item=get(sc,'delivery',d.get('delivery'))
                if item.state!='failed' or cfg.data['rev']!=item.data['rev']:
                    raise ValueError('无法重试已变更的订阅')
                item.state='queued'
                item.data=dict(item.data,due=fleet.now(),attempt=0)
            else:
                raise ValueError('请先启用回调')
        db.session.commit()
    hooks.start()
    return ok(True)
def fleet_info(sc):
    boxes=[]
    for node in FleetNode.query.filter_by(**sc):
        claim=db.session.get(DeviceClaim,node.id)
        stat=node.status or {}
        last=fleet.assignment(node)
        if not last:
            continue
        health=stat.get('v5Health') or {}
        approval=health.get('approval') or {}
        online=fleet.now()-node.seen<25
        blockers=list(health.get('blockers') or [])
        if claim and claim.frozen:
            blockers.append('设备已冻结')
        if not online:
            blockers.append('未收到近期心跳')
        if not health:
            blockers.append('当前版本尚未提供完整健康数据')
        if node.pending:
            blockers.append('有订单待确认')
        if any(stat.get('usage',{}).values()):
            blockers.append('应用正在运行')
        boxes.append(dict(device=node.id,name=last.detail['order'].get('Name') or node.id[-6:],
            online=online,seen=node.seen,version=stat.get('version',''),previous=stat.get('previousSuite',''),
            health={k:v for k,v in health.items() if k!='approval'},issues=blockers,
            approved=approval.get('version') if approval.get('until',0)>fleet.now() else None))
    return boxes


def releases():
    folder=fleet.TRUST/'suite'
    return sorted([f.stem for f in folder.glob('7.*.tgz') if re.fullmatch(r'7\.\d+\.\d+',f.stem)
                   and f.is_file() and not f.is_symlink()],key=lambda v:tuple(map(int,v.split('.'))),reverse=True)


def rollout_id(plan,device):
    return hashlib.sha256((plan.uid+device).encode()).hexdigest()[:32]


def matches_rollout(plan,device,job):
    if not job:
        return False
    order = job.detail.get("order") or {}
    extra = job.detail.get("extra") or {}
    return (job.id==rollout_id(plan,device) and job.project==plan.project
            and job.author==plan.data["actor"] and job.device==device and job.op=="upgrade"
            and job.detail.get("batch")==plan.uid and order.get("Org")==plan.org
            and order.get("Project")==plan.project and order.get("Device")==device
            and extra.get("version")==plan.data["version"]
            and (extra.get("v5Approval") or {}).get("version")==plan.data["version"])


def advance_rollout(plan,boxes,offset):
    jobs=plan.data['jobs']
    if (type(offset)!=int or offset<0 or offset>len(jobs) or offset>=len(plan.data['targets'])
            or plan.data['actor']!=current_user().id):
        raise ValueError('批次已变化，请刷新后重新核对')
    device=plan.data['targets'][offset]
    rid=rollout_id(plan,device)

    def link(job):
        if not matches_rollout(plan,device,job):
            raise ValueError('升级订单与计划不一致，请先核对原单')
        if offset<len(jobs):
            if jobs[offset]!=dict(device=device,order=rid):
                raise ValueError('计划已绑定其他订单，请先核对')
            return
        plan.data=dict(plan.data,jobs=jobs+[dict(device=device,order=rid)])

    # A pre-fix crash might have persisted a real order but not its plan link.
    # A retry may repair that link, never resubmit or advance another device.
    existing=db.session.get(FleetJob,rid)
    if existing or offset<len(jobs):
        link(existing)
        return
    if plan.state=='paused' or readiness(plan,boxes)['gate']!='ready':
        raise ValueError('批次已暂停或存在未通过健康检查的设备，请先核对')
    box=next((x for x in boxes if x['device']==device),None)
    if not box or box['issues'] or not box['health'].get('ready') or box['approved']!=plan.data['version']:
        raise ValueError('设备不满足升级条件，请先在现场批准本次版本并核对健康状态')
    fleet.submit(dict(Org=plan.org,Project=plan.project,Actor=current_user().id),
        dict(op='upgrade',device=device,confirm=device,request=rid,batch=plan.uid),
        rollout=plan.data,link_order=link)


def readiness(plan,boxes):
    orders=[]
    state='ready'
    for job in plan.data['jobs']:
        current=db.session.get(FleetJob,job['order'])
        box=next((b for b in boxes if b['device']==job['device']),None)
        if (not matches_rollout(plan,job['device'],current)
                or current.state in ('failed','cancelled')):
            status='failed'
        elif not current or current.state!='done':
            status='pending'
        elif not box or box['version']!=plan.data['version'] or box['issues'] or not box['health'].get('ready'):
            status='unhealthy'
        else:
            status='done'
        orders.append(dict(job,state=status))
        if status!='done':
            state='blocked'
    if state=='ready' and len(orders)==len(plan.data['targets']):
        state='done'
    return dict(public(plan),jobs=orders,gate=state)


@bp.get('/devices')
@permission_required('ai:edge:list')
def devices(pid):
    sc=scope(pid,'ai:edge:list')
    boxes=fleet_info(sc)
    admin=current_user().is_admin and has_perm(current_user(),'ai:edge:manage')
    batches=ev.log(sc,'rollout').order_by(Entry.id.desc()).limit(20)
    return ok(dict(boxes=boxes,admin=admin,versions=releases() if admin else [],
        batches=[readiness(plan,boxes) for plan in batches] if admin else [],
        package=(fleet.TRUST/'suite'/'install-bm1684x.tgz').is_file(),
        certificate=hashlib.sha256((fleet.TRUST/'cert.pem').read_bytes()).hexdigest() if (fleet.TRUST/'cert.pem').is_file() else ''))


@bp.get('/installer')
@permission_required('ai:edge:list')
def installer(pid):
    scope(pid,'ai:edge:list')
    f=fleet.TRUST/'suite'/'install-bm1684x.tgz'
    if not f.is_file() or f.is_symlink():
        raise ValueError('当前没有通过预检的安装包')
    return send_file(f,as_attachment=True,download_name=f.name,conditional=False)


@bp.post('/rollouts')
@permission_required('ai:edge:manage')
def rollouts(pid):
    if not current_user().is_admin:
        raise Forbidden()
    sc=scope(pid,'ai:edge:manage',True)
    d=body()
    with fleet.serial():
        boxes=fleet_info(sc)
        if d.get('action')=='plan':
            version,targets=d.get('version'),d.get('targets')
            if (version not in releases() or not isinstance(targets,list) or not 1<=len(targets)<=64
                    or len(set(targets))!=len(targets) or not set(targets)<={x['device'] for x in boxes}):
                raise ValueError('请指定有效版本和本项目设备')
            plan=ev.row(dict(sc,device='',binding=''),'rollout',os.urandom(16).hex(),
                dict(actor=current_user().id,targets=targets,jobs=[],version=version),'waiting')
        else:
            plan=get(sc,'rollout',d.get('id'))
            if d.get('action')=='pause':
                plan.state='paused'
            elif d.get('action')=='resume':
                plan.state='waiting'
            elif d.get('action')=='next':
                advance_rollout(plan,boxes,d.get('offset'))
            else:
                raise ValueError('无效批次操作')
        db.session.commit()
        return ok(readiness(plan,boxes))
@bp.get('/sop')
@permission_required('ai:edge:list')
def sop_report(pid):
    from services.sop_cycles import overview
    from datetime import datetime, timezone, timedelta
    from services.sop_cycles import decision
    sc=scope(pid,'ai:edge:list')
    day=request.args.get('day')
    start=None
    if day:
        try:
            start=int(datetime.strptime(day,'%Y-%m-%d').replace(tzinfo=timezone(timedelta(hours=8))).timestamp())
        except (ValueError,OverflowError):
            raise ValueError('请选择正确的作业日期')
    hour=request.args.get('hour',0,type=int)
    minute=request.args.get('minute',0,type=int)
    hours=request.args.get('hours',24,type=int)
    page=request.args.get('page',1,type=int)
    if not (0<=hour<=23 and 0<=minute<60 and 1<=hours<=24 and page>=1):
        raise ValueError('请核对班次日期、开始时间和时长')
    if start is not None:
        start+=hour*3600+minute*60
    result=overview(sc,request.args.get('mode')=='test',request.args.get('station',''),start,
                    hours*3600,page,request.args.get('status'),request.args.get('issue'),10 if 'page' in request.args else 100)
    result['operate']=has_perm(current_user(),'ai:edge:operate')
    shifts=ControlRecord.query.filter_by(**sc,kind='sop-shifts',subject='project').first()
    result['schedule']=shifts.data if shifts else dict(revision=0,items=[])
    result['arbitrate']=result['operate'] and supervisor(pid)
    if result['operate']:
        for row in result['rows']:
            if row['eventId']:
                row.update(decision(ev.log(sc,'sop').filter_by(id=row['record']).one()))
    return ok(result)


@bp.post('/sop/<int:record>/resolve')
@permission_required('ai:edge:operate')
def resolve_sop(pid,record):
    from services.sop_cycles import decision
    sc=scope(pid)
    if not supervisor(pid):
        raise Forbidden('仅项目负责人或管理员可裁定')
    d=body()
    row=ev.log(sc,'sop').filter_by(id=record).with_for_update().first_or_404()
    current=decision(row)
    if not current['conflict'] or d.get('signature')!=current['signature'] or row.state=='running':
        raise ValueError('复核状态已变化或本轮未结束，请刷新后重试')
    note=ev.clean(d.get('note'))
    if d.get('verdict') not in ('confirmed','false_positive','hold') or not note:
        raise ValueError('请选择结论并填写原因')
    ev.row(ev.context(row),'sop-resolution',current['signature'],
           dict(record=record,verdict=d['verdict'],note=note,actor=current_user().id,
                at=fleet.now(),revision=row.data['revision'],events=current['cases']),'done')
    db.session.commit()
    return ok(dict(saved=True))

@bp.post('/sop/replay')
@permission_required('ai:edge:list')
def sop_replay(pid):
    from services.sop_replay import replay
    scope(pid,'ai:edge:list')
    if not request.content_length or request.content_length>131072:
        raise ValueError('请导入 128 KB 内的结构化标注')
    return ok(replay(body()))

@bp.put('/sop/shifts')
@permission_required('ai:edge:operate')
def schedule_sop(pid):
    sc=scope(pid)
    if not supervisor(pid):
        raise Forbidden('仅项目负责人或管理员可维护班次')
    d=body()
    items=d.get('items')
    if not isinstance(items,list) or len(items)>12:
        raise ValueError('每个项目最多保存 12 个班次')
    names=set()
    for shift in items:
        if (not isinstance(shift,dict) or set(shift)!={'name','hour','minute','hours'}
                or not isinstance(shift['name'],str)
                or not re.fullmatch(r'[\w \-（）()·]{1,16}',shift['name']) or not shift['name'].strip()
                or shift['name'].strip() in names
                or any(type(shift[k])!=int for k in ('hour','minute','hours'))
                or not 0<=shift['hour']<=23 or not 0<=shift['minute']<60 or not 1<=shift['hours']<=24):
            raise ValueError('请检查班次名称、起班时间及时长，名称须唯一')
        names.add(shift['name'].strip())
    with fleet.serial():
        row=ControlRecord.query.filter_by(**sc,kind='sop-shifts',subject='project').with_for_update().first()
        revision=row.data['revision'] if row else 0
        if type(d.get('revision'))!=int or d['revision']!=revision:
            raise ValueError('班次已更新，请刷新后重试')
        actor=current_user().id
        if not row:
            row=ControlRecord(**sc,kind='sop-shifts',subject='project')
        row.actor=actor
        row.data=dict(revision=revision+1,items=items)
        db.session.add(row)
        db.session.commit()
        return ok(row.data)
