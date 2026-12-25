<template>
  <main class="login-root" :data-theme="theme">
    <section class="identity">
      <canvas v-point-cloud="theme" aria-hidden="true"></canvas>
      <div>
        <h1>{{ platformName }}</h1>
        <p>从数据标注、模型训练到边缘部署</p>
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
import LoginBox from '../components/LoginBox.vue'
import { useLoginTheme } from '../composables/useLoginTheme'
import { vPointCloud } from '../../../shared/pointCloud'
import { platformName } from '../../../shared/platformBrand'

const { theme, isDark, label:themeLabel, toggle:toggleTheme } = useLoginTheme()
</script>

<style scoped>
.login-root {
  min-height:100dvh; display:grid; grid-template-columns:54% 46%; color:#122942; background:#fff;
  --identity-bg:#edf5ff; --identity-text:#172e48; --identity-sub:#46617d;
  --secondary:#536881; --input:#fff; --line:#bfcede; --accent:#105acf;
}
.login-root[data-theme=dark] {
  background:#081b2e; color:#f0f6ff;
  --identity-bg:#082746; --identity-text:#fff; --identity-sub:#d3e6ff;
  --secondary:#b9cadc; --input:#10283f; --line:#39546b; --accent:#59ded6;
}
.identity { color:var(--identity-text); position:relative; isolation:isolate; overflow:hidden; display:flex; flex-direction:column;
  align-items:flex-start; justify-content:center; padding:0 32px 18vh 8vw; background:var(--identity-bg); }
canvas { position:absolute; z-index:-1; width:132%; height:54%; bottom:0; right:-14%; mask-image:linear-gradient(transparent,#000 30%); }
h1 { margin:0; font-size:clamp(32px,3.55vw,58px); line-height:1.22; font-weight:700; text-wrap:balance; }
p { margin:18px 0 0; font-size:clamp(16px,1.45vw,23px); letter-spacing:.06em; color:var(--identity-sub); }
.auth { position:relative; padding:90px 42px; display:grid; place-items:center; }
.theme-toggle { position:absolute; right:32px; top:28px; border:none; color:var(--secondary); cursor:pointer; background:none; display:flex; gap:7px; align-items:center; padding:8px; }
.theme-toggle:hover { color:var(--accent) }
@media(max-width:799px) {
 .login-root { grid-template-columns:100%; grid-template-rows:clamp(156px,25vh,250px) auto; }
 .identity { padding:16px 20px; align-items:center; text-align:center; }
 canvas { height:68%; bottom:-24%; }
 h1 { font-size:clamp(24px,6.5vw,36px); }
 p { font-size:13px; margin-top:6px; }
 .auth { padding:56px 24px 34px; align-items:start; }
 .theme-toggle { right:16px; top:12px; }
}
</style>
