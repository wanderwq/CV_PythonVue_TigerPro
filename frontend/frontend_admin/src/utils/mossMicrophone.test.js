import test from 'node:test'
import assert from 'node:assert/strict'
import { createMossMicrophone, microphoneIssue, microphoneError } from './mossMicrophone.js'

function fixture() {
  const track = { readyState: 'live', stop() { this.readyState = 'ended' } }
  const stream = { getTracks: () => [track], getAudioTracks: () => [track] }
  const processor = { connect() {}, disconnect() {} }
  const win = {
    isSecureContext: true,
    navigator: { mediaDevices: { getUserMedia: async () => stream } },
    AudioContext: class {
      sampleRate = 48000
      createMediaStreamSource() { return { connect() {} } }
      createScriptProcessor() { return processor }
      async close() {}
    },
  }
  return { track, stream, processor, win }
}

test('distinguish insecure origins, unsupported browsers and permission denial', () => {
  assert.match(microphoneIssue({ isSecureContext: false }), /HTTPS/)
  assert.match(microphoneIssue({ isSecureContext: true, navigator: {} }), /浏览器/)
  assert.match(microphoneError({ name: 'NotAllowedError' }), /允许/)
  assert.match(microphoneError({ name: 'NotFoundError' }), /未找到/)
  assert.equal(microphoneIssue(fixture().win), '')
})

test('a permission grant after cancellation stops the late stream', async () => {
  const { win, track } = fixture()
  const mic = createMossMicrophone(null, null, win)
  const pending = mic.start()
  mic.stop()
  assert.equal(await pending, false)
  assert.equal(track.readyState, 'ended')
})

test('release the microphone when audio setup fails', async () => {
  const { win, track } = fixture()
  win.AudioContext = class { constructor() { throw Error('failed') } }
  const mic = createMossMicrophone(null, null, win)
  await assert.rejects(mic.start(), /failed/)
  assert.equal(track.readyState, 'ended')
})

test('resample to 16 kHz PCM and stop streaming when disconnected', async () => {
  const { win, track, processor } = fixture()
  let audio
  const mic = createMossMicrophone(chunk => { audio = chunk }, () => mic.stop(), win)
  assert.equal(await mic.start(), true)
  processor.onaudioprocess({ inputBuffer: { getChannelData: () => new Float32Array(480) } })
  assert.equal(audio.byteLength, 320)
  track.onended()
  assert.equal(track.readyState, 'ended')
  assert.equal(processor.onaudioprocess, null)
  mic.stop()
})
