<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import {
  BookOpenText,
  CheckCircle2,
  DatabaseZap,
  FileInput,
  LibraryBig,
  PenLine,
  Settings2,
  Wrench,
} from 'lucide-vue-next'
import AppearancePanel from './AppearancePanel.vue'
import { useGuiCompositionRoot } from '../compositionRoot'
import { useAppearanceController } from '../preferences/appearance'

const route = useRoute()
const root = useGuiCompositionRoot()
const appearance = useAppearanceController()
const settingsOpen = ref(false)
const mainElement = ref<HTMLElement | null>(null)
const projectName = ref('')
const timelineName = ref('')
let contextRequest = 0

const param = (name: string) => {
  const value = route.params[name]
  return Array.isArray(value) ? value[0] : value ? String(value) : ''
}
const storyId = computed(() => param('storyId'))
const timelineId = computed(() => param('timelineId'))
const hasProjectScope = computed(() => Boolean(storyId.value && timelineId.value))
const screenTitle = computed(() => String(route.meta.screenTitle || 'Novel GUI'))
const developerAllowed = computed(() => appearance.preference.value.developerUiVisible && root.authority.developerCapabilityEnabled.value)
const developerRouteBlocked = computed(() => route.name === 'developer' && !developerAllowed.value)

const primaryNavigation = computed(() => {
  if (!hasProjectScope.value) return []
  const params = { storyId: storyId.value, timelineId: timelineId.value }
  const items = [
    { name: 'write', label: '写作', icon: PenLine, to: { name: 'write', params } },
    { name: 'library', label: '资料库', icon: LibraryBig, to: { name: 'library', params } },
    { name: 'import', label: '添加资料', icon: FileInput, to: { name: 'import', params } },
  ]
  if (developerAllowed.value) items.push({ name: 'developer', label: '开发者', icon: Wrench, to: { name: 'developer', params } })
  return items
})

async function probeDeveloperCapability(requestId = contextRequest) {
  if (!appearance.preference.value.developerUiVisible) {
    root.authority.setDeveloperCapability(false)
    return
  }
  try {
    const capability = await root.developer.getCapability()
    if (requestId === contextRequest) root.authority.setDeveloperCapability(capability.developer_capability_enabled)
  } catch {
    if (requestId === contextRequest) root.authority.setDeveloperCapability(false)
  }
}

async function loadContext() {
  const requestId = ++contextRequest
  projectName.value = ''
  timelineName.value = ''
  if (!storyId.value) return
  await probeDeveloperCapability(requestId)
  if (timelineId.value) root.scopeSession.bind({ storyId: storyId.value, timelineId: timelineId.value })
  else root.scopeSession.clear()
  try {
    const home = await root.project.getProjectHome(storyId.value)
    if (requestId !== contextRequest) return
    const story = home.story as Record<string, unknown>
    projectName.value = String(story.title || story.name || '当前作品')
    const timeline = home.timelines.find((item) => String(item.timeline_id) === timelineId.value)
    timelineName.value = String(timeline?.name || timeline?.title || '当前时间线')
  } catch {
    if (requestId !== contextRequest) return
    projectName.value = '当前作品'
    timelineName.value = timelineId.value ? '当前时间线' : ''
  }
}

function onGlobalKeydown(event: KeyboardEvent) {
  if ((event.metaKey || event.ctrlKey) && event.key === ',') {
    event.preventDefault()
    settingsOpen.value = true
  }
}

watch(() => [storyId.value, timelineId.value], loadContext, { immediate: true })
watch(() => appearance.preference.value.developerUiVisible, () => probeDeveloperCapability())
watch(() => route.fullPath, async () => {
  await nextTick()
  mainElement.value?.focus({ preventScroll: true })
})
onMounted(() => window.addEventListener('keydown', onGlobalKeydown))
onBeforeUnmount(() => window.removeEventListener('keydown', onGlobalKeydown))
</script>

<template>
  <div class="formal-app-shell" :class="{ 'formal-app-shell--scoped': hasProjectScope }">
    <a class="skip-link" href="#main-content">跳到主要内容</a>

    <header class="shell-topbar">
      <RouterLink class="shell-brand" to="/books" aria-label="返回书架">
        <span class="shell-brand__mark"><BookOpenText :size="19" aria-hidden="true" /></span>
        <span><strong>Novel</strong><small>WRITING WORKSPACE</small></span>
      </RouterLink>

      <div class="shell-context" aria-label="当前作品上下文">
        <template v-if="storyId">
          <RouterLink :to="{ name: 'project-home', params: { storyId } }">{{ projectName || '正在读取作品' }}</RouterLink>
          <span aria-hidden="true">/</span>
          <template v-if="timelineId">
            <strong>{{ timelineName || '正在读取时间线' }}</strong>
            <span aria-hidden="true">/</span>
          </template>
        </template>
        <span class="shell-location">{{ screenTitle }}</span>
      </div>

      <div class="shell-topbar__actions">
        <span class="shell-session-status"><CheckCircle2 :size="15" aria-hidden="true" />本地会话</span>
        <button class="shell-icon-button" type="button" aria-label="打开外观设置" title="外观设置（Ctrl+,）" @click="settingsOpen = true">
          <Settings2 :size="18" aria-hidden="true" />
        </button>
      </div>
    </header>

    <div class="shell-body">
      <aside v-if="hasProjectScope" class="shell-navigation">
        <nav aria-label="产品主导航">
          <RouterLink
            v-for="item in primaryNavigation"
            :key="item.name"
            :to="item.to"
            class="shell-nav-link"
          >
            <component :is="item.icon" :size="18" aria-hidden="true" />
            <span>{{ item.label }}</span>
          </RouterLink>
        </nav>
        <div class="shell-navigation__foot">
          <DatabaseZap :size="16" aria-hidden="true" />
          <span><strong>正式边界</strong><small>操作由服务端能力决定</small></span>
        </div>
      </aside>

      <main id="main-content" ref="mainElement" class="shell-main" tabindex="-1">
        <section v-if="developerRouteBlocked" class="access-boundary" role="status" aria-labelledby="developer-boundary-title">
          <Wrench :size="24" aria-hidden="true" />
          <h1 id="developer-boundary-title">开发者诊断不可用</h1>
          <p>本地可见性偏好和服务端诊断能力必须同时开启。修改本地偏好不会获得服务端权限。</p>
        </section>
        <RouterView v-else />
      </main>
    </div>

    <footer class="shell-operation-bar" aria-live="polite">
      <span><i aria-hidden="true"></i>没有进行中的后台操作</span>
      <span>外观：{{ appearance.selectedLabel.value }}</span>
    </footer>

    <AppearancePanel v-if="settingsOpen" @close="settingsOpen = false" />
  </div>
</template>
