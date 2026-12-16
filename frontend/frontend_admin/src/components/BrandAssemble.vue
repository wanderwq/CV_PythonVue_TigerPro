<template>
  <button
    type="button"
    class="ai-stage"
    :class="{ assembled, reduced: reducedMotion }"
    :style="{ '--size': `${size}px` }"
    aria-label="AI Platform 标识，点击重播聚合动画"
    @click="replay"
  >
    <span class="ai-floor" aria-hidden="true" />

    <span v-if="!assembled" :key="cycle" class="ai-build" aria-hidden="true">
      <svg class="ai-plate" viewBox="8 8 112 112">
        <rect x="8" y="8" width="112" height="112" rx="27" fill="#172A40" />
      </svg>

      <!-- 第一阶段：A、I 各 9 块分别由远及近聚合成字母；第二阶段：两字母相向合拢成完整标识 -->
      <span
        v-for="letter in letters"
        :key="letter.id"
        class="ai-letter"
        :class="`ai-letter-${letter.id}`"
        @animationend.self="onLetterMerged"
      >
        <span
          v-for="piece in letter.pieces"
          :key="piece.key"
          class="ai-piece"
          :style="piece.style"
        >
          <svg :viewBox="piece.viewBox" preserveAspectRatio="none" class="ai-svg">
            <path :d="letter.path" :fill="letter.fill" />
          </svg>
        </span>
      </span>
    </span>

    <svg class="ai-whole" viewBox="8 8 112 112" aria-hidden="true">
      <rect x="8" y="8" width="112" height="112" rx="27" fill="#172A40" />
      <path v-for="letter in letters" :key="letter.id" :d="letter.path" :fill="letter.fill" />
    </svg>
    <span class="ai-shine" aria-hidden="true" />
  </button>
</template>

<script setup>
import { ref, onMounted } from 'vue'

defineProps({
  size: { type: Number, default: 220 },
})

const emit = defineEmits(['assembled'])

const A_PATH = 'M18 93 38 35H56L76 93H60L56 81H38L34 93ZM41 69H53L47 50Z'
const I_PATH = 'M81 35H109V47H102V81H109V93H81V81H88V47H81Z'
const STAGE = 112
const ORIGIN = 8

// Divide each stroke into visible pieces, leaving the A counter and I side gaps open.
function row(y, bottom, edges) {
  return edges.slice(1).map((right, i) => ({ x: edges[i], y, w: right - edges[i], h: bottom - y }))
}

const aPieces = [
  ...row(35, 55, [18, 42, 52, 76]),
  ...row(55, 74, [18, 39, 55, 76]),
  ...row(74, 93, [18, 39, 55, 76]),
]
const iPieces = [
  ...row(35, 47, [81, 90, 100, 109]),
  ...[47, 58, 70].map((y, i) => ({ x: 88, y, w: 14, h: [11, 12, 11][i] })),
  ...row(81, 93, [81, 90, 100, 109]),
]

function buildPieces(rects, side, delays) {
  return rects.map((r, i) => {
    const cx = r.x + r.w / 2 - (side < 0 ? 47 : 95)
    const cy = r.y + r.h / 2 - 64
    const spread = 1 + (i % 3) * 0.18
    return {
      key: `${side}-${i}`,
      viewBox: `${r.x} ${r.y} ${r.w} ${r.h}`,
      style: {
        left: `${((r.x - ORIGIN) / STAGE) * 100}%`,
        top: `${((r.y - ORIGIN) / STAGE) * 100}%`,
        width: `calc(${(r.w / STAGE) * 100}% + 0.4px)`,
        height: `calc(${(r.h / STAGE) * 100}% + 0.4px)`,
        '--fx': `${(side * 420 + cx * 14) * spread}px`,
        '--fy': `${cy * 16 * spread + (i % 2 ? -90 : 90)}px`,
        '--fz': `${-1500 - ((i * 7) % 5) * 240}px`,
        '--rx': `${-cy * 2.4 + side * 8}deg`,
        '--ry': `${side * 46 + cx * 1.6}deg`,
        '--rz': `${((i * 37) % 80) - 40}deg`,
        '--delay': `${delays[i]}s`,
      },
    }
  })
}

const letters = [
  {
    id: 'a',
    path: A_PATH,
    fill: '#FFFFFF',
    pieces: buildPieces(aPieces, -1, [0.06, 0, 0.14, 0.2, 0.1, 0.26, 0.18, 0.32, 0.4]),
  },
  {
    id: 'i',
    path: I_PATH,
    fill: '#34D1CF',
    pieces: buildPieces(iPieces, 1, [0.16, 0.08, 0.2, 0.28, 0.42, 0.12, 0.3, 0.36, 0.24]),
  },
]

const cycle = ref(0)
const assembled = ref(false)
const reducedMotion = ref(false)
let merged = 0

function onLetterMerged() {
  merged += 1
  if (merged === letters.length) {
    assembled.value = true
    emit('assembled')
  }
}

function replay() {
  if (reducedMotion.value) return
  merged = 0
  assembled.value = false
  cycle.value += 1
}

onMounted(() => {
  reducedMotion.value = window.matchMedia?.('(prefers-reduced-motion: reduce)').matches ?? false
  if (reducedMotion.value) {
    assembled.value = true
    emit('assembled')
  }
})
</script>

<style scoped>
.ai-stage {
  --gather: 1.4s;
  --merge-at: 1.95s;
  --merge: 0.75s;
  position: relative;
  width: var(--size);
  height: var(--size);
  padding: 0;
  border: 0;
  background: none;
  cursor: pointer;
  perspective: 1100px;
  perspective-origin: 50% 40%;
  -webkit-tap-highlight-color: transparent;
}
.ai-stage:focus-visible {
  outline: 2px solid #34d1cf;
  outline-offset: 10px;
  border-radius: 28%;
}

.ai-floor {
  position: absolute;
  left: 50%;
  bottom: -18%;
  width: 90%;
  height: 18%;
  transform: translateX(-50%);
  border-radius: 50%;
  background: radial-gradient(closest-side, rgba(52, 209, 207, 0.38), transparent);
  filter: blur(6px);
  opacity: 0;
  animation: floor-in 1.4s 1.6s ease-out forwards;
}

.ai-build {
  position: absolute;
  inset: 0;
  transform-style: preserve-3d;
}

.ai-plate {
  position: absolute;
  inset: 0;
  width: 100%;
  height: 100%;
  opacity: 0;
  transform: scale(0.72);
  animation: plate-in var(--merge) var(--merge-at) cubic-bezier(0.16, 1, 0.3, 1) forwards;
}

.ai-letter {
  position: absolute;
  inset: 0;
  transform-style: preserve-3d;
  animation: merge var(--merge) var(--merge-at) cubic-bezier(0.65, 0, 0.2, 1.25) both;
}
.ai-letter-a { --apart: calc(var(--size) * -0.2); }
.ai-letter-i { --apart: calc(var(--size) * 0.2); }

.ai-piece {
  position: absolute;
  transform-style: preserve-3d;
  will-change: transform, opacity, filter;
  opacity: 0;
  animation: fly-in var(--gather) var(--delay) cubic-bezier(0.16, 1, 0.3, 1) forwards;
}
.ai-svg {
  display: block;
  width: 100%;
  height: 100%;
}

@keyframes fly-in {
  0% {
    opacity: 0;
    filter: blur(10px) drop-shadow(0 0 0 rgba(52, 209, 207, 0));
    transform: translate3d(var(--fx), var(--fy), var(--fz)) rotateX(var(--rx)) rotateY(var(--ry)) rotateZ(var(--rz));
  }
  18% {
    opacity: 1;
  }
  62% {
    filter: blur(0) drop-shadow(0 0 8px rgba(52, 209, 207, 0.85));
    transform: translate3d(calc(var(--fx) * 0.04), calc(var(--fy) * 0.04), 50px) rotateX(calc(var(--rx) * 0.06))
      rotateY(calc(var(--ry) * 0.06)) rotateZ(calc(var(--rz) * 0.04));
  }
  100% {
    opacity: 1;
    filter: blur(0) drop-shadow(0 0 0 rgba(52, 209, 207, 0));
    transform: translate3d(0, 0, 0) rotateX(0) rotateY(0) rotateZ(0);
  }
}

/* 字母成形期间两组左右分开，随后相向合拢到最终位置 */
@keyframes merge {
  from { transform: translateX(var(--apart)); }
  to { transform: translateX(0); }
}
@keyframes plate-in {
  to { opacity: 1; transform: scale(1); }
}

.ai-whole {
  position: absolute;
  inset: 0;
  width: 100%;
  height: 100%;
  opacity: 0;
  pointer-events: none;
}

.ai-shine {
  position: absolute;
  inset: 0;
  border-radius: 24%;
  overflow: hidden;
  pointer-events: none;
}
.ai-shine::after {
  content: '';
  position: absolute;
  top: -20%;
  left: -60%;
  width: 40%;
  height: 140%;
  background: linear-gradient(90deg, transparent, rgba(255, 255, 255, 0.35), transparent);
  transform: skewX(-18deg);
  opacity: 0;
}

/* 聚合完成：切换为整图消除拼缝，并做一次锁定光扫 + 呼吸光晕 */
.assembled .ai-whole {
  opacity: 1;
  animation: lock-pulse 3.6s 0.2s ease-in-out infinite;
}
.assembled .ai-shine::after {
  animation: sweep 1.1s ease-out forwards;
}
.assembled:hover .ai-whole {
  transform: translateY(-3px);
  transition: transform 0.3s ease;
}

@keyframes sweep {
  0% { left: -60%; opacity: 0; }
  20% { opacity: 1; }
  100% { left: 130%; opacity: 0; }
}
@keyframes lock-pulse {
  0%, 100% { filter: drop-shadow(0 10px 28px rgba(52, 209, 207, 0.18)); }
  50% { filter: drop-shadow(0 12px 40px rgba(52, 209, 207, 0.42)); }
}
@keyframes floor-in {
  to { opacity: 1; }
}

.reduced .ai-floor { animation: none; opacity: 1; }
.reduced .ai-shine::after { animation: none; }
.reduced .ai-whole { animation: none; }
</style>
