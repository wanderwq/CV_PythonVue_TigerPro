import test from 'node:test'
import assert from 'node:assert/strict'
import {changeMode,questionIssue,previewQuestion,renameVariable} from './reviewQuestion.js'
import {versionDraft} from './packingSop.js'
import {describeRelease} from '../edge/delivery.js'

const row={question:'画面中是否出现需要告警的目标？',app:'p5-native-vlm',editable:false,version:3,digest:'x'.repeat(64)}
const choices=changeMode(row,'choices')
const multiple={...choices,question:'{目标}是否进入{区域}？',variables:[...choices.variables,{name:'目标',options:['行人','fire truck']}]}

test('review editor retains immutable model pin and defaults through drafts and mode changes',()=>{
  assert.equal(questionIssue(choices),'')
  assert.equal(questionIssue(multiple),'')
  assert.equal(previewQuestion(multiple),'行人是否进入警戒区？')
  const renamed=renameVariable(multiple,1,'物料_1')
  assert.equal(renamed.question,'{物料_1}是否进入{区域}？')
  assert.equal(questionIssue(renamed),'')
  assert.deepEqual(versionDraft({fields:{},verification:renamed}),{fields:{},verification:renamed})
  assert.equal(multiple.variables[1].name,'目标')
  assert.deepEqual(changeMode(renamed,'fixed'),{...row,question:previewQuestion(multiple)})
  assert.deepEqual(changeMode(renamed,'free'),{...row,editable:true,question:previewQuestion(multiple)})
  assert.equal(questionIssue({...row,question:'{原文}'}),'')
  assert.match(describeRelease({ID:'p5-7',Contract:{Runtime:'se7-review-v2'}}),/7\.10\.1/)
})

test('review templates require exact placeholders, checked choices and length after expansion',()=>{
  for(const question of ['{区域}{区域}','{其他}','{区域}{}','{{区域}}','{区域} https://x','{区域}\n','{区域}\u00a0','{区域}'+ 'a'.repeat(237)])
    assert.ok(questionIssue({...choices,question}),question)
  assert.ok(questionIssue({...multiple,question:'{目{区域}标}'}))
  assert.ok(questionIssue({...choices,editable:false}))
  assert.ok(questionIssue({...choices,variables:[]}))
  assert.ok(questionIssue({...choices,variables:[...choices.variables,...choices.variables]}))
  for(const options of [['a'],['a','a'],['a','a  b'],['a',' a'],['a','a*'],['a','a'.repeat(25)],Array.from({length:13},(_,i)=>String(i))])
    assert.ok(questionIssue({...choices,variables:[{name:'区域',options}]}))
  const expanded={...choices,variables:[{name:'区域',options:['A','x'.repeat(24)]}]}
  assert.equal(questionIssue({...expanded,question:'{区域}'+'a'.repeat(216)}),'')
  assert.match(questionIssue({...expanded,question:'{区域}'+'a'.repeat(217)}),/最长选项/)
})
