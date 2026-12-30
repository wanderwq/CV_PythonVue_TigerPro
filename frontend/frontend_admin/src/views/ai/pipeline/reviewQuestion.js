// These are literal substitutions, not expressions. The first choice is the default.
const keyPattern=/^[\u4e00-\u9fffA-Za-z0-9_]{1,12}$/u
const valuePattern=/^[\u4e00-\u9fffA-Za-z0-9_-]+(?: [\u4e00-\u9fffA-Za-z0-9_-]+)*$/u
const token=name=>'{'+name+'}'
const size=s=>[...s].length

export function previewQuestion(v){
  const defaults=new Map((v.variables||[]).map(field=>[field.name,field.options[0]]))
  return v.question.replace(/\{([^{}]*)\}/gu,(placeholder,key)=>defaults.get(key)??placeholder)
}

export function questionIssue(v){
  const text=v.question, fields=v.variables
  if(typeof text!=='string'||!text.trim()||size(text)>240||/[\p{C}\p{Z}]/u.test(text.replaceAll(' ',''))||/rtsp:\/\//i.test(text))
    return '复核问题须为 1 至 240 字的单行文本，不可包含摄像头地址。'
  if(fields===undefined)return ''
  if(v.editable!==true||!Array.isArray(fields)||fields.length<1||fields.length>3)
    return '请设置 1 至 3 个现场可选的变量。'
  if(text.includes('://'))return '问题模板中不能填写网络地址。'
  const names=new Set()
  let rest=text, maximum=size(text)
  for(const [index,field] of fields.entries()){
    if(!field||typeof field.name!=='string'||!keyPattern.test(field.name)||names.has(field.name))
      return '第 '+(index+1)+' 个变量需要不同的名称，限 1 至 12 个汉字、英文字母、数字或下划线。'
    const {name,options}=field
    names.add(name)
    if(!Array.isArray(options)||options.length<2||options.length>12||new Set(options).size!==options.length)
      return '“'+name+'”需要 2 至 12 个互不重复的选项。'
    if(options.some(s=>typeof s!=='string'||size(s)>24||!valuePattern.test(s)))
      return '“'+name+'”的每项限 1 至 24 个汉字、英文字母、数字、下划线或短横线，中间可有单个空格。'
    if(!text.includes(token(name)))return '请在问题中插入 '+token(name)+'。'
    rest=rest.replace(token(name),'!')
    maximum+=Math.max(...options.map(size))-size(token(name))
  }
  if(/[{}]/u.test(rest))return '每个变量须在问题中出现一次，请移除重复或多余的花括号。'
  return maximum>240?'使用最长选项时，完整问题超过了 240 字。':''
}

export function changeMode(v,mode){
  const next={...v,editable:mode!=='fixed'}
  if(mode==='choices'){
    next.variables=[{name:'区域',options:['警戒区','出入口']}]
    if(next.question==='画面中是否出现需要告警的目标？')next.question='画面中是否有人进入{区域}？'
    else if(!next.question.includes('{区域}'))next.question='{区域}内，'+next.question
  }else if(next.variables){
    next.question=previewQuestion(next)
    delete next.variables
  }
  return next
}

export function renameVariable(v,index,name){
  const current=v.variables[index].name
  const variables=v.variables.map((field,i)=>i===index?{...field,name}:field)
  const question=v.question.replace(token(current),()=>token(name))
  return {...v,variables,question}
}
