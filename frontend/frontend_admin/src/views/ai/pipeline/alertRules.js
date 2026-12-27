// Simulate the published SE7 graph on cloud predictions. No camera, persistent
// event or license state is involved. All geometry uses normalized coordinates.
function area([x,y,r,b]) { return Math.max(0,r-x)*Math.max(0,b-y) }
function overlap(a,b) {
  const intersection=area([Math.max(a[0],b[0]),Math.max(a[1],b[1]),Math.min(a[2],b[2]),Math.min(a[3],b[3])])
  return intersection/Math.max(1/409600,area(a)+area(b)-intersection)
}
const centerX=b=>(b[0]+b[2])/2
const centerY=b=>(b[1]+b[3])/2
function inside(b,region){
  const x=centerX(b),y=centerY(b)
  if(Array.isArray(region)){
    let odd=false
    for(let i=0;i<region.length;i++){
      const [u,v]=region[i], [s,t]=region[(i+region.length-1)%region.length]
      if((v>y)!==(t>y)&&x<(s-u)*(y-v)/(t-v)+u)odd=!odd
    }
    return odd
  }
  return {full:true,left:x<=.5,right:x>=.5,top:y<=.5,bottom:y>=.5}[region]===true
}

export function validPolygon(points){
  if(points.length<3||points.length>32||points.some(p=>p.length!==2||p.some(x=>!Number.isFinite(x)||x<0||x>1)))return false
  const line=(i)=>[points[i],points[(i+1)%points.length]]
  const cross=([a,b],[c,d],[x,y])=>(c-a)*(y-b)-(d-b)*(x-a)
  let size=0
  for(let i=0;i<points.length;i++){
    const [a,b]=line(i)
    if(a[0]===b[0]&&a[1]===b[1])return false
    size+=a[0]*b[1]-b[0]*a[1]
    for(let j=i+2;j<points.length;j++){
      if(i===0&&j===points.length-1)continue
      const [c,d]=line(j)
      if([0,1].some(k=>Math.max(a[k],b[k])<Math.min(c[k],d[k])||Math.max(c[k],d[k])<Math.min(a[k],b[k])))continue
      if(cross(a,b,c)*cross(a,b,d)<=0&&cross(c,d,a)*cross(c,d,b)<=0)return false
    }
  }
  return Math.abs(size)>1e-6
}

export function normalizedDetections(frame){
  if(!(frame.width>0 && frame.height>0))throw new Error('未取得原图尺寸，请刷新后重新验证。')
  return frame.boxes.filter(item=>item.bbox?.length===4&&item.bbox.every(Number.isFinite))
    .map(item=>({id:item.classId??item.className,score:item.confidence??item.score,
      ...(item.className?{label:item.className}:{}),
      box:item.bbox.map((v,i)=>Math.max(0,Math.min(1,v/(i%2?frame.height:frame.width))))}))
}

export function detectors(graph){
  const plan=new Map()
  for(const n of graph.nodes){
    if(n.type!=='detect.yolo')continue
    const id=n.config.releaseId,nms=n.config.nms??.45
    const key=JSON.stringify([id,nms])
    if(!plan.has(key))plan.set(key,{id,nms,nodes:[]})
    plan.get(key).nodes.push(n.id)
  }
  return [...plan.values()]
}

function crossing(items,state,age,line,index){
  state.tracks=(state.tracks||[]).filter(t=>index-t.index<=age)
  if(state.tracks.length>600)state.tracks=state.tracks.sort((a,b)=>b.index-a.index).slice(0,600)
  const open=new Set(state.tracks)
  return [...items].sort((a,b)=>b.score-a.score).filter(({id,box})=>{
    let best=null,threshold=.2
    for(const track of open){
      if(track.id!==id)continue
      const iou=overlap(track.box,box)
      if(iou>threshold){best=track;threshold=iou}
    }
    const crossed=best && (centerY(best.box)<line)!==(centerY(box)<line)
    if(best){open.delete(best);Object.assign(best,{box,index})}
    else state.tracks.push({box,id,index})
    return !!crossed
  })
}

export function checkGraphSequence(frames,fields,fps,graph,polygon=null){
  if(!(fps>0))return []
  const value=(key,fallback)=>fields.Advanced?.[key]?.Default??fallback
  const mode=value('Mode',1),line=value('LineY',50)/100,age=value('TrackAge',15)
  const minimum=Math.max(value('MinObjects',1),mode===3?2:1)
  const state=new Map(),inputs=new Map()
  const nodes=graph.nodes
  for(const node of nodes){
    state.set(node.id,{count:0,first:0,last:0})
    inputs.set(node.id,graph.edges.filter(([a,b])=>b===node.id).map(([a])=>a))
  }
  let lastAlert=-Infinity
  return frames.map(({name,predictions},index)=>{
    const time=index/fps
    const results=new Map(),steps=[]
    let count=0,selected=0,eventCount=0,overlayCount=0
    for(const node of nodes){
      const {id,type}=node,cfg=node.config||{},s=state.get(id)
      const parents=inputs.get(id)
      const upstream=parents.flatMap(key=>results.get(key)||[])
      let boxes=upstream,reason='',received=upstream.length
      if(type==='detect.yolo'){
        boxes=(predictions[id]||[]).filter(b=>b.score>=fields.Confidence.Default/100)
        received=boxes.length
        if(!boxes.length)reason='未检出达到置信度的目标'
        if(parents.some(key=>nodes.some(n=>n.id===key&&n.type!=='source.rtsp'))){
          boxes=boxes.filter(({box})=>upstream.some(({box:[l,t,r,b]})=>
            l<centerX(box)&&centerX(box)<r&&t<centerY(box)&&centerY(box)<b))
          if(!boxes.length&&!reason)reason='目标中心不在上游目标框内'
        }
        if(mode===2){
          boxes=crossing(boxes,s,age,line,index)
          if(!boxes.length&&!reason)reason='未见同一目标跨线'
        }
        boxes=boxes.filter(({box})=>area(box)*100+1e-8>=value('MinArea',0)&&inside(box,polygon||fields.Region.Default))
        if(!boxes.length&&!reason)reason='不在检测区内或面积过小'
        if(boxes.length<minimum){
          if(!reason)reason='目标数不足 '+minimum
          boxes=[]
        }
        selected+=boxes.length
      }
      if(type==='logic.classes'||type==='logic.alert'){
        const filter=cfg.classes?.length?cfg.classes:cfg.labels||[]
        const labels=(typeof filter==='string'?filter.split(','):filter).map(v=>String(v).trim()).filter(Boolean)
        if(labels.length)boxes=boxes.filter(b=>labels.includes(String(b.id))||labels.includes(b.label))
        if(cfg.region?.length)boxes=boxes.filter(b=>inside(b.box,cfg.region))
        if(!boxes.length&&received)reason='类别或节点区域不符'
      }
      if(type==='logic.alert'){
        if(!boxes.length||time-s.last>2){s.first=time;s.count=0}
        if(boxes.length)s.count++
        s.last=time
        count=Math.max(count,s.count)
        if(boxes.length&&s.count<value('MinFrames',1))reason='连续帧不足'
        else if(boxes.length&&time-s.first<value('Duration',0))reason='持续时间不足'
        if(reason)boxes=[]
      }
      if(type==='sink.db')eventCount+=boxes.length
      if(type==='sink.overlay')overlayCount+=boxes.length
      results.set(id,boxes)
      if(type!=='source.rtsp')steps.push({id,type,received,passed:boxes.length,reason})
    }
    let reason=''
    if(!eventCount)reason=steps.find(s=>s.reason)?.reason||'没有事件输出'
    else if(time-lastAlert<Math.max(1,fields.Interval.Default))reason='告警间隔内'
    else lastAlert=time
    return {name,time,selected,count,steps,eventCount,overlayCount,triggered:!reason,reason:reason||'触发告警'}
  })
}

// Preserve the simple single-detector interface for standalone checks.
export function checkSequence(frames,fields,fps){
  return checkGraphSequence(frames.map(f=>({...f,predictions:{det:f.boxes}})),fields,fps,
    {nodes:[{id:'det',type:'detect.yolo'},{id:'alert',type:'logic.alert'},{id:'db',type:'sink.db'}],
      edges:[['det','alert'],['alert','db']]})
}
