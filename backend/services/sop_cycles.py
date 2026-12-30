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
    check(4<=len(item['steps'])<=11 and len(item['issues'])<=48 and len(item['timeline'])<=64)
    extended='attempts' in item
    steps=tuple(x.get('key') if isinstance(x,dict) else None for x in item['steps'])
    check(all(isinstance(k,str) for k in steps) and len(set(steps))==len(steps))
    check(steps==STEPS or (extended and steps[0]=='box' and steps[-2:]==('closed','label')
          and 'main' in steps and all(re.fullmatch('main|kit|manual|part[1-8]',k) for k in steps[1:-2])))
    if extended:
        check(type(item['paused'])==bool and integer(item['pauseMs'])+payload['gapMs']<=payload['elapsedMs'])
        payload.update(paused=item['paused'],pauseMs=item['pauseMs'],controls=[],attempts=[])
        for key,limit in [('attempts',96),('controls',32),('references',48)]:
            check(isinstance(item[key],list) and len(item[key])<=limit)
        refs=item['references']
        check(all(isinstance(v,str) and ev.HEX.fullmatch(v) for v in refs)
              and len(set(refs))==len(refs) and (not refs or refs[0]==item['eventId']))
        payload['references']=refs
        for a in item['attempts']:
            check(isinstance(a,dict) and a['step'] in steps and integer(a['number'])>0
                  and integer(a['waitMs'])<=integer(a['atMs'])<=payload['elapsedMs']
                  and (a['revoked'] is None or a['atMs']<=integer(a['revoked'])<=payload['elapsedMs']))
            payload['attempts'].append({k:a[k] for k in ('step','number','atMs','waitMs','revoked')})
        for c in item['controls']:
            check(isinstance(c,dict) and c['op'] in ('pause','resume','abort')
                  and integer(c['atMs'])<=payload['elapsedMs'])
            payload['controls'].append(dict(op=c['op'],atMs=c['atMs']))
    for key,step in zip(steps,item['steps']):
        check(isinstance(step,dict) and step['key']==key and step['state'] in ('waiting','done','error','unknown'))
        at=step.get('atMs')
        check(at is None or integer(at)<=payload['elapsedMs'])
        payload['steps'].append(dict(key=key,state=step['state'],atMs=at,optional=step.get('optional') is True))
        if extended:
            payload['steps'][-1]['name']=text(step['name'])
    for issue in item['issues']:
        check(isinstance(issue,dict) and issue['type'] in ('missing','order','timeout','unknown')
              and issue['step'] in (*steps,'cycle'))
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


def overview(sc,trial,station,day_start=None,span=86400,page=1,status='',issue='',size=100):
    q=ev.log(sc,'sop')
    entry=ev.Entry
    q=q.filter(entry.data['test'].as_boolean().is_(trial))
    if day_start is not None:
        q=q.filter(entry.data['created'].as_integer()>=day_start,
                   entry.data['created'].as_integer()<day_start+span)
    stations={}
    for key,name,device in q.with_entities(entry.data['task'].as_string(),entry.data['taskName'].as_string(),
                                          entry.device).distinct():
        stations[key]=dict(task=key,taskName=name,device=device)
    if station:
        q=q.filter(entry.data['task'].as_string()==station)
    # Keep only the requested page and scalar durations for exact percentiles.
    rows=[]
    stats,by_type=Counter(),Counter()
    lengths=[]
    first=pending=matches=0
    totals=Counter()
    counts=Counter()
    for row in q.order_by(entry.data['created'].as_integer().desc(),entry.id.desc()).yield_per(200):
        r=row.data
        kinds={i['type'] for i in r['issues']}
        stats[r['status']]+=1
        by_type.update(kinds)
        pending+=int(r['verdict'] in ('requested','hold') or
                     ((r['status'] in ('review','failed','interrupted') or bool(kinds)) and not r['verdict']))
        if r['status'] not in ('running','interrupted'):
            lengths.append(r['elapsedMs'])
            first+=int(r['status']=='completed' and not kinds and not r['reworks'] and not r['verdict'])
            names={s['key']:s.get('name',s['key']) for s in r['steps']}
            for a in r.get('attempts',[]):
                key=names[a['step']]
                counts[key]+=1
                totals[key]+=a['waitMs']
        if (status and r['status']!=status) or (issue and issue not in kinds):
            continue
        if (page-1)*size<=matches<page*size:
            rows.append(dict({k:v for k,v in r.items() if not k.startswith('_')},
                             device=row.device,record=row.id,caseId=None))
        matches+=1
    lengths.sort()
    def percentile(p):
        return lengths[math.ceil(len(lengths)*p)-1] if lengths else None
    return dict(stations=list(stations.values()),stats=stats,closed=len(lengths),first=first,byType=by_type,
                p50=percentile(.5),p95=percentile(.95),window=sum(stats.values()),capped=False,
                pending=pending,rows=rows,matches=matches,page=page,
                waits=[dict(step=k,count=counts[k],average=round(v/counts[k])) for k,v in totals.items()])


def decision(record):
    sc=ev.context(record)
    data=record.data
    ids=data.get('references') or [data.get('eventId')]
    events=ev.log(sc,'event').filter(ev.Entry.uid.in_(ids)).order_by(ev.Entry.id).all()
    verdict=data['verdict']
    conflict=any(e.data.get('conflict') or
                 (verdict in ('false_positive','confirmed','corrected') and
                  e.data.get('verdict') in ('valid','false_positive') and
                  (verdict=='false_positive')!=(e.data['verdict']=='false_positive')) for e in events)
    signature=ev.fingerprint([record.id,data['revision'],[(e.id,e.data['revision']) for e in events]])
    previous=ev.log(sc,'sop-resolution').filter_by(uid=signature).first()
    return dict(cases=[dict(id=e.id,verdict=e.data.get('verdict','')) for e in events],
                caseId=next((e.id for e in events if e.uid==data['eventId']),None),
                signature=signature,conflict=conflict and not previous,
                resolution=previous.data if previous else None)
