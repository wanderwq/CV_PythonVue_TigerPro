// A static height field. Only recompute when the visible canvas changes size.
function render(canvas, theme) {
  const dark = theme === 'dark'
  const { clientWidth: w, clientHeight: h } = canvas
  if (!w || !h) return
  const dpr = Math.min(2, window.devicePixelRatio || 1)
  canvas.width = Math.round(w * dpr)
  canvas.height = Math.round(h * dpr)
  const ctx = canvas.getContext('2d')
  if (!ctx) return
  ctx.scale(dpr, dpr)
  if (dark) ctx.globalCompositeOperation = 'lighter'
  const { sin, cos, exp, PI } = Math
  const glow = (x, y, radius, color) => {
    const light = ctx.createRadialGradient(x, y, 0, x, y, radius)
    light.addColorStop(0, color)
    light.addColorStop(1, 'transparent')
    ctx.fillStyle = light
    ctx.fillRect(x - radius, y - radius, radius * 2, radius * 2)
  }
  glow(w * .64, h * .48, w * .37, dark ? '#00657574' : '#84ced333')
  glow(w * .34, h * .78, w * .32, dark ? '#0347c14a' : '#83b7f536')
  const height = (u, z) => {
    const crest = exp(-((u - .62 + z * .23) ** 2) * 36)
    return h * (.59 + .52 * z + .105 * sin(u * 13 + 5 * z)
      - crest * .36 * cos(z * 5 - .7) + .08 * cos(u * 19 - z * 6))
  }
  // Sample across a perspective grid. Increasing the near-plane spacing keeps
  // individual points legible on high density and small screens.
  const cols = Math.min(310, Math.ceil(w / 3.8))
  const rows = Math.min(112, Math.ceil(h / 3) + 24)
  for (let j = 0; j < rows; j++) {
    const depth = j / rows
    const z = depth ** 1.45 - .43
    const tint = (1 + cos(7 * z)) / 2
    ctx.fillStyle = dark
      ? `rgb(${Math.floor(23 + 56 * tint)},${Math.floor(105 + 145 * tint)},255)`
      : `rgb(${Math.floor(42 - 10 * tint)},${Math.floor(109 + 41 * tint)},${Math.floor(218 - 27 * tint)})`
    for (let i = -cols; i < cols; i++) {
      const x = .62 + i / cols * (1 + z * .65) + z * .16
      if (x <= 0 || x >= 1) continue
      const size = .62 + depth * 1.23
      const y = height(x, z)
      ctx.globalAlpha = Math.min(1, x * 3.6) * (.24 + .64 * tint) * Math.min(1, depth * 4) * (dark ? 1 : .58)
      ctx.fillRect(x * w, y, size, size)
      if ((i * 193 + j * 331) % 37 === 0) {
        ctx.globalAlpha *= .6
        ctx.fillRect(x * w, y + sin(j * i + 27) * h * .38, size, size)
      }
    }
  }
  for (const z of [-.3, -.08, .03, .22, .42]) {
    ctx.beginPath()
    for (let x = 0; x <= w; x += 2) ctx.lineTo(x, height(x / w, z))
    ctx.strokeStyle = dark ? (z < 0 ? '#52abfe' : '#66fff2') : '#4489ba'
    ctx.lineWidth = .8
    ctx.globalAlpha = .42
    ctx.stroke()
  }
  ctx.globalAlpha = 1
  for (const [u, z] of [[.33, .22], [.55, .03], [.75, -.08], [.89, .42]]) {
    const x = u * w, y = height(u, z)
    glow(x, y, 18, dark ? '#19ddecaa' : '#51a5cd39')
    ctx.fillStyle = dark ? '#dfffff' : '#207ca7'
    ctx.beginPath()
    ctx.arc(x, y, 2.4, 0, 2 * PI)
    ctx.fill()
    ctx.strokeStyle = dark ? '#71ffff95' : '#398dac71'
    ctx.beginPath()
    ctx.arc(x, y, 6.5, 0, 2 * PI)
    ctx.stroke()
  }
}

const canvases = new WeakMap()
export const vPointCloud = {
  mounted(canvas, { value }) {
    const state = { theme: value, observer: new ResizeObserver(() => render(canvas, state.theme)) }
    canvases.set(canvas, state)
    state.observer.observe(canvas)
  },
  updated(canvas, { value, oldValue }) {
    const state = canvases.get(canvas)
    if (value === oldValue || !state) return
    state.theme = value
    render(canvas, value)
  },
  unmounted(canvas) {
    canvases.get(canvas)?.observer.disconnect()
    canvases.delete(canvas)
  },
}
