<template>
  <main class="login-root" :data-theme="theme">
    <section class="identity">
      <canvas v-point-cloud aria-hidden="true"></canvas>
      <BrandAssemble :size="logoSize" />
      <div>
        <h1 aria-label="AI Platform">
          <svg viewBox="167 62 296 64" aria-hidden="true">
            <image href="/brand-logo.svg?v=ai1" width="480" height="180" />
          </svg>
        </h1>
        <p>模型测试、数据标注与训练平台</p>
      </div>
    </section>
    <div class="auth">
      <button class="theme-toggle" type="button" :aria-label="themeLabel" :title="themeLabel" @click="toggleTheme">
        <el-icon :size="18"><Sunny v-if="isDark" /><Moon v-else /></el-icon>
        {{ isDark ? '亮色' : '暗色' }}
      </button>
      <LoginBox />
    </div>
  </main>
</template>

<script setup>
import { onBeforeUnmount, onMounted, ref } from 'vue'
import BrandAssemble from '../components/BrandAssemble.vue'
import LoginBox from '../components/LoginBox.vue'
import { useLoginTheme } from '../composables/useLoginTheme'
import { vPointCloud } from '../../../shared/pointCloud'

const { theme, isDark, label:themeLabel, toggle:toggleTheme } = useLoginTheme()
const logoSize = ref(96)
function resize() {
  logoSize.value = window.innerWidth < 800 ? 49 : 104
}
onMounted(() => {
  resize()
  window.addEventListener('resize', resize)
})
onBeforeUnmount(() => window.removeEventListener('resize', resize))
</script>

<style scoped>
.login-root {
  min-height:100dvh; display:grid; grid-template-columns:54% 46%; color:#122942;
  --secondary:#536881; --input:#fff; --line:#bfcede; --accent:#105acf;
}
.login-root[data-theme=dark] {
  background:#081b2e; color:#f0f6ff;
  --secondary:#b9cadc; --input:#10283f; --line:#39546b; --accent:#59ded6;
}
.identity { color:white; position:relative; isolation:isolate; overflow:hidden; display:flex; flex-direction:column;
  align-items:flex-start; justify-content:center; gap:30px; padding:0 0 23vh 8vw; background:#082746; }
canvas { position:absolute; z-index:-1; width:132%; height:54%; bottom:0; right:-14%; mask-image:linear-gradient(transparent,#000 30%); }
h1 { margin:0; width:clamp(234px,28vw,480px); }
h1 svg { display:block; width:100%; overflow:hidden; }
p { margin:18px 0 0; font-size:clamp(16px,1.45vw,23px); letter-spacing:.06em; color:#d3e6ff; }
.auth { position:relative; padding:90px 42px; display:grid; place-items:center; }
.theme-toggle { position:absolute; right:32px; top:28px; border:none; color:var(--secondary); cursor:pointer; background:none; display:flex; gap:7px; align-items:center; padding:8px; }
.theme-toggle:hover { color:var(--accent) }
@media(max-width:799px) {
 .login-root { grid-template-columns:100%; grid-template-rows:clamp(156px,25vh,250px) auto; }
 .identity { padding:0 0 32px; flex-direction:row; align-items:center; gap:14px; }
 canvas { height:68%; bottom:-24%; }
 h1 { width:160px; }
 p { font-size:13px; margin-top:6px; }
 .auth { padding:56px 24px 34px; align-items:start; }
 .theme-toggle { right:16px; top:12px; }
}
</style>
