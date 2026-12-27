// Simulate one detector and its task-level alert parameters using the same
// normalized boxes, IoU association and timing rules as the SE7 detector.
function area([x,y,r,b]) { return Math.max(0,r-x)*Math.max(0,b-y) }
function overlap(a,b) {
  const intersection=area([Math.max(a[0],b[0]),Math.max(a[1],b[1]),Math.min(a[2],b[2]),Math.min(a[3],b[3])])
  return intersection/Math.max(1/409600,area(a)+area(b)-intersection)
}
const centerY=b=>(b[1]+b[3])/2
function inside(b,region){
  const x=(b[0]+b[2])/2,y=centerY(b)
  return {full:true,left:x<=.5,right:x>=.5,top:y<=.5,bottom:y>=.5}[region]===true
}

export function normalizedDetections(frame){
  if(!(frame.width>0 && frame.height>0))throw new Error('未取得原图尺寸，请刷新后重新验证。')
  return frame.boxes.filter(item=>item.bbox?.length===4&&item.bbox.every(Number.isFinite))
    .map(item=>({id:item.classId??item.className,score:item.confidence??item.score,
      box:item.bbox.map((v,i)=>Math.max(0,Math.min(1,v/(i%2?frame.height:frame.width))))}))
}

export function checkSequence(frames,fields,fps){
  const value=(k,fallback)=>fields.Advanced?.[k]?.Default??fallback
  const mode=value('Mode',1),line=value('LineY',50)/100,age=value('TrackAge',15)
  const minimum=Math.max(value('MinObjects',1),mode===3?2:1)
  let lastAlert=-Infinity,first=0,last=0,count=0,tracks=[]
  return frames.map(({name,boxes},index)=>{
    const time=index/fps
    tracks=tracks.filter(t=>index-t.index<=age)
    if(tracks.length>600)tracks=tracks.sort((a,b)=>b.index-a.index).slice(0,600)
    const open=new Set(tracks)
    let selected=0,crossings=0
    const items=boxes.filter(b=>b.score>=fields.Confidence.Default/100).sort((a,b)=>b.score-a.score)
    for(const {id,box} of items){
      let best=null,threshold=.2
      if(mode===2){
        for(const track of open){
          if(track.id!==id)continue
          const iou=overlap(track.box,box)
          if(iou>threshold){best=track;threshold=iou}
        }
        const crossed=best && (centerY(best.box)<line)!==(centerY(box)<line)
        if(best){open.delete(best);Object.assign(best,{box,index})}
        else tracks.push({box,id,index})
        if(!crossed)continue
        crossings++
      }
      if(area(box)*100+1e-8>=value('MinArea',0)&&inside(box,fields.Region.Default))selected++
    }
    const met=selected>=minimum
    if(!met||time-last>2){first=time;count=0}
    if(met)count++
    last=time
    let reason=''
    if(!items.length)reason='未检出达到置信度的目标'
    else if(mode===2&&!crossings)reason='未见同一目标跨线'
    else if(!selected)reason='不在检测区内或面积过小'
    else if(!met)reason='目标数不足 '+minimum
    else if(count<value('MinFrames',1))reason='连续帧不足'
    else if(time-first<value('Duration',0))reason='持续时间不足'
    else if(time-lastAlert<Math.max(1,fields.Interval.Default))reason='告警间隔内'
    const triggered=!reason
    if(triggered)lastAlert=time
    return {name,time,selected,count,triggered,reason:reason||'触发告警'}
  })
}
