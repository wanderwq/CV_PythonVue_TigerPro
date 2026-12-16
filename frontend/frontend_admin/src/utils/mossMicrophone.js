export function microphoneIssue(win = window) {
  if (!win.isSecureContext) {
    return '当前 HTTP 地址无法使用麦克风。请通过 HTTPS 或本机回环地址打开控制台。'
  }
  if (!win.navigator.mediaDevices?.getUserMedia || !(win.AudioContext || win.webkitAudioContext)) {
    return '当前浏览器不支持语音采集，请用最新版 Chrome、Edge 或 Safari 打开。'
  }
  return ''
}

export function microphoneError(error) {
  switch (error?.name) {
    case 'NotAllowedError':
    case 'SecurityError':
      return '请在浏览器的网站设置和系统隐私设置中允许使用麦克风，然后重试。'
    case 'NotFoundError':
      return '未找到麦克风，请连接音频输入设备后重试。'
    case 'NotReadableError':
      return '无法读取麦克风，请检查设备连接或关闭正在占用它的应用。'
    default:
      return '麦克风初始化失败，请检查音频输入设备后重试。'
  }
}

function downsampleTo16k(float32, inRate) {
  const ratio = inRate / 16000
  const outLen = Math.floor(float32.length / ratio)
  const out = new Int16Array(outLen)
  for (let i = 0; i < outLen; i++) {
    const s = Math.max(-1, Math.min(1, float32[Math.floor(i * ratio)]))
    out[i] = s < 0 ? s * 0x8000 : s * 0x7fff
  }
  return out.buffer
}

// Permission prompts can resolve after cancellation, navigation or a second call.
export function createMossMicrophone(send, onEnded, win = window) {
  let current = null

  function stop() {
    const mic = current
    current = null
    if (!mic) return
    if (mic.processor) {
      mic.processor.onaudioprocess = null
      mic.processor.disconnect()
    }
    mic.stream?.getTracks().forEach(track => track.stop())
    mic.context?.close().catch(() => {})
  }

  async function start() {
    stop()
    const mic = {}
    current = mic
    try {
      const stream = await win.navigator.mediaDevices.getUserMedia({
        audio: { echoCancellation: true, noiseSuppression: true },
      })
      if (current !== mic) {
        stream.getTracks().forEach(track => track.stop())
        return false
      }
      mic.stream = stream
      const track = stream.getAudioTracks()[0]
      if (!track || track.readyState === 'ended') throw new DOMException('No audio input', 'NotFoundError')
      track.onended = () => {
        if (current === mic) onEnded()
      }
      const ctx = new (win.AudioContext || win.webkitAudioContext)()
      mic.context = ctx
      if (ctx.state === 'suspended') await ctx.resume()
      if (current !== mic) return false
      const source = ctx.createMediaStreamSource(stream)
      const processor = ctx.createScriptProcessor(4096, 1, 1)
      mic.processor = processor
      processor.onaudioprocess = event => {
        if (current === mic) send(downsampleTo16k(event.inputBuffer.getChannelData(0), ctx.sampleRate))
      }
      source.connect(processor)
      processor.connect(ctx.destination)
      return true
    } catch (error) {
      if (current !== mic) return false
      stop()
      throw error
    }
  }

  return { start, stop }
}
