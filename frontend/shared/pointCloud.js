// A static height field. Only recompute when the visible canvas changes size.
function render(canvas) {
  const { clientWidth: w, clientHeight: h } = canvas
  if (!w || !h) return
  const dpr = Math.min(2, window.devicePixelRatio || 1)
  canvas.width = Math.round(w * dpr)
  canvas.height = Math.round(h * dpr)
  const ctx = canvas.getContext('2d')
  if (!ctx) return
  ctx.scale(dpr, dpr)
  ctx.globalCompositeOperation = 'lighter'
  const { sin, cos, exp, PI } = Math
  const glow = (x, y, radius, color) => {
    const light = ctx.createRadialGradient(x, y, 0, x, y, radius)
    light.addColorStop(0, color)
    light.addColorStop(1, 'transparent')
    ctx.fillStyle = light
    ctx.fillRect(x - radius, y - radius, radius * 2, radius * 2)
  }
  glow(w * .64, h * .48, w * .37, '#00657574')
  glow(w * .34, h * .78, w * .32, '#0347c14a')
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
    ctx.fillStyle = `rgb(${Math.floor(23 + 56 * tint)},${Math.floor(105 + 145 * tint)},255)`
    for (let i = -cols; i < cols; i++) {
      const x = .62 + i / cols * (1 + z * .65) + z * .16
      if (x <= 0 || x >= 1) continue
      const size = .62 + depth * 1.23
      const y = height(x, z)
      ctx.globalAlpha = Math.min(1, x * 3.6) * (.24 + .64 * tint) * Math.min(1, depth * 4)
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
    ctx.strokeStyle = z < 0 ? '#52abfe' : '#66fff2'
    ctx.lineWidth = .8
    ctx.globalAlpha = .42
    ctx.stroke()
  }
  ctx.globalAlpha = 1
  for (const [u, z] of [[.33, .22], [.55, .03], [.75, -.08], [.89, .42]]) {
    const x = u * w, y = height(u, z)
    glow(x, y, 18, '#19ddecaa')
    ctx.fillStyle = '#dfffff'
    ctx.beginPath()
    ctx.arc(x, y, 2.4, 0, 2 * PI)
    ctx.fill()
    ctx.strokeStyle = '#71ffff95'
    ctx.beginPath()
    ctx.arc(x, y, 6.5, 0, 2 * PI)
    ctx.stroke()
  }
}

const observers = new WeakMap()
export const vPointCloud = {
  mounted(canvas) {
    const observer = new ResizeObserver(() => render(canvas))
    observers.set(canvas, observer)
    observer.observe(canvas)
  },
  unmounted(canvas) {
    observers.get(canvas)?.disconnect()
    observers.delete(canvas)
  },
}
