<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, shallowRef } from 'vue'
import { useRoute } from 'vue-router'
import { AlertTriangle, Boxes, Database, LoaderCircle, RefreshCw, ShieldCheck, Wrench } from 'lucide-vue-next'
import { useGuiCompositionRoot } from '../../app/compositionRoot'
import type { DeveloperModuleView, DeveloperOverviewView } from '../../services/generated/contracts'

const route = useRoute()
const root = useGuiCompositionRoot()
const overview = shallowRef<DeveloperOverviewView | null>(null)
const selectedTaskId = shallowRef('')
const modules = shallowRef<Record<string, DeveloperModuleView>>({})
const loadingModule = shallowRef('')
const loading = shallowRef(true)
const error = shallowRef('')
let controller: AbortController | null = null
const param = (key: string) => Array.isArray(route.params[key]) ? String(route.params[key][0] || '') : String(route.params[key] || '')
const storyId = computed(() => param('storyId'))
const timelineId = computed(() => param('timelineId'))
const selectedTask = computed(() => overview.value?.tasks.find(row => String(row.task_id) === selectedTaskId.value))
const coordinatePart = (task: Record<string, unknown>, key: string) => {
  const coordinate = task.coordinate
  return coordinate && typeof coordinate === 'object' ? String((coordinate as Record<string, unknown>)[key] || '—') : '—'
}

async function loadOverview() {
  controller?.abort()
  controller = new AbortController()
  loading.value = true
  error.value = ''
  modules.value = {}
  try {
    const result = await root.developer.getOverview(storyId.value, timelineId.value, { signal: controller.signal })
    overview.value = result
    selectedTaskId.value = String(result.tasks[0]?.task_id || '')
    root.authority.setDeveloperCapability(result.developer_capability_enabled)
  } catch (caught) {
    if (!controller.signal.aborted) error.value = caught instanceof Error ? caught.message : '无法读取开发者诊断。'
  } finally {
    if (!controller.signal.aborted) loading.value = false
  }
}

async function openModule(moduleId: string, available: boolean) {
  if (!available || !selectedTaskId.value || loadingModule.value) return
  if (modules.value[moduleId]) {
    const next = { ...modules.value }
    delete next[moduleId]
    modules.value = next
    return
  }
  loadingModule.value = moduleId
  try {
    const result = await root.developer.getModule(storyId.value, timelineId.value, selectedTaskId.value, moduleId)
    modules.value = { ...modules.value, [moduleId]: result }
  } catch (caught) {
    error.value = caught instanceof Error ? caught.message : '无法读取诊断模块。'
  } finally {
    loadingModule.value = ''
  }
}

function selectTask(taskId: string) {
  selectedTaskId.value = taskId
  modules.value = {}
}

onMounted(loadOverview)
onBeforeUnmount(() => controller?.abort())
</script>

<template>
  <section class="developer-mode" aria-labelledby="developer-title">
    <div v-if="loading" class="developer-state" role="status"><LoaderCircle :size="24" /><strong>正在检查服务端诊断能力</strong></div>
    <div v-else-if="error && !overview" class="developer-state" role="alert"><AlertTriangle :size="24" /><div><strong>开发者诊断不可用</strong><p>{{ error }}</p></div><button type="button" @click="loadOverview"><RefreshCw :size="15" />重试</button></div>
    <template v-else-if="overview">
      <header class="developer-header">
        <div><p>Read-only evidence workspace</p><h1 id="developer-title"><Wrench :size="25" />开发者诊断</h1><span>所有模块均为只读投影；此处没有强制状态转换、跳过 Validator 或直接写回入口。</span></div>
        <span class="developer-capability"><ShieldCheck :size="16" />服务端能力已验证</span>
      </header>
      <div class="developer-layout">
        <aside class="developer-tasks" aria-label="Runtime tasks">
          <h2>Runtime Tasks</h2>
          <button v-for="task in overview.tasks" :key="String(task.task_id)" type="button" :aria-current="String(task.task_id) === selectedTaskId" @click="selectTask(String(task.task_id))">
            <strong>{{ coordinatePart(task, 'volume') }} / {{ coordinatePart(task, 'chapter') }}</strong>
            <span>{{ task.status || 'UNKNOWN' }}</span><small>{{ task.task_id }}</small>
          </button>
          <p v-if="!overview.tasks.length">当前时间线没有 Runtime task。</p>
        </aside>
        <main class="developer-modules">
          <div class="developer-selection"><Database :size="18" /><span><strong>{{ selectedTask?.status || '未选择任务' }}</strong><small>{{ selectedTaskId || '选择任务后才能按需读取模块' }}</small></span></div>
          <div class="developer-module-grid">
            <article v-for="module in overview.modules" :key="String(module.module_id)" :data-available="module.available">
              <button type="button" :disabled="!module.available || !selectedTaskId" :aria-expanded="Boolean(modules[String(module.module_id)])" @click="openModule(String(module.module_id), Boolean(module.available))">
                <span><Boxes :size="17" /><strong>{{ module.label }}</strong></span>
                <small>{{ module.available ? (module.heavy ? '显式打开 · 较重' : '显式打开') : '当前证据源未接入' }}</small>
              </button>
              <div v-if="loadingModule === module.module_id" class="developer-module-data"><LoaderCircle :size="16" />正在按需读取…</div>
              <pre v-else-if="modules[String(module.module_id)]" class="developer-module-data">{{ JSON.stringify(modules[String(module.module_id)].data, null, 2) }}</pre>
            </article>
          </div>
        </main>
      </div>
    </template>
  </section>
</template>
