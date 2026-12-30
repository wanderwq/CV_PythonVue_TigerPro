"""Replay local annotations. No media, external model calls or production writes."""
from services.sop_runtime import Packing, regions_for, validate

RESULTS=('completed','failed','corrected','review','interrupted')


def example(spec,case):
    p=Packing(spec,regions_for(spec))
    order=list(p.required)
    if spec['schema']==1 and spec['order']=='manual-first' and 'manual' in order:
        order=['main','manual','kit']
    stages=[]
    stable=max([spec['stableMs']]+[v['stableMs'] for v in p.parts.values()])
    tick=1000//spec['minFps']
    hold=((stable+tick-1)//tick+1)*tick
    def add(box,parts=(),tag=False):
        stages.append(dict(box=box,ms=hold,counts={k:p.parts.get(k,{}).get('qty',1) for k in parts},label=tag))
    add('blank')
    add('open')
    if case=='order':
        child=next(k for k in order if p.parents[k])
        add('open',[child])
        for i in range(1,len(order)):
            add('open',order[:i]+[child])
    else:
        for i in range(1,len(order)):
            add('open',order[:i])
    if case=='repair':
        add('closed')
        add('open')
        for i in range(1,len(order)):
            add('open',order[:i])
    if case!='missing':
        add('open',order,case=='early')
    add('closed',(),case=='early')
    add('closed',(),True)
    add('exit')
    add('blank')
    return dict(stages=stages,expected={'normal':'completed','missing':'failed',
                'repair':'corrected','early':'failed','order':'failed'}[case])


def run(spec,sample):
    if not isinstance(sample,dict) or sample.get('expected') not in RESULTS:
        raise ValueError('请提供人工判定 expected')
    stages=sample.get('stages')
    if not isinstance(stages,list) or not 1<=len(stages)<=256:
        raise ValueError('每个样本需要 1 至 256 个标注片段')
    p=Packing(spec,regions_for(spec))
    tick=1000//spec['minFps']
    stamp=0
    results=[]
    for stage in stages:
        if not isinstance(stage,dict):
            raise ValueError('片段格式无效')
        mode=stage.get('box')
        ms=stage.get('ms')
        counts=stage.get('counts',{})
        label=stage.get('label',False)
        if (mode not in ('open','closed','blank','exit','lost','overlap')
                or type(ms)!=int or not tick<=ms<=600000 or ms%tick or stamp+ms>1800000
                or type(label)!=bool or not isinstance(counts,dict) or counts.keys()-set(p.keys)
                or any(v is not None and (type(v)!=int or not 0<=v<=13) for v in counts.values())):
            raise ValueError(f'片段须以 {tick} 毫秒为单位，总长不超过 30 分钟，请核对箱体、数量及标签')
        frame=[]
        def mark(slot,role,i=0,n=1):
            x,y,u,v=p.regions[slot]
            cx,cy=(x+(u-x)*(i+.5)/n)*.64,(y+v)*.32
            frame.append(dict(label=spec['labels'][role],box=[cx-.2,cy-.2,cx+.2,cy+.2]))
        if mode in ('open','overlap'):
            mark('box','open')
            if mode=='overlap':
                mark('box','closed')
            for k in p.keys:
                n=counts.get(k,0)
                if n==0:
                    mark(k,'empty')
                for i in range(n or 0):
                    mark(k,k,i,n)
        if mode=='closed':
            mark('box','closed')
            if not label:
                mark('label','empty')
        if mode=='exit':
            mark('exit','closed')
        if label:
            mark('label','label')
        for _ in range(ms//tick):
            p.observe(None if mode=='lost' else frame,stamp/1000)
            for trace in p.drain():
                if trace['status']!='running':
                    results.append(trace)
            stamp+=tick
    trace=p.snapshot()
    return dict(trace=trace,start=p.started,cycles=len(results),expected=sample['expected'],
                match=len(results)==1 and trace['status']==sample['expected'],duration=stamp)


def preflight(spec):
    for case in ('normal','missing','early'):
        result=run(spec,example(spec,case))
        if not result['match']:
            raise ValueError('标准回放未通过，请核对流程、稳定时长、采样频率与超时设置。'+result['trace']['message'])


def replay(data):
    spec=data.get('spec')
    validate(spec)
    sample=data.get('sample')
    if sample is None:
        cases=['normal','missing','repair','early']
        p=Packing(spec,regions_for(spec))
        if any(p.parents[k] for k in p.required):
            cases.append('order')
        return {case:example(spec,case) for case in cases}
    return run(spec,sample)
