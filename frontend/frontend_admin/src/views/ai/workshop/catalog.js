const pages = {
  'image-classification': 'imgcls', 'pose-estimation': 'pose', 'wholebody-pose-estimation': 'pose',
  'instance-segmentation': 'segment', 'interactive-segmentation': 'segment', 'image-inpainting': 'inpaint',
  'automatic-speech-recognition': 'asr', 'audio-text-to-text': 'asr', 'text-to-speech':'tts', 'talking-head':'talker',
  'text-classification': 'text', 'zero-shot-classification': 'text', 'fill-mask': 'text', 'token-classification':'ner',
  translation:'generate', summarization:'generate', 'text-generation':'generate', 'question-answering':'qa',
  ocr:'ocr', 'text-detection':'paddleocr', 'text-recognition':'paddleocr', 'table-structure':'table',
  'face-recognition':'face', 'person-reid':'reid', 'vehicle-reid':'mtmc',
  'visual-diagnosis':'defect', 'abdominal-ct-diagnosis':'radar',
}

export function isStrongReid(row) {
  return row.task === 'person-reid' && ['osnet-x1-0','clip-reid-person','fastreid-osnet'].includes(row.modelKey)
}

export function target(row) {
  if (isStrongReid(row)) return 'mtmc'
  if (row.modelKey === 'opencv-handpose-mediapipe') return 'handpose'
  if (['object-detection','obb'].includes(row.task)) return 'image'
  return Object.hasOwn(pages,row.task) ? pages[row.task] : undefined
}

export function stateOf(row, available) {
  if (row.status !== '0') return '已停用'
  if (row.runtimeReady === false) return '环境未就绪'
  if (!available.has(row.id)) return '待准备'
  if (!target(row)) return '暂无测试页'
  return '可测试'
}

export function byExample(a,b) {
  return Number(!!b.example) - Number(!!a.example)
    || Number(b.state === '可测试') - Number(a.state === '可测试')
    || b.id - a.id
}

export function exampleLabel(example) {
  if (example.caption) return example.caption
  return example.count != null ? example.count + ' 个目标' : '推理结果'
}
