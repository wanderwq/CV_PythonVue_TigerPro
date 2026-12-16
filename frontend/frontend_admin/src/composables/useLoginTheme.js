import { computed, ref, watch } from 'vue'

const STORAGE_KEY = 'platform-login-theme'

/** @type {import('vue').Ref<'dark' | 'light'>} */
const theme = ref(readStored() || 'light')

function readStored() {
  try {
    const v = localStorage.getItem(STORAGE_KEY)
    if (v === 'light' || v === 'dark') return v
  } catch {
    /* ignore */
  }
  return null
}

export function useLoginTheme() {
  const isDark = computed(() => theme.value === 'dark')
  const isLight = computed(() => theme.value === 'light')
  const label = computed(() => (isDark.value ? '切换到亮色' : '切换到暗色'))

  function setTheme(next) {
    theme.value = next === 'light' ? 'light' : 'dark'
  }

  function toggle() {
    setTheme(isDark.value ? 'light' : 'dark')
  }

  watch(
    theme,
    (v) => {
      try {
        localStorage.setItem(STORAGE_KEY, v)
      } catch {
        /* ignore */
      }
    },
    { flush: 'post' }
  )

  return { theme, isDark, isLight, label, setTheme, toggle }
}
