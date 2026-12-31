<template>
  <el-container class="layout">
    <button v-if="drawer" class="scrim" aria-label="收起导航" @click="drawer = false"></button>
    <el-aside
      :width="collapse ? `${ASIDE_COLLAPSED}px` : `${asideWidth}px`"
      class="aside"
      :class="{ 'aside-resizing': resizing, 'drawer-open': drawer }"
    >
      <router-link class="logo" :class="{ 'logo-collapsed': collapse }" to="/index" :aria-label="platformName"
        :title="collapse ? platformName : undefined">
        <svg width="27" height="28" viewBox="0 0 30 30" aria-hidden="true">
          <path fill="#1765df" d="M15 0 30 8 15 16 0 8Z"/>
          <path fill="#079b94" d="m0 15 5-2.7 10 5.4 10-5.4 5 2.7-15 8Z"/>
          <path fill="#1765df" d="m0 22 5-2.7 10 5.4 10-5.4 5 2.7-15 8Z"/>
        </svg>
        <span v-if="!collapse">{{ platformName }}</span>
      </router-link>
      <el-menu
        :key="collapse ? 'icons' : 'expanded'"
        ref="sideMenu"
        aria-label="主导航"
        @select="drawer = false"
        popper-class="nav-popup"
        :default-active="currentKey"
        :collapse="collapse"
        :default-openeds="!collapse && currentEntry?.parent ? currentEntry.parents : []"
        :show-timeout="0"
        :hide-timeout="120"
        unique-opened
        router
        background-color="transparent"
        text-color="#38536d"
        active-text-color="#104da7"
        class="side-menu"
      >
        <template v-for="(section, index) in sections" :key="section.name">
          <li v-if="index" class="section-label" role="presentation">
            <span v-if="!collapse">{{ section.name }}</span>
          </li>
          <MenuItem v-for="item in section.items" :key="item.key || activeMenuKey(item)" :item="item"
            :class="{ frequent: index === 0 }" />
        </template>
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
          <button ref="toggleButton" class="collapse-btn" aria-label="切换导航"
            :aria-expanded="narrow ? drawer : !collapse" @click="narrow ? drawer = true : collapse = !collapse">
            <el-icon><Expand v-if="collapse || narrow" /><Fold v-else /></el-icon>
          </button>
          <el-breadcrumb separator="/">
            <el-breadcrumb-item :to="{ path: '/index' }">{{ store.customerWorkspace ? '首页' : '工作台' }}</el-breadcrumb-item>
            <el-breadcrumb-item v-if="$route.name !== 'home'">{{ pageTitle }}</el-breadcrumb-item>
          </el-breadcrumb>
        </div>
        <ProjectSwitcher v-if="store.customerWorkspace && !switchingContext && store.contextOrgId"
          :key="store.contextRevision" @reload="projectEpoch++" />
        <div class="header-right">
          <button type="button" class="collapse-btn" :title="themeLabel" :aria-label="themeLabel" @click="toggle">
            <el-icon><Sunny v-if="isDark"/><Moon v-else/></el-icon>
          </button>
          <button type="button" class="finder" aria-label="搜索功能" @click="searchOpen = true">
            <el-icon><Search /></el-icon><span>搜索功能</span><kbd>{{ shortcut }}</kbd>
          </button>
          <el-button v-if="store.isAdmin && store.contextOrgId" link type="primary" @click="switchWorkContext(null)">返回平台管理</el-button>
          <span v-if="store.customer">{{store.contexts[0]?.orgName}} · {{store.customer.manager?'企业管理员':'普通成员'}}</span>
          <el-select
            v-if="store.contexts.length && !store.customer"
            :model-value="store.contextOrgId"
            :placeholder="store.isAdmin ? '平台管理' : '请选择工作身份'"
            class="context-field" :disabled="switchingContext" aria-label="工作组织"
            :loading="switchingContext"
            @change="switchWorkContext"
          >
            <el-option v-for="c in store.contexts" :key="c.orgId" :value="c.orgId"
              :label="(store.isAdmin?'管理 · ':'')+c.orgName" />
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
                <el-dropdown-item v-if="store.isAdmin" disabled>{{store.contextOrgId?'超级管理员 · 当前企业':'超级管理员 · 平台管理'}}</el-dropdown-item>
                <el-dropdown-item command="home">{{ store.customerWorkspace ? '首页' : '工作台' }}</el-dropdown-item>
                <el-dropdown-item command="workbuddy" :disabled="downloading">
                  {{ downloading ? '正在下载…' : '下载 WorkBuddy Skill v' + skillVersion }}
                </el-dropdown-item>
                <el-dropdown-item command="logout" divided>退出登录</el-dropdown-item>
              </el-dropdown-menu>
            </template>
          </el-dropdown>
        </div>
      </el-header>

      <el-main class="main" ref="main">
        <router-view v-if="!switchingContext" v-slot="{ Component }">
          <transition name="fade" mode="out-in">
            <component :is="Component" :key="`${$route.path}:${store.contextRevision}:${projectEpoch}:${$route.name === 'aiTraining' ? $route.query.project || '' : ''}`" />
          </transition>
        </router-view>
      </el-main>
    </el-container>
  </el-container>
  <el-dialog v-model="searchOpen" title="搜索功能" width="min(510px, 92vw)" @opened="searchInput?.focus()" @closed="keyword = ''">
    <el-input v-model="keyword" ref="searchInput" clearable size="large" placeholder="输入功能名称，回车打开首项" prefix-icon="Search" @keydown.enter.prevent="openFirst" />
    <nav class="search-results">
      <router-link v-for="entry in results" :key="entry.name + entry.path + (entry.query?.tab || '')" :to="{path:entry.path, query:entry.query}" @click="searchOpen = false">
        <span>{{ entry.name }}</span><small>{{ entry.group }}</small><el-icon><Right /></el-icon>
      </router-link>
      <p v-if="!results.length">未找到匹配的功能</p>
    </nav>
  </el-dialog>
</template>

<script setup>
import { computed, nextTick, watch, onBeforeUnmount, onMounted, ref, provide } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessageBox } from 'element-plus'

import { useUserStore } from '../store/user'
import { logout as logoutApi } from '../api/auth'
import { downloadSkill, downloading, skillVersion } from '../utils/workbuddyDownload'
import { resolvePortalUrl } from '../utils/portal'
import { activeMenuKey, buildNavigation, navigationEntries, searchNavigation } from './navigation'
import MenuItem from './MenuItem.vue'
import ProjectSwitcher from './ProjectSwitcher.vue'
import { platformName } from '../../../shared/platformBrand'

import { useLoginTheme } from '../composables/useLoginTheme'
const { isDark, label: themeLabel, toggle } = useLoginTheme()
const router = useRouter()
const store = useUserStore()
const projectEpoch = ref(0)
const homeProjects = ref([])
provide('customerHomeProjects', homeProjects)
watch(() => store.contextRevision, () => { homeProjects.value = [] })
const narrow = ref(window.innerWidth < 830)
const drawer = ref(false)
const toggleButton = ref(null)
const sideMenu = ref(null)
watch(drawer, open => {
  if (open) {
    const menu = sideMenu.value?.$el
    const active = menu?.querySelector('.el-menu-item.is-active, .el-sub-menu.is-active')
    ;(active || menu?.querySelector('.el-menu-item'))?.focus({ preventScroll: true })
  } else if (narrow.value) {
    toggleButton.value?.focus({ preventScroll: true })
  }
}, { flush: 'post' })
const main = ref(null)
watch(() => router.currentRoute.value.path, () => main.value?.$el?.scrollTo(0, 0))
const collapse = ref(false)
const searchOpen = ref(false)
const searchInput = ref()
const keyword = ref('')
const shortcut = /Mac/.test(navigator.platform) ? '⌘ K' : 'Ctrl K'
import {customerLinks} from './customerLinks'
const sections=computed(()=>{
  if(store.customer)return [{name:'企业工作台',items:customerLinks(store.customer)}]
  const groups=standard.value
  if(!store.isAdmin||!groups.length)return groups
  const first=groups[0]
  const target=store.contextOrgId?{path:'/enterprise',name:'企业管理'}:{path:'/customers',name:'客户管理'}
  const items=first.items.filter(x=>x.path!=='/ai/contracts')
  items.splice(1,0,{...target,icon:'OfficeBuilding'})
  return [{...first,items},...groups.slice(1)]
})
const standard = computed(() => buildNavigation(store.routers, store.hasPerm('ai:model:list'), store.hasPerm('ai:pipeline:query') && store.hasPerm('ai:pipeline:list'), store.hasPerm('ai:edge:list'), store.hasPerm('ai:resource:list'), store.customerWorkspace, {sop:store.isAdmin||store.hasPerm('ai:edge:list'),quality:['ai:edge:deliver','ai:training:query','ai:pipeline:query'].some(p=>store.hasPerm(p)),events:store.hasPerm('ai:edge:operate'),contracts:store.hasPerm('ai:contracts:read')}))
const entries = computed(() => navigationEntries(sections.value))
const currentKey = computed(() => activeMenuKey(router.currentRoute.value))
const currentEntry = computed(() => entries.value.find(item => activeMenuKey(item) === currentKey.value))
const pageTitle = computed(() => {
  const { path, query, meta } = router.currentRoute.value
  if (path !== '/ai/training') return store.customerWorkspace ? currentEntry.value?.name || meta.title : meta.title
  return query.tab === 'formats' ? '格式说明' : currentEntry.value?.name || meta.title
})
const results = computed(() => searchNavigation(entries.value, keyword.value))

// Also reveal the right group when arriving from search, a deep link or browser history.
watch([currentEntry, collapse, drawer, sideMenu], async ([entry, folded, mobileOpen, menu]) => {
  if (!menu || (narrow.value && !mobileOpen)) return
  if (!folded) for (const parent of entry?.parents || []) menu.open(parent)
  await nextTick()
  const active = menu.$el?.querySelector('.el-menu-item.is-active, .el-sub-menu.is-active > .el-sub-menu__title')
  active?.scrollIntoView({ block: 'nearest' })
}, { flush: 'post' })

function openFirst(event) {
  if (event.isComposing || !results.value.length) return
  const { path, query } = results.value[0]
  searchOpen.value = false
  router.push({ path, query })
}
function onShortcut(event) {
  if (event.key === 'Escape' && drawer.value) drawer.value = false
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
const ASIDE_DEFAULT = 224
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
  if(!await ElMessageBox.confirm('切换管理范围将离开当前页面，未保存的内容会丢失。','切换管理范围').then(()=>true,()=>false))return
  switchingContext.value = true
  try {
    await store.switchContext(orgId)
    await router.replace('/index')
  } catch {
    store.logout()
    await router.replace('/login')
  } finally {
    switchingContext.value = false
  }
}
const portalUrl = computed(() => resolvePortalUrl())

const onCommand = async (cmd) => {
  if (cmd === 'home') {
    router.push('/index')
  } else if (cmd === 'workbuddy') {
    await downloadSkill()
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
.nav-popup .el-menu--popup { max-height: min(75dvh, 480px); overflow-y: auto; }
</style>

<style scoped>
.layout .logo { gap:10px; letter-spacing:-.3px; }
.layout .logo svg { flex:none; }
.layout .side-menu { --row-height:42px; padding-top:16px }
@container (max-width:207px) { .layout .logo { font-size:14px; gap:6px; padding-inline:10px; } }

.layout {
  height: 100dvh;
}
.aside {
  position: relative;
  container-type: inline-size;
  background: #fff;
  border-right: 1px solid #dbe4ee;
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
  padding: 0 16px;
  border-bottom: 1px solid #dbe4ee;
  color: #172e48;
  text-decoration: none;
  font-size: 17px;
  font-weight: 700;
  white-space: nowrap;
}
.logo:hover { color: #145ed8; }
.logo:focus-visible { outline-offset: -4px; }
.logo-collapsed {
  justify-content: center;
  padding: 0;
  font-size: 14px;
}
.side-menu {
  border-right: none;
  flex: 1;
  overflow-y: auto;
  overflow-x: hidden;
}
/* 菜单滚动条不占布局 */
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
.search-results a,.finder,.collapse-btn,.user,.header,.header-left,.header-right,.portal-link {
  display:flex; align-items:center; gap:10px; text-decoration:none;
}
.side-menu {
  --row-height: clamp(33px, 4.32dvh, 42px);
  --el-menu-item-height: var(--row-height);
  --el-menu-sub-item-height: var(--row-height);
  --el-menu-hover-bg-color: #edf5ff;
  --el-menu-base-level-padding: 13px;
  --el-menu-level-padding: 12px;
  padding: 7px 9px 6px;
  min-height: 0;
  scroll-padding-block: 8px;
  overscroll-behavior: contain;
}
.section-label {
  height: clamp(26px, 3.6dvh, 40px);
  display:flex;
  align-items:center;
  padding: 3px 13px 0;
  gap: 10px;
  font-size: 12px;
  font-weight: 500;
  color: #526c87;
}
.section-label::after { content: ''; flex: 1; height: 1px; background: #dfe8f2; }
.side-menu :deep(:is(.el-menu-item, .el-sub-menu__title)) {
  border-radius: 7px;
  font-weight: 500;
  min-width: 0;
}
.side-menu :deep(.el-icon:not(.el-sub-menu__icon-arrow)) { width: 19px; margin-right: 11px; font-size: 17px; }
.side-menu :deep(.frequent .el-icon) { color: #0d7080; }
.side-menu :deep(.el-sub-menu__icon-arrow) { right: 13px; color: #627a94; }
.side-menu :deep(.el-menu-item.is-active) { background: #e4efff; font-weight: 600; }
.side-menu :deep(.is-active > .el-sub-menu__title),
.side-menu :deep(.is-opened > .el-sub-menu__title),
.side-menu :deep(.el-menu-item.is-active .el-icon) { color: #104da7; }
.side-menu :deep(.el-sub-menu > .el-menu) { background:#f6f9fd; border-radius: 7px; }
.side-menu :deep(.el-sub-menu .el-menu-item) { font-size: 13px; font-weight: 400; padding-right: 8px; }
.side-menu :deep(.el-sub-menu .el-menu-item .el-icon) { font-size: 15px; margin-right: 8px; }
.side-menu :deep(:is(.el-menu-item, .el-sub-menu__title):hover) { background: #edf5ff; color: #104da7; }
.side-menu :deep(:is(.el-menu-item, .el-sub-menu__title):focus-visible) { outline: 2px solid #145ed8; outline-offset: -2px; }
.side-menu.el-menu--collapse { width: 100%; }
.side-menu.el-menu--collapse .section-label { padding: 0 6px; height: 16px; }
.side-menu.el-menu--collapse :deep(.el-icon) { margin: 0; }
.side-menu.el-menu--collapse :deep(:is(.el-sub-menu__title, .el-menu-tooltip__trigger)) { justify-content: center; padding: 0; }
@container (min-width: 150px) and (max-width: 205px) {
  .side-menu {
    --el-menu-base-level-padding: 9px;
    --el-menu-level-padding: 5px;
    padding-inline: 6px;
  }
  .side-menu :deep(.el-sub-menu__title) { padding-right: 28px; }
  .side-menu :deep(.el-sub-menu__icon-arrow) { right: 9px; }
  .side-menu :deep(.el-icon:not(.el-sub-menu__icon-arrow)) { margin-right: 7px; }
}
.search-results small { margin-left: auto; color: #546980; flex-shrink: 0; }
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
@media(max-width:920px) {
 .header:has(.work-project) { flex-wrap:wrap; height:auto; min-height:94px; row-gap:6px; padding-block:8px }
 .header .work-project { order:3; width:100%; margin:0 }
}
@media(max-width:829px), (pointer:coarse) { .side-menu { --row-height: 46px; } }
@media(prefers-reduced-motion:reduce) { .aside { transition:none } }
</style>
