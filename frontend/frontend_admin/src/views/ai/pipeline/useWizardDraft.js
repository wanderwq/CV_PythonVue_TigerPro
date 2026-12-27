import {ref,watch,onBeforeUnmount} from 'vue'
import request from '../../../api/request'
import {readDraft,writeDraft} from './authoring.js'

// The server owns the project + author draft. A per-tab copy protects the
// typing interval and is used only for the exact server generation it came from.
export function useWizardDraft({path,key,canEdit,createDialog,name,model,preset}){
  const status=ref(''),generation=ref(0),value=ref(),failed=ref(false)
  let pending,saveTimer,saving,change=0
  const current=()=>({name:name.value,preset:preset.value,model:model.value??null})
  function sync(row){
    generation.value=row?.generation||0
    const cached=readDraft(key('new'))
    value.value=cached?.generation===generation.value?cached.value:row?.value
    if(!value.value&&cached?.preset&&!row?.generation)value.value=cached
    status.value=value.value?'已恢复未完成的向导':''
    failed.value=false
  }
  function remember(){
    pending={generation:generation.value,value:current()}
    change++
    value.value=pending.value
    status.value=writeDraft(key('new'),pending)?'正在同步向导…':'浏览器未保存，正在同步向导…'
    clearTimeout(saveTimer)
    saveTimer=setTimeout(flush,550)
  }
  watch([name,preset,model],()=>{
    if(createDialog.value&&canEdit.value)remember()
  },{flush:'sync'})
  async function flush(){
    clearTimeout(saveTimer)
    while(saving){if(!await saving)return false}
    if(!pending)return true
    const sequence=change
    saving=request.put(path()+'/wizard',pending).then(({data})=>{
      generation.value=data.generation
      failed.value=false
      if(sequence===change){
        pending=null
        writeDraft(key('new'),null)
        value.value=data.value
        status.value='向导已保存到当前项目'
      }else{
        pending.generation=data.generation
        writeDraft(key('new'),pending)
      }
      return true
    }).catch(e=>{
      failed.value=true
      status.value=e.response?.status===409?'其他窗口已更改，同步已暂停。请核对后重新加载。':'向导保存失败，请核对权限或网络。'
      return false
    }).finally(()=>{saving=null})
    return await saving && (!pending||flush())
  }
  function reset(){
    clearTimeout(saveTimer)
    pending=null
    writeDraft(key('new'),null)
    value.value=null;status.value='';failed.value=false
  }
  watch(createDialog,open=>{if(!open&&pending)flush()})
  onBeforeUnmount(()=>clearTimeout(saveTimer))
  return {status,generation,value,failed,sync,flush,reset}
}
