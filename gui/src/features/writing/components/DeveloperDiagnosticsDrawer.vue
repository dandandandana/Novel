<script setup lang="ts">
import { shallowRef } from 'vue'
import { Activity, AlertTriangle, ChevronDown, LoaderCircle } from 'lucide-vue-next'
import { useGuiCompositionRoot } from '../../../app/compositionRoot'
import type { DeveloperSnapshot } from '../../../services/generated/contracts'

const props = defineProps<{ available: boolean; status: string; storyId: string; timelineId: string; taskId: string }>()
const root = useGuiCompositionRoot()
const snapshot = shallowRef<DeveloperSnapshot | null>(null)
const loading = shallowRef(false)
const error = shallowRef('')

async function onToggle(event: Event) {
  if (!(event.currentTarget as HTMLDetailsElement).open || snapshot.value || loading.value || !props.available || !props.taskId) return
  loading.value = true
  error.value = ''
  try {
    snapshot.value = await root.developer.getTaskDiagnostics(props.storyId, props.timelineId, props.taskId)
  } catch (caught) {
    error.value = caught instanceof Error ? caught.message : '无法读取当前任务诊断。'
  } finally {
    loading.value = false
  }
}
</script>

<template>
  <details class="diagnostics-drawer" @toggle="onToggle">
    <summary>
      <span><Activity :size="15" aria-hidden="true" /><strong>Developer diagnostics</strong><small>当前任务简要诊断</small></span>
      <span>{{ available ? '服务端已开放' : '服务端未开放' }}<ChevronDown :size="15" aria-hidden="true" /></span>
    </summary>
    <div class="diagnostics-drawer__content">
      <LoaderCircle v-if="loading" :size="18" aria-hidden="true" />
      <AlertTriangle v-else :size="18" aria-hidden="true" />
      <div v-if="loading"><strong>正在按需读取</strong><p>抽屉关闭时不会加载诊断快照。</p></div>
      <div v-else-if="error"><strong>诊断读取失败</strong><p>{{ error }}</p></div>
      <div v-else-if="snapshot"><strong>{{ snapshot.lifecycle.status || 'UNKNOWN' }}</strong><p>Artifact {{ snapshot.artifacts.length }} 个 · 当前稿 {{ snapshot.active_draft?.artifact_id || '无' }} · 此抽屉不提供任何旁路命令。</p></div>
      <div v-else><strong>{{ available ? '诊断读取能力可用' : '诊断读取能力不可用' }}</strong><p>{{ available ? `当前状态：${status}。展开后只读取当前任务轻量快照。` : '本地外观开关不会授予日志、Artifact 或 Index 读取权限。' }}</p></div>
    </div>
  </details>
</template>
