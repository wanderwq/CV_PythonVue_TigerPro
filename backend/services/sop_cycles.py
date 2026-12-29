"""Binding-scoped packaging summaries. Only the authenticated device inbox can append evidence."""
import math
import re
from collections import Counter
from services import v5_events as ev

STEPS=('box','main','kit','manual','closed','label')
STATUSES=('running','completed','corrected','failed','review','interrupted')
VERDICTS=('','requested','confirmed','false_positive','corrected','hold')


def check(value):
    if not value:
        raise ValueError('包装轮次记录无效，请核对设备版本')


def integer(value,limit=2**53):
    check(type(value) is int and 0<=value<limit)
    return value


def text(value):
    check(isinstance(value,str) and 0<len(value)<=120 and value.isprintable()
          and not re.search(r'://|password|secret|token|口令|密码',value,re.I))
    return value


def ingest(sc,item):
    cycle=item['cycle']
    check(isinstance(cycle,str) and ev.HEX.fullmatch(cycle))
    check(item['status'] in STATUSES and item['mode'] in ('live','silent','trial') and item['verdict'] in VERDICTS)
    check(type(item['test']) is bool and (item['mode']!='trial' or item['test']))
    check(all(isinstance(item[k],str) and ev.HEX.fullmatch(item[k]) for k in ('task','camera')))
    check(isinstance(item['app'],str) and re.fullmatch(r'[\w.-]{1,96}',item['app']))
    check(isinstance(item['calibration'],str) and re.fullmatch('[a-f0-9]{16}',item['calibration']))
    check(item['eventId']=='' or isinstance(item['eventId'],str) and ev.HEX.fullmatch(item['eventId']))
    payload={k:item[k] for k in ('app','cycle','task','camera','calibration','mode','status','verdict','eventId','test')}
    for k in ('version','revision','created','elapsedMs','gapMs','reworks'):
        payload[k]=integer(item[k])
    check(payload['revision'] and payload['version'] and payload['gapMs']<=payload['elapsedMs'])
    payload.update(taskName=ev.alias_name(item.get('taskName')),steps=[],issues=[],timeline=[])
    check(all(isinstance(item[k],list) for k in ('steps','issues','timeline')))
    check(len(item['steps'])==6 and len(item['issues'])<=32 and len(item['timeline'])<=64)
    for key,step in zip(STEPS,item['steps']):
        check(isinstance(step,dict) and step['key']==key and step['state'] in ('waiting','done','error','unknown'))
        at=step.get('atMs')
        check(at is None or integer(at)<=payload['elapsedMs'])
        payload['steps'].append(dict(key=key,state=step['state'],atMs=at,optional=step.get('optional') is True))
    for issue in item['issues']:
        check(isinstance(issue,dict) and issue['type'] in ('missing','order','timeout','unknown')
              and issue['step'] in (*STEPS,'cycle'))
        payload['issues'].append(dict(type=issue['type'],step=issue['step'],atMs=integer(issue['atMs'])))
    for rec in item['timeline']:
        check(isinstance(rec,dict))
        payload['timeline'].append(dict(atMs=integer(rec['atMs']),message=text(rec['message'])))
    signature=ev.fingerprint(payload)
    prior=ev.log(sc,'sop').filter_by(uid=cycle).first()
    if not prior:
        ev.row(sc,'sop',cycle,dict(payload,_fingerprint=signature),payload['status'])
        return 'ok'
    old=prior.data
    for key in ('app','version','camera','task','created','mode','test','calibration'):
        check(old[key]==payload[key])
    if payload['revision']<old['revision']:
        return 'ok'
    if payload['revision']==old['revision']:
        ev.replay(prior,signature,payload)
        return 'ok'
    if old['status']!='running':
        # Supervisor dispositions never rewrite the finished machine trace.
        check(all(old[k]==v for k,v in payload.items() if k not in ('revision','verdict')))
    prior.data=dict(payload,_fingerprint=signature)
    prior.state=payload['status']
    return 'ok'


def overview(sc,trial,station,day_start=None):
    q=ev.log(sc,'sop')
    entry=ev.Entry
    q=q.filter(entry.data['test'].as_boolean().is_(trial))
    if day_start is not None:
        q=q.filter(entry.data['created'].as_integer()>=day_start,
                   entry.data['created'].as_integer()<day_start+86400)
    stations={}
    for key,name,device in q.with_entities(entry.data['task'].as_string(),entry.data['taskName'].as_string(),
                                          entry.device).distinct().limit(1000):
        stations[key]=dict(task=key,taskName=name,device=device)
    if station:
        q=q.filter(entry.data['task'].as_string()==station)
    # Report the exact window we aggregated, with an explicit cap on each request.
    rows=q.order_by(entry.id.desc()).limit(1001).all()
    data=[r.data for r in rows[:1000]]
    stats=Counter(r['status'] for r in data)
    closed=[r for r in data if r['status'] not in ('running','interrupted')]
    lengths=sorted(r['elapsedMs'] for r in closed)
    def percentile(p):
        return lengths[math.ceil(len(lengths)*p)-1] if lengths else None
    first=sum(r['status']=='completed' and not r['issues'] and not r['reworks']
              and not r['verdict'] for r in closed)
    by_type=Counter(k for r in data for k in {i['type'] for i in r['issues']})
    return dict(stations=list(stations.values()),stats=stats,closed=len(closed),first=first,byType=by_type,
                p50=percentile(.5),p95=percentile(.95),window=len(data),capped=len(rows)>1000,
                pending=sum(r['verdict'] in ('requested','hold') or
                            ((r['status'] in ('review','failed','interrupted') or bool(r['issues'])) and not r['verdict']) for r in data),
                rows=[dict({k:v for k,v in r.data.items() if not k.startswith('_')},device=r.device,
                         caseId=None) for r in rows[:100]])
