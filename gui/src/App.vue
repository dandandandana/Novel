<script setup>
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { BookOpen, Command, LibraryBig, Search, Settings2, Wifi, WifiOff } from 'lucide-vue-next'
import CommandPalette from './components/CommandPalette.vue'
import { api } from './lib/api'

const router = useRouter()
const route = useRoute()
const paletteOpen = ref(false)
const online = ref(null)

const isWorkspace = computed(() => route.name === 'workspace')

async function checkHealth() {
  try {
    await api.health()
    online.value = true
  } catch {
    online.value = false
  }
}

function onKeydown(event) {
  if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === 'k') {
    event.preventDefault()
    paletteOpen.value = !paletteOpen.value
  }
  if (event.key === '/' && !['INPUT', 'TEXTAREA'].includes(document.activeElement?.tagName)) {
    event.preventDefault()
    paletteOpen.value = true
  }
}

onMounted(() => {
  checkHealth()
  window.addEventListener('keydown', onKeydown)
})
onBeforeUnmount(() => window.removeEventListener('keydown', onKeydown))
</script>

<template>
  <div class="app-shell" :class="{ 'workspace-shell': isWorkspace }">
    <header class="topbar">
      <button class="brand" aria-label="返回书架" @click="router.push('/')">
        <span class="brand-mark"><BookOpen :size="19" /></span>
        <span class="brand-name">叙事台</span>
        <span class="brand-edition">NOVEL / 01</span>
      </button>

      <nav class="topnav" aria-label="主导航">
        <RouterLink to="/" class="nav-link"><LibraryBig :size="16" />书架</RouterLink>
        <button class="nav-link command-trigger" @click="paletteOpen = true">
          <Search :size="16" />快速前往
          <kbd>⌘ K</kbd>
        </button>
      </nav>

      <div class="top-actions">
        <span class="connection" :class="{ offline: online === false }">
          <Wifi v-if="online" :size="14" />
          <WifiOff v-else :size="14" />
          {{ online === false ? '未连接' : '本地同步' }}
        </span>
        <button class="icon-button" aria-label="偏好设置" title="偏好设置（即将推出）"><Settings2 :size="18" /></button>
      </div>
    </header>

    <main class="main-surface">
      <RouterView v-slot="{ Component }">
        <Transition name="page" mode="out-in">
          <component :is="Component" />
        </Transition>
      </RouterView>
    </main>

    <button class="floating-command" aria-label="打开命令面板" @click="paletteOpen = true">
      <Command :size="17" />
      <span>快速前往</span>
      <kbd>⌘K</kbd>
    </button>

    <CommandPalette :open="paletteOpen" @close="paletteOpen = false" />
  </div>
</template>

