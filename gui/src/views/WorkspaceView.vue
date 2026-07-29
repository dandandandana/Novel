<script setup>
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import {
  Activity, AlertCircle, ArrowLeft, BookOpenText, Check, ChevronDown, ChevronRight,
  CircleDashed, Clock3, Code2, FileCheck2, FileText, GitBranch, History,
  LoaderCircle, LockKeyhole, Play, RefreshCw, RotateCcw, Save, ShieldCheck, Sparkles, X,
} from 'lucide-vue-next'
import ConfirmDialog from '../components/ConfirmDialog.vue'
import StatusPill from '../components/StatusPill.vue'
import { api, commandId } from '../lib/api'
import { chapterLabel } from '../lib/format'

const route = useRoute()
const router = useRouter()
const workspace = ref(null)
const details = ref({ review: null, revision: null, approval: null, writeback: null })
const draftContent = ref('')
const developer = ref(null)
const loading = ref(true)
const busy = ref(false)
const error = ref('')
const notice = ref('')
const activeTab = ref('draft')
const selectedTask = ref(route.query.task || null)
const selectedActions = ref([])
const confirm = ref({ open: false, action: null, title: '', message: '', label: '', danger: false })
let pollTimer

const storyId = computed(() => route.params.storyId)
const volume = computed(() => Number(route.params.volume))
const chapter = computed(() => Number(route.params.chapter))
const timelineId = computed(() => workspace.value?.timeline?.timeline_id || 'main')
const taskId = computed(() => workspace.value?.selected_task_id)
const isHistorical = computed(() => Boolean(taskId.value && workspace.value?.active_task_id !== taskId.value))
const enabledActions = computed(() => (workspace.value?.available_actions || []).filter((item) => item.enabled))
const currentStatus = computed(() => workspace.value?.working_status || 'unknown')

async function load({ quiet = false } = {}) {
  if (!quiet) loading.value = true
  error.value = ''
  try {
    const next = await api.workspace(storyId.value, 'main', volume.value, chapter.value, selectedTask.value)
    const changed = workspace.value?.snapshot_token && workspace.value.snapshot_token !== next.snapshot_token
    workspace.value = next
    selectedTask.value = next.selected_task_id
    if (changed && quiet) notice.value = '任务状态刚刚更新，页面已同步。'
    await loadTaskDetails()
  } catch (caught) {
    error.value = caught.message
  } finally {
    loading.value = false
  }
}

async function loadTaskDetails() {
  if (!taskId.value) {
    details.value = { review: null, revision: null, approval: null, writeback: null }
    draftContent.value = ''
    return
  }
  const requests = []
  const names = []
  if (workspace.value.review?.available) { names.push('review'); requests.push(api.taskView(storyId.value, timelineId.value, taskId.value, 'review')) }
  if (workspace.value.revision?.available) { names.push('revision'); requests.push(api.taskView(storyId.value, timelineId.value, taskId.value, 'revision')) }
  if (workspace.value.approval?.available || workspace.value.approval?.awaiting) { names.push('approval'); requests.push(api.taskView(storyId.value, timelineId.value, taskId.value, 'approval')) }
  names.push('writeback'); requests.push(api.taskView(storyId.value, timelineId.value, taskId.value, 'writeback'))
  const results = await Promise.allSettled(requests)
  results.forEach((result, index) => { if (result.status === 'fulfilled') details.value[names[index]] = result.value })
  const ref = workspace.value.draft?.content_ref
  const artifactId = ref?.split(':').at(-1)
  if (artifactId) {
    try { draftContent.value = (await api.content(storyId.value, timelineId.value, taskId.value, artifactId)).content || '' } catch { draftContent.value = '' }
  }
  if (details.value.revision?.actions?.length && !selectedActions.value.length) {
    selectedActions.value = details.value.revision.actions.filter((item) => item.default_selected !== false).map((item) => item.action_id)
  }
}

function selectTask(event) {
  selectedTask.value = event.target.value || null
  router.replace({ query: selectedTask.value ? { task: selectedTask.value } : {} })
  load()
}

function requestAction(action) {
  const copy = {
    start_chapter: ['开始新的工作稿', 'Runtime 将从大纲与现有资料开始生成。本操作不会直接修改正式版本。', '开始创作', false],
    resume_task: ['继续当前任务', '将从最近一次有效检查点继续，不会重做已经验证的阶段。', '继续任务', false],
    retry_task: ['重试失败阶段', '只会重试 Runtime 明确允许的失败阶段。', '确认重试', false],
    cancel_task: ['取消当前任务', '任务资料会保留，但当前流程会停止。', '取消任务', true],
    authorize_revision: ['授权选中的修改', `将只执行你选中的 ${selectedActions.value.length} 项修改。`, '授权修改', false],
    approve_draft: ['批准这份稿件并正式保存', '批准会绑定当前稿件的精确版本，并进入 Canonical Writeback。请确认你已经读完。', '批准并保存', true],
  }[action]
  if (!copy) return
  confirm.value = { open: true, action, title: copy[0], message: copy[1], label: copy[2], danger: copy[3] }
}

async function executeAction() {
  const action = confirm.value.action
  busy.value = true
  error.value = ''
  try {
    const common = { command_id: commandId(action), story_id: storyId.value, timeline_id: timelineId.value }
    if (action === 'start_chapter') {
      await api.command(action, { ...common, volume: volume.value, chapter: chapter.value, task_id: `chapter-${volume.value}-${chapter.value}-${crypto.randomUUID()}` })
    } else if (action === 'authorize_revision') {
      await api.command(action, {
        ...common, task_id: taskId.value, snapshot_token: workspace.value.snapshot_token,
        draft_sha256: details.value.revision?.draft_sha256,
        revision_plan_sha256: details.value.revision?.revision_plan_sha256,
        authorized_action_ids: selectedActions.value,
      })
    } else if (action === 'approve_draft') {
      await api.command(action, {
        ...common, task_id: taskId.value, snapshot_token: workspace.value.snapshot_token,
        revised_draft_sha256: details.value.approval?.revised_draft_sha256,
      })
    } else {
      const payload = { ...common, task_id: taskId.value }
      if (action === 'retry_task') payload.stage = developer.value?.lifecycle?.current_stage || workspace.value.task_history.find((item) => item.task_id === taskId.value)?.current_stage
      await api.command(action, payload)
    }
    confirm.value.open = false
    notice.value = '请求已交给 Runtime，页面会自动同步进展。'
    await load()
  } catch (caught) {
    confirm.value.open = false
    error.value = caught.message
  } finally {
    busy.value = false
  }
}

async function loadDeveloper() {
  try {
    developer.value = await api.taskView(storyId.value, timelineId.value, taskId.value, 'developer')
  } catch (caught) {
    developer.value = { error: caught.message }
  }
}

function toggleAction(id) {
  selectedActions.value = selectedActions.value.includes(id) ? selectedActions.value.filter((value) => value !== id) : [...selectedActions.value, id]
}

function keydown(event) {
  if ((event.metaKey || event.ctrlKey) && event.key === 'Enter' && enabledActions.value.length === 1) requestAction(enabledActions.value[0].command)
}

onMounted(() => {
  load()
  pollTimer = setInterval(() => taskId.value && load({ quiet: true }), 5000)
  window.addEventListener('keydown', keydown)
})
onBeforeUnmount(() => {
  clearInterval(pollTimer)
  window.removeEventListener('keydown', keydown)
})
watch(() => route.query.task, (value) => { if (value !== selectedTask.value) { selectedTask.value = value || null; load() } })
</script>

<template>
  <section class="workspace-page">
    <header class="workspace-header">
      <div class="workspace-crumbs">
        <button class="text-back" @click="router.push(`/book/${storyId}`)"><ArrowLeft :size="16" />作品目录</button>
        <ChevronRight :size="14" />
        <span>{{ chapterLabel(volume, chapter) }}</span>
      </div>
      <div v-if="workspace" class="workspace-state">
        <StatusPill :status="workspace.working_status" :label="workspace.display_status" />
        <span class="sync-note"><Activity :size="13" />{{ taskId ? '自动同步' : '静待开始' }}</span>
      </div>
    </header>

    <div v-if="loading" class="workspace-loading"><LoaderCircle class="spin" :size="24" /><p>正在铺开章节工作台…</p></div>
    <div v-else-if="error && !workspace" class="error-state workspace-error"><h2>章节暂时无法打开</h2><p>{{ error }}</p><button class="button primary" @click="load()"><RefreshCw :size="16" />重试</button></div>

    <template v-else-if="workspace">
      <Transition name="notice"><div v-if="notice" class="inline-notice"><Check :size="15" />{{ notice }}<button aria-label="关闭提示" @click="notice = ''"><X :size="14" /></button></div></Transition>
      <div v-if="error" class="inline-error" role="alert"><AlertCircle :size="16" />{{ error }}<button @click="error = ''"><X :size="14" /></button></div>

      <div class="workspace-grid">
        <main class="manuscript-panel">
          <div class="manuscript-toolbar">
            <div class="view-tabs" role="tablist">
              <button :class="{ active: activeTab === 'draft' }" @click="activeTab = 'draft'"><FileText :size="15" />稿件</button>
              <button :class="{ active: activeTab === 'review' }" :disabled="!workspace.review.available" @click="activeTab = 'review'"><FileCheck2 :size="15" />审阅</button>
              <button :class="{ active: activeTab === 'revision' }" :disabled="!workspace.revision.available" @click="activeTab = 'revision'"><GitBranch :size="15" />修改计划</button>
            </div>
            <label v-if="workspace.task_history.length" class="task-select">
              <History :size="14" />
              <select :value="workspace.selected_task_id" @change="selectTask">
                <option v-for="item in workspace.task_history" :key="item.task_id" :value="item.task_id">{{ item.is_active ? '当前任务' : '历史任务' }} · {{ item.status }}</option>
              </select>
              <ChevronDown :size="14" />
            </label>
          </div>

          <div v-if="isHistorical" class="historical-banner"><History :size="15" />你正在查看历史任务。修改操作已关闭。</div>

          <article v-if="activeTab === 'draft'" class="paper-sheet">
            <div class="paper-heading"><span>{{ chapterLabel(volume, chapter) }}</span><i></i><small>{{ workspace.canonical_status === 'committed' ? '已有正式版本' : '尚未正式保存' }}</small></div>
            <div v-if="draftContent" class="prose" v-text="draftContent"></div>
            <div v-else class="empty-manuscript">
              <span class="empty-glyph"><BookOpenText :size="28" /></span>
              <p class="eyebrow">{{ workspace.canonical_status === 'committed' ? 'CANONICAL CHAPTER' : 'EMPTY WORKSPACE' }}</p>
              <h1>{{ workspace.canonical_status === 'committed' ? '正式版本已经在资料库中' : '这一章还没有工作稿' }}</h1>
              <p>{{ workspace.canonical_status === 'committed' ? '你可以开始一个新的工作任务。正式版本会保持不变，直到你精确批准新稿。' : '从现有大纲与设定开始，让 Runtime 为这一章建立工作稿。' }}</p>
              <button v-if="!workspace.active_task_id" class="button primary large" @click="requestAction('start_chapter')"><Play :size="17" />开始新的工作稿</button>
            </div>
          </article>

          <article v-else-if="activeTab === 'review'" class="review-sheet">
            <header><div><p class="eyebrow">EDITORIAL REVIEW</p><h2>审阅结果</h2></div><span class="issue-count">{{ details.review?.audit?.issue_count || 0 }} 个问题</span></header>
            <div v-if="details.review?.audit?.issues?.length" class="issue-list">
              <section v-for="issue in details.review.audit.issues" :key="issue.issue_id" class="issue-card">
                <span>{{ issue.severity || 'issue' }}</span><h3>{{ issue.title || issue.issue_id }}</h3><p>{{ issue.description || issue.message }}</p>
              </section>
            </div>
            <div v-else class="quiet-result"><ShieldCheck :size="28" /><h3>没有需要展示的问题</h3><p>审阅报告当前没有可展示的 issue。</p></div>
          </article>

          <article v-else class="revision-sheet">
            <header><div><p class="eyebrow">AUTHORIZED CHANGES</p><h2>修改计划</h2></div><span>{{ selectedActions.length }} 项已选</span></header>
            <button v-for="action in details.revision?.actions || []" :key="action.action_id" class="revision-action" :class="{ selected: selectedActions.includes(action.action_id) }" @click="toggleAction(action.action_id)">
              <span class="check-box"><Check v-if="selectedActions.includes(action.action_id)" :size="14" /></span>
              <span><strong>{{ action.title || action.action_id }}</strong><small>{{ action.instruction || action.description || '按审阅计划执行局部修改' }}</small></span>
              <em>{{ action.severity || action.action_type }}</em>
            </button>
            <p v-if="!details.revision?.actions?.length" class="quiet-copy">当前没有可授权的局部修改项。</p>
          </article>
        </main>

        <aside class="context-rail">
          <section class="context-card current-action">
            <p class="eyebrow"><Sparkles :size="13" /> 当前章节</p>
            <h2>{{ workspace.display_status }}</h2>
            <p>{{ workspace.production_effect?.message }}</p>
            <div class="action-stack">
              <button v-for="action in enabledActions" :key="action.command" class="button" :class="action.danger === 'dangerous' ? 'primary' : 'secondary'" :disabled="isHistorical || (action.command === 'authorize_revision' && !selectedActions.length)" @click="requestAction(action.command)">
                <Save v-if="action.command === 'approve_draft'" :size="16" />
                <RotateCcw v-else-if="action.command === 'retry_task'" :size="16" />
                <Play v-else :size="16" />
                {{ action.label }}
              </button>
            </div>
            <small v-if="taskId"><LockKeyhole :size="12" />危险操作会绑定当前稿件版本</small>
          </section>

          <section class="context-card outline-card">
            <p class="eyebrow">OUTLINE</p><h3>章节意图</h3>
            <p>大纲与写作上下文由 Core 在任务开始时解析。GUI 不会替代 Ruler 或 Judgment 做语义裁决。</p>
            <span class="outline-state"><CircleDashed :size="14" />{{ workspace.outline.status === 'available' ? '资料已就绪' : '等待资料' }}</span>
          </section>

          <section class="context-card safety-card">
            <p class="eyebrow">PRODUCTION SAFETY</p>
            <div class="safety-row"><ShieldCheck :size="18" /><span><strong>{{ workspace.production_effect?.status === 'commit_verified' ? '保存已验证' : '正式资料受保护' }}</strong><small>{{ workspace.production_effect?.message }}</small></span></div>
          </section>
        </aside>
      </div>

      <details v-if="taskId" class="developer-drawer" @toggle="$event.target.open && !developer && loadDeveloper()">
        <summary><span><Code2 :size="16" />开发者诊断</span><small>生命周期、Artifact、验证与安全证据</small><ChevronDown :size="16" /></summary>
        <div v-if="!developer" class="developer-loading"><LoaderCircle class="spin" :size="17" />读取只读诊断…</div>
        <div v-else-if="developer.error" class="developer-locked"><LockKeyhole :size="17" />{{ developer.error }}</div>
        <div v-else class="developer-grid">
          <section><span>Runtime state</span><strong>{{ developer.lifecycle?.status }}</strong><small>{{ developer.lifecycle?.current_stage || '无当前阶段' }}</small></section>
          <section><span>Checkpoint</span><strong>{{ developer.checkpoint?.checkpoint_id || '—' }}</strong><small>{{ developer.checkpoint?.state || '尚无' }}</small></section>
          <section><span>Artifacts</span><strong>{{ developer.artifacts?.length || 0 }}</strong><small>全部只读且带 SHA-256</small></section>
          <section><span>Production write</span><strong>{{ developer.safety?.production_write_allowed ? 'AUTHORIZED' : 'LOCKED' }}</strong><small>Canonical Writeback only</small></section>
        </div>
      </details>
    </template>

    <ConfirmDialog :open="confirm.open" :title="confirm.title" :message="confirm.message" :confirm-label="confirm.label" :danger="confirm.danger" :busy="busy" @close="confirm.open = false" @confirm="executeAction" />
  </section>
</template>

