<template>
  <el-container class="layout" @keydown.esc="drawer = false">
    <button v-if="drawer" class="scrim" aria-label="收起导航" @click="drawer = false"></button>
    <el-aside
      :width="collapse ? `${ASIDE_COLLAPSED}px` : `${asideWidth}px`"
      class="aside"
      :class="{ 'aside-resizing': resizing, 'drawer-open': drawer }"
    >
      <div class="logo" :class="{ 'logo-collapsed': collapse }">
        <img v-if="collapse" class="logo-icon" src="/brand-icon.svg?v=ai1" alt="AI Platform" />
        <img v-else class="logo-lockup" src="/brand-logo.svg?v=ai1" alt="AI Platform" />
      </div>
      <nav class="pinned" aria-label="常用功能" v-if="pins.length">
        <router-link v-for="item in pins" :key="item.name" :to="{ path: item.path, query: item.query }" :title="item.name" :class="{current: $route.path === item.path && $route.query.tab === item.query?.tab}" @click="drawer = false">
          <el-icon><component :is="item.icon" /></el-icon><span v-if="!collapse">{{ item.name }}</span>
        </router-link>
      </nav>
      <el-menu
        @select="drawer = false"
        popper-class="nav-popup"
        :default-active="$route.path"
        :collapse="collapse"
        :show-timeout="0"
        :hide-timeout="0"
        router
        background-color="transparent"
        text-color="#c6d4e6"
        active-text-color="#fff"
        class="side-menu"
      >
        <el-menu-item index="/index">
          <el-icon><Grid /></el-icon>
          <template #title>工作台</template>
        </el-menu-item>

        <!-- AI智能识别 / 系统管理 等均由后端菜单(sys_menu)驱动，受权限控制 -->
        <MenuItem v-for="m in store.routers" :key="m.id" :item="m" base-path="" />

        <!-- 种子菜单存在本地改动时，用权限受控的只读入口保证新场景总览可发现。 -->
        <el-menu-item
          v-if="showScenarioFallback"
          index="/ai/scenarios"
          title="生产模型场景"
        >
          <el-icon><Grid /></el-icon>
          <template #title>生产模型场景</template>
        </el-menu-item>
      </el-menu>

      <!-- 拖拽调整侧边栏宽度：双击恢复默认；键盘左右方向键微调 -->
      <div
        v-show="!collapse"
        class="aside-resizer"
        :class="{ active: resizing }"
        role="separator"
        aria-orientation="vertical"
        aria-label="调整侧边栏宽度"
        :aria-valuemin="ASIDE_MIN"
        :aria-valuemax="ASIDE_MAX"
        :aria-valuenow="asideWidth"
        tabindex="0"
        title="拖动调整宽度，双击恢复默认"
        @pointerdown="onResizeStart"
        @dblclick="resetAsideWidth"
        @keydown="onResizerKeydown"
      ></div>
    </el-aside>

    <el-container style="min-width:0;flex-direction:column" :inert="drawer">
      <el-header class="header">
        <div class="header-left">
          <button class="collapse-btn" aria-label="切换导航" @click="narrow ? drawer = true : collapse = !collapse">
            <el-icon><Expand v-if="collapse || narrow" /><Fold v-else /></el-icon>
          </button>
          <el-breadcrumb separator="/">
            <el-breadcrumb-item :to="{ path: '/index' }">工作台</el-breadcrumb-item>
            <el-breadcrumb-item v-if="$route.name !== 'home'">{{ $route.meta.title }}</el-breadcrumb-item>
          </el-breadcrumb>
        </div>
        <div class="header-right">
          <button type="button" class="finder" aria-label="搜索功能" @click="searchOpen = true">
            <el-icon><Search /></el-icon><span>搜索功能</span><kbd>{{ shortcut }}</kbd>
          </button>
          <el-select
            v-if="store.contexts.length"
            :model-value="store.contextOrgId"
            :placeholder="store.isAdmin ? '全部组织' : '请选择工作身份'"
            class="context-field" aria-label="工作组织"
            :loading="switchingContext"
            @change="switchWorkContext"
          >
            <el-option v-for="c in store.contexts" :key="c.orgId" :value="c.orgId"
              :label="`${c.orgTypeName || c.orgType} / ${c.orgName}`" />
          </el-select>
          <a
            v-if="$route.name !== 'home'"
            class="portal-link" aria-label="项目门户"
            :href="portalUrl"
            target="_blank"
            rel="noopener noreferrer"
            title="打开项目门户"
          >
            <el-icon><House /></el-icon>
            <span>项目门户</span>
          </a>
          <el-dropdown @command="onCommand">
            <span :aria-label="store.nickname" class="user">
              <el-avatar :size="30" class="avatar">{{ store.nickname.charAt(0) }}</el-avatar>
              <span class="uname">{{ store.nickname }}</span>

              <el-icon><ArrowDown /></el-icon>
            </span>
            <template #dropdown>
              <el-dropdown-menu>
                <el-dropdown-item v-if="store.isAdmin" disabled>超级管理员 · 全组织权限</el-dropdown-item>
                <el-dropdown-item command="home">工作台</el-dropdown-item>
                <el-dropdown-item command="logout" divided>退出登录</el-dropdown-item>
              </el-dropdown-menu>
            </template>
          </el-dropdown>
        </div>
      </el-header>

      <el-main class="main" ref="main">
        <router-view v-slot="{ Component }">
          <transition name="fade" mode="out-in">
            <component :is="Component" :key="`${$route.path}:${store.contextRevision}`" />
          </transition>
        </router-view>
      </el-main>
    </el-container>
  </el-container>
  <el-dialog v-model="searchOpen" title="搜索功能" width="min(510px, 92vw)" @opened="searchInput?.focus()" @closed="keyword = ''">
    <el-input v-model="keyword" ref="searchInput" clearable size="large" placeholder="输入功能名称，回车打开首项" prefix-icon="Search" @keydown.enter.prevent="openFirst" />
    <nav class="search-results">
      <router-link v-for="entry in results" :key="entry.name + entry.path + (entry.query?.tab || '')" :to="{path:entry.path, query:entry.query}" @click="searchOpen = false">
        {{ entry.name }}<el-icon><Right /></el-icon>
      </router-link>
      <p v-if="!results.length">未找到匹配的功能</p>
    </nav>
  </el-dialog>
</template>

<script setup>
import { computed, watch, onBeforeUnmount, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessageBox } from 'element-plus'

import { useUserStore } from '../store/user'
import { logout as logoutApi } from '../api/auth'
import { resolvePortalUrl } from '../utils/portal'
import { menuLinks, shortcuts } from './navigation'
import MenuItem from './MenuItem.vue'

const router = useRouter()
const store = useUserStore()
const narrow = ref(window.innerWidth < 830)
const drawer = ref(false)
const main = ref(null)
watch(() => router.currentRoute.value.path, () => main.value?.$el?.scrollTo(0, 0))
const collapse = ref(false)
const searchOpen = ref(false)
const searchInput = ref()
const keyword = ref('')
const shortcut = /Mac/.test(navigator.platform) ? '⌘ K' : 'Ctrl K'
const links = computed(() => menuLinks(store.routers))
const pins = computed(() => {
  const items = shortcuts.filter(item => links.value.some(link => item.path === link.path))
  if (store.hasPerm('ai:model:list')) items.unshift({path:'/ai/workshop',name:'算法工坊',icon:'Grid'})
  if (links.value.some(link => link.path === '/ai/training')) {
    items.push({path:'/ai/training',query:{tab:'guide'},name:'训练向导',icon:'Guide'})
  }
  return items
})
const results = computed(() => {
  const list = [...pins.value, ...links.value]
  if (showScenarioFallback.value) list.push({ name: '生产模型场景', path: '/ai/scenarios' })
  return list.filter(item => item.name.toLowerCase().includes(keyword.value.trim().toLowerCase()))
})
function openFirst(event) {
  if (event.isComposing || !results.value.length) return
  const { path, query } = results.value[0]
  searchOpen.value = false
  router.push({ path, query })
}
function onShortcut(event) {
  if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 'k') {
    event.preventDefault()
    drawer.value = false
    searchOpen.value = true
  }
}
watch(() => router.currentRoute.value.fullPath, () => { drawer.value = false })
onMounted(() => window.addEventListener('keydown', onShortcut))
onBeforeUnmount(() => window.removeEventListener('keydown', onShortcut))

// ---------------- 侧边栏宽度可拖拽调整（记忆到本地）
const ASIDE_DEFAULT = 220
const ASIDE_MIN = 180
const ASIDE_MAX = 420
const ASIDE_COLLAPSED = 64
const ASIDE_WIDTH_KEY = 'layout-aside-width'

/** 最大宽度不超过视口的 45%，避免窄屏下把内容区挤没 */
const maxAsideWidth = () => Math.max(ASIDE_MIN, Math.min(ASIDE_MAX, Math.floor(window.innerWidth * 0.45)))
const clampAside = (w) => Math.round(Math.max(ASIDE_MIN, Math.min(maxAsideWidth(), Number(w) || ASIDE_DEFAULT)))

const readSavedWidth = () => {
  try {
    const n = Number(localStorage.getItem(ASIDE_WIDTH_KEY))
    return n > 0 ? clampAside(n) : ASIDE_DEFAULT
  } catch {
    return ASIDE_DEFAULT
  }
}
const saveWidth = (w) => {
  try { localStorage.setItem(ASIDE_WIDTH_KEY, String(w)) } catch { /* 本地存储不可用时忽略 */ }
}

const asideWidth = ref(readSavedWidth())
const resizing = ref(false)
let dragStartX = 0
let dragStartWidth = 0

const onResizeMove = (e) => {
  asideWidth.value = clampAside(dragStartWidth + (e.clientX - dragStartX))
}
const stopResize = () => {
  if (!resizing.value) return
  resizing.value = false
  window.removeEventListener('pointermove', onResizeMove)
  window.removeEventListener('pointerup', stopResize)
  window.removeEventListener('pointercancel', stopResize)
  document.body.classList.remove('aside-resizing-global')
  saveWidth(asideWidth.value)
}
const onResizeStart = (e) => {
  if (e.button != null && e.button !== 0) return
  e.preventDefault()
  dragStartX = e.clientX
  dragStartWidth = asideWidth.value
  resizing.value = true
  // 拖拽期间禁用文本选中与 iframe/视频抢事件，并固定 ew-resize 光标
  document.body.classList.add('aside-resizing-global')
  window.addEventListener('pointermove', onResizeMove)
  window.addEventListener('pointerup', stopResize)
  window.addEventListener('pointercancel', stopResize)
}
const resetAsideWidth = () => {
  asideWidth.value = ASIDE_DEFAULT
  saveWidth(ASIDE_DEFAULT)
}
const onResizerKeydown = (e) => {
  const step = e.shiftKey ? 40 : 10
  if (e.key === 'ArrowLeft') {
    asideWidth.value = clampAside(asideWidth.value - step)
  } else if (e.key === 'ArrowRight') {
    asideWidth.value = clampAside(asideWidth.value + step)
  } else if (e.key === 'Home') {
    asideWidth.value = ASIDE_MIN
  } else if (e.key === 'End') {
    asideWidth.value = maxAsideWidth()
  } else if (e.key === 'Enter') {
    resetAsideWidth()
    return
  } else {
    return
  }
  e.preventDefault()
  saveWidth(asideWidth.value)
}
const onWindowResize = () => {
  narrow.value = window.innerWidth < 830
  if (!narrow.value) drawer.value = false
  else collapse.value = false
  const next = clampAside(asideWidth.value)
  if (next !== asideWidth.value) asideWidth.value = next
}
onMounted(() => window.addEventListener('resize', onWindowResize))
onBeforeUnmount(() => {
  window.removeEventListener('resize', onWindowResize)
  stopResize()
})
const switchingContext = ref(false)
const switchWorkContext = async (orgId) => {
  switchingContext.value = true
  try {
    await store.switchContext(orgId)
    await router.push('/index')
  } finally {
    switchingContext.value = false
  }
}
const portalUrl = computed(() => resolvePortalUrl())

const menuContainsPath = (items, wantedPath, basePath = '') => (items || []).some((item) => {
  const path = item.path || ''
  const fullPath = path.startsWith('/') ? path : `${basePath}/${path}`.replace(/\/+/g, '/')
  return fullPath === wantedPath || menuContainsPath(item.children, wantedPath, fullPath)
})

const showScenarioFallback = computed(() => (
  store.hasPerm('ai:model:list') && !menuContainsPath(store.routers, '/ai/scenarios')
))

const onCommand = async (cmd) => {
  if (cmd === 'home') {
    router.push('/index')
  } else if (cmd === 'logout') {
    await ElMessageBox.confirm('确定退出登录？', '提示', { type: 'warning' })
    try { await logoutApi() } catch (e) { /* ignore */ }
    store.logout()
    router.push('/login')
  }
}
</script>

<style>
/* 拖拽侧边栏期间：全局固定光标、禁止选中文本、避免 iframe/视频吞掉 pointer 事件 */
body.aside-resizing-global {
  cursor: ew-resize !important;
  user-select: none !important;
}
body.aside-resizing-global iframe,
body.aside-resizing-global video,
body.aside-resizing-global canvas {
  pointer-events: none !important;
}
</style>

<style scoped>
.layout {
  height: 100dvh;
}
.aside {
  position: relative;
  background: #091d33;
  border-right: 1px solid rgba(120, 170, 255, 0.12);
  overflow: hidden;
  transition: width 0.28s ease;
  height: 100dvh;
  display: flex;
  flex-direction: column;
}
/* 拖拽中关闭宽度过渡，跟手无延迟 */
.aside.aside-resizing {
  transition: none;
}
.aside-resizer {
  position: absolute;
  top: 0;
  right: 0;
  bottom: 0;
  width: 6px;
  cursor: ew-resize;
  z-index: 10;
  touch-action: none;
  background: transparent;
  transition: background 0.15s;
}
.aside-resizer::after {
  content: '';
  position: absolute;
  top: 50%;
  right: 1px;
  width: 3px;
  height: 36px;
  margin-top: -18px;
  border-radius: 2px;
  background: rgba(120, 170, 255, 0);
  transition: background 0.15s;
}
.aside-resizer:hover,
.aside-resizer:focus-visible,
.aside-resizer.active {
  background: rgba(64, 158, 255, 0.35);
  outline: none;
}
.aside-resizer:hover::after,
.aside-resizer:focus-visible::after,
.aside-resizer.active::after {
  background: rgba(190, 215, 255, 0.85);
}
.logo {
  height: 64px;
  flex-shrink: 0;
  display: flex;
  align-items: center;
  gap: 12px;
  padding: 0 18px;
  border-bottom: 1px solid rgba(120, 170, 255, 0.12);
}
.logo-icon {
  width: 34px;
  height: 34px;
  display: block;
}
.logo-lockup {
  width: 175px;
  max-width: 100%;
  height: auto;
  display: block;
}
.logo-collapsed {
  padding: 0 15px;
}
.side-menu {
  border-right: none;
  flex: 1;
  overflow-y: auto;
  overflow-x: hidden;
}
/* 菜单滚动条：暗色细滚动条，不占布局 */
.side-menu::-webkit-scrollbar {
  width: 6px;
}
.side-menu::-webkit-scrollbar-thumb {
  background: rgba(120, 170, 255, 0.25);
  border-radius: 3px;
}
.side-menu::-webkit-scrollbar-thumb:hover {
  background: rgba(120, 170, 255, 0.45);
}
.side-menu::-webkit-scrollbar-track {
  background: transparent;
}
.pinned { padding: 12px 9px; border-bottom: 1px solid #ffffff1c; }
.pinned a,.search-results a,.finder,.collapse-btn,.user,.header,.header-left,.header-right,.portal-link {
  display:flex; align-items:center; gap:10px; text-decoration:none;
}
.pinned a { height:40px; padding:0 13px; color:#d2e0f0; font-size:14px; border-radius:6px; }
.pinned a.current { background:#184660; color:white }
.pinned .el-icon { color:#62dacc; font-size:17px }
.side-menu { padding-top:12px; --el-menu-item-height:46px; --el-menu-sub-item-height:42px; --el-menu-hover-bg-color:#183651 }
.side-menu :deep(.el-menu-item.is-active) { background:#153e5c; color:white; box-shadow:inset 3px 0 #48e5d6 }
.side-menu :deep(.el-sub-menu.is-opened > .el-menu) { background:#05162a }
.pinned a:hover,.side-menu :deep(.el-menu-item:hover),.side-menu :deep(.el-sub-menu__title:hover){ background:#173753; color:#fff }
.header { height:64px; background:white; border-bottom:1px solid #dae3ee; justify-content:space-between; padding:0 24px; }
.header-left,.header-right { gap:16px; }
.header-left { min-width:0; }
.el-breadcrumb { white-space:nowrap; display:flex; min-width:0; }
.el-breadcrumb :deep(.el-breadcrumb__item:last-child) { overflow:hidden; text-overflow:ellipsis; line-height:1.3; }
.collapse-btn,.finder { color:#536980; background:none; border:none; padding:0; font-size:19px; cursor:pointer; }
.finder { background:#f2f6fa; padding:0 9px; height:34px; font-size:13px; border-radius:7px; }
.finder .el-icon { font-size:16px }
.finder kbd { font:12px system-ui; background:white; border:1px solid #dae3ee; padding:1px 5px; border-radius:4px; margin-left:32px; }
.context-field { width:165px }
.context-field :deep(.el-select__placeholder) { color:#50677e; }
.portal-link { color:#405b78; font-size:14px; white-space:nowrap }
.user { color:#233957; cursor:pointer; white-space:nowrap }
.avatar { background:#1655bf; color:#fff }
.search-results { max-height:50vh; overflow:auto; padding:8px 0; }
.search-results a { padding:11px; color:#203852; justify-content:space-between }
.search-results a:hover,.search-results a:focus-visible { background:#eaf4ff }
.main { background:#f1f5f9; padding:20px 24px; }
.scrim { position:fixed; inset:0; background:#03142e80; z-index:1000; border:none; }
@media(max-width:1120px) {
 .header { padding:0 14px; }
 .header-left,.header-right { gap:10px; }
 .finder kbd,.uname,.portal-link span { display:none }
 .context-field { width:134px }
}
@media(max-width:829px) {
 .aside { display:none; }
 .aside.drawer-open { display:flex; position:fixed; left:0; top:0; z-index:1001; width:min(80vw,260px)!important }
 .aside-resizer,.finder span,.user .el-icon { display:none }
 .finder { padding:6px; background:none }
 .main { padding:12px; }
 .header { height:56px; }
 .header-left { overflow:hidden; }
 .context-field { width:112px }
}
@media(max-width:600px) {
 .el-breadcrumb :deep(.el-breadcrumb__item:not(:last-child)){ display:none }
 .header-right { gap:7px }
 .context-field { width:120px }
}
@media(max-height:520px) { .pinned { display:none } }
@media(prefers-reduced-motion:reduce) { .aside { transition:none } }
</style>
