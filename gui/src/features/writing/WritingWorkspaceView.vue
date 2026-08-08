<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { AlertTriangle, BookOpenCheck, LoaderCircle, RotateCcw } from 'lucide-vue-next'
import { useGuiCompositionRoot } from '../../app/compositionRoot'
import type { StartChapterRequest } from '../../services/generated/contracts'
import { GuiApiError } from '../../services/transport/errors'
import ConfirmDialog from '../../components/ConfirmDialog.vue'
import ChapterSceneNavigator from './components/ChapterSceneNavigator.vue'
import DeveloperDiagnosticsDrawer from './components/DeveloperDiagnosticsDrawer.vue'
import WritingContentWorkspace from './components/WritingContentWorkspace.vue'
import WritingContextPanel from './components/WritingContextPanel.vue'
import {
  presentChapterDirectory,
  presentWritingWorkspace,
  type ChapterNavigationItem,
  type ReadOnlyWritingWorkspaceModel,
  type WritingCoordinate,
} from './model/writingWorkspacePresenter'
import { loadReadOnlyWritingWorkspace } from './services/readOnlyWritingWorkspace'
import { useAuthorEditorWorkspace } from './services/authorEditorWorkspace'
import { useWritingLifecycleCommands } from './services/writingLifecycleCommands'

const route = useRoute()
const router = useRouter()
const root = useGuiCompositionRoot()
const chapters = ref<ChapterNavigationItem[]>([])
const selectedCoordinate = ref<WritingCoordinate | null>(null)
const model = ref<ReadOnlyWritingWorkspaceModel | null>(null)
const loading = ref(true)
const error = ref<{ message: string; recovery: string } | null>(null)
const starting = ref(false)
const startError = ref('')
let requestSequence = 0
const lifecycle = useWritingLifecycleCommands(root.writing, async () => {
  if (selectedCoordinate.value) await loadWorkspace(selectedCoordinate.value, model.value?.selectedTaskId || undefined)
})
const editor = useAuthorEditorWorkspace(root.writing, async () => {
  if (selectedCoordinate.value) await loadWorkspace(selectedCoordinate.value, model.value?.selectedTaskId || undefined)
})
const confirmTitle = computed(() => lifecycle.state.confirm === 'revision' ? '授权选中的修订项目' : '批准当前展示稿并正式保存')
const confirmMessage = computed(() => lifecycle.state.confirm === 'revision'
  ? `将仅授权当前选中的 ${lifecycle.state.selectedActionIds.length} 项修改。Reviser 完成后仍需通过 Re-Audit。`
  : '批准会精确绑定当前展示稿；随后由既有 Runtime 生成 State Delta 并执行 Canonical Writeback。')
const confirmLabel = computed(() => lifecycle.state.confirm === 'revision' ? '授权并开始修订' : '批准并正式保存')

const routeParam = (name: string) => {
  const value = route.params[name]
  return Array.isArray(value) ? value[0] || '' : String(value || '')
}
const storyId = computed(() => routeParam('storyId'))
const timelineId = computed(() => routeParam('timelineId'))
const queryInteger = (name: string) => {
  const value = route.query[name]
  const parsed = Number.parseInt(Array.isArray(value) ? value[0] || '' : String(value || ''), 10)
  return Number.isInteger(parsed) && parsed > 0 ? parsed : undefined
}
const queryTask = () => {
  const value = route.query.task
  return Array.isArray(value) ? value[0] || undefined : typeof value === 'string' && value ? value : undefined
}

const newCommandId = (prefix: string) => globalThis.crypto?.randomUUID?.() || `${prefix}-${Date.now()}-${Math.random().toString(16).slice(2)}`

function initialCoordinate(items: ChapterNavigationItem[]): WritingCoordinate | null {
  const requestedVolume = queryInteger('volume')
  const requestedChapter = queryInteger('chapter')
  const requestedScene = queryInteger('scene')
  const selected = items.find((item) => item.volume === requestedVolume && item.chapter === requestedChapter) || items[0]
  if (!selected) return null
  const scene = requestedScene && selected.scenes.includes(requestedScene) ? requestedScene : undefined
  return { volume: selected.volume, chapter: selected.chapter, ...(scene ? { scene } : {}) }
}

async function persistSelection(coordinate: WritingCoordinate, taskId?: string) {
  const query: Record<string, string> = {
    volume: String(coordinate.volume),
    chapter: String(coordinate.chapter),
  }
  if (coordinate.scene) query.scene = String(coordinate.scene)
  if (taskId) query.task = taskId
  const current = Object.fromEntries(Object.entries(route.query).map(([key, value]) => [key, Array.isArray(value) ? value[0] : value]))
  if (JSON.stringify(current) !== JSON.stringify(query)) await router.replace({ query })
}

function presentFailure(caught: unknown) {
  if (caught instanceof GuiApiError) {
    return {
      message: caught.message,
      recovery: caught.presented?.recommended_action || '刷新当前页面后重试。',
    }
  }
  return { message: caught instanceof Error ? caught.message : '无法读取写作工作区。', recovery: '检查本地 GUI 服务后重试。' }
}

async function loadWorkspace(coordinate: WritingCoordinate, selectedTaskId?: string) {
  const sequence = ++requestSequence
  loading.value = true
  error.value = null
  startError.value = ''
  selectedCoordinate.value = coordinate
  try {
    const resources = await loadReadOnlyWritingWorkspace(
      root.writing,
      { storyId: storyId.value, timelineId: timelineId.value },
      coordinate,
      selectedTaskId,
    )
    if (sequence !== requestSequence) return
    model.value = presentWritingWorkspace(resources)
    lifecycle.bind(storyId.value, timelineId.value, resources, model.value)
    const activeDraft = resources.snapshot?.active_draft
    await editor.bind(resources.snapshot && resources.content && resources.workspace.selected_task_id && activeDraft
      ? {
          storyId: storyId.value,
          timelineId: timelineId.value,
          taskId: resources.workspace.selected_task_id,
          snapshotToken: resources.snapshot.snapshot_token,
          artifactId: String(activeDraft.artifact_id || resources.content.artifact_id),
          sha256: String(activeDraft.sha256 || resources.content.sha256),
          authoritativeContent: resources.content.content,
          submitAvailable: model.value.actions.some((action) => action.command === 'submit_author_edit' && action.enabledByServer && action.compatible),
        }
      : null)
    root.authority.setDeveloperCapability(model.value.developerAvailable)
    await persistSelection(coordinate, resources.workspace.selected_task_id || undefined)
  } catch (caught) {
    if (sequence !== requestSequence) return
    model.value = null
    error.value = presentFailure(caught)
  } finally {
    if (sequence === requestSequence) loading.value = false
  }
}

async function refresh() {
  const sequence = ++requestSequence
  loading.value = true
  error.value = null
  try {
    const directory = await root.writing.listChapters(storyId.value, timelineId.value)
    if (sequence !== requestSequence) return
    chapters.value = presentChapterDirectory(directory)
    const coordinate = initialCoordinate(chapters.value)
    if (!coordinate) {
      selectedCoordinate.value = null
      model.value = null
      loading.value = false
      return
    }
    await loadWorkspace(coordinate, queryTask())
  } catch (caught) {
    if (sequence !== requestSequence) return
    chapters.value = []
    model.value = null
    error.value = presentFailure(caught)
    loading.value = false
  }
}

async function startChapter() {
  const coordinate = selectedCoordinate.value
  const current = model.value
  const action = current?.startAction
  const token = current?.outlineSnapshotToken
  if (
    starting.value
    || !coordinate
    || !action?.enabledByServer
    || !action.compatible
    || current?.activeTaskId
    || !token
  ) return

  const taskId = newCommandId('task')
  const request: StartChapterRequest = {
    command_id: newCommandId('start'),
    story_id: storyId.value,
    timeline_id: timelineId.value,
    volume: coordinate.volume,
    chapter: coordinate.chapter,
    expected_outline_snapshot_token: token,
    task_id: taskId,
    ...(coordinate.scene === undefined ? {} : { scene: coordinate.scene }),
  }
  starting.value = true
  startError.value = ''
  try {
    await root.writing.startChapter(request)
    const directory = await root.writing.listChapters(storyId.value, timelineId.value)
    chapters.value = presentChapterDirectory(directory)
    await loadWorkspace(coordinate, taskId)
    await persistSelection(coordinate, taskId)
  } catch (caught) {
    const code = caught instanceof GuiApiError ? caught.presented?.code : null
    if (code === 'OUTLINE_FORMAL_STALE') {
      await refresh()
      startError.value = caught instanceof Error ? caught.message : 'Formal Outline 已变化，请刷新后重新确认。'
    } else {
      startError.value = caught instanceof Error ? caught.message : '启动正文生成失败，请检查当前 Formal Outline。'
    }
  } finally {
    starting.value = false
  }
}

const selectCoordinate = async (coordinate: WritingCoordinate) => {
  if (editor.state.status === 'dirty' && !(await editor.saveNow())) return
  await loadWorkspace(coordinate)
}
const selectTask = async (taskId: string) => {
  if (editor.state.status === 'dirty' && !(await editor.saveNow())) return
  if (selectedCoordinate.value) await loadWorkspace(selectedCoordinate.value, taskId)
}

watch(() => [storyId.value, timelineId.value], ([nextStory, nextTimeline], previous) => {
  if (previous && (nextStory !== previous[0] || nextTimeline !== previous[1])) refresh()
})
onMounted(refresh)
</script>

<template>
  <div class="writing-workspace-view" :aria-busy="loading">
    <div v-if="loading && !model" class="writing-load-state" role="status">
      <LoaderCircle :size="24" aria-hidden="true" />
      <strong>正在从 Runtime snapshot 恢复工作区</strong>
      <span>读取章节目录、当前任务和候选稿投影…</span>
    </div>

    <div v-else-if="error" class="writing-error-state" role="alert">
      <AlertTriangle :size="26" aria-hidden="true" />
      <div><h1>无法读取写作工作区</h1><p>{{ error.message }}</p><small>{{ error.recovery }}</small></div>
      <button type="button" @click="refresh"><RotateCcw :size="15" aria-hidden="true" />重新读取</button>
    </div>

    <div v-else-if="!chapters.length" class="writing-empty-state">
      <BookOpenCheck :size="28" aria-hidden="true" />
      <h1>当前时间线还没有章节</h1>
      <p>写作工作区不会在本地创建虚构章节；章节会在正式大纲或 Runtime 任务存在后出现。</p>
    </div>

    <template v-else-if="model">
      <div class="writing-workspace-grid">
        <ChapterSceneNavigator
          :chapters="chapters"
          :selected="selectedCoordinate"
          :tasks="model.taskHistory"
          @select-coordinate="selectCoordinate"
          @select-task="selectTask"
        />
        <WritingContentWorkspace :model="model" :editor="editor" :lifecycle="lifecycle" />
        <WritingContextPanel
          :model="model"
          :lifecycle="lifecycle"
          :starting="starting"
          :start-error="startError"
          @start-chapter="startChapter"
        />
      </div>
      <DeveloperDiagnosticsDrawer :available="model.developerAvailable" :status="model.displayStatus" :story-id="storyId" :timeline-id="timelineId" :task-id="model.selectedTaskId || ''" />
      <div v-if="loading" class="writing-refresh-indicator" role="status"><LoaderCircle :size="14" aria-hidden="true" />正在刷新所选内容</div>
      <ConfirmDialog
        :open="lifecycle.state.confirm !== null"
        :title="confirmTitle"
        :message="confirmMessage"
        :confirm-label="confirmLabel"
        :busy="lifecycle.busy.value"
        danger
        @confirm="lifecycle.confirmRequestedAction"
        @close="lifecycle.closeConfirm"
      />
    </template>
  </div>
</template>
