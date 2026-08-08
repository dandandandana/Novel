<script setup lang="ts">
import { computed, nextTick, ref } from 'vue'
import {
  AlignLeft, Check, CheckCircle2, Clipboard, ClipboardCheck, FileDiff, ListChecks,
  ListTree, LoaderCircle, LockKeyhole, PenLine, RotateCcw, Save, Send, Trash2,
} from 'lucide-vue-next'
import type { ReadOnlyWritingWorkspaceModel } from '../model/writingWorkspacePresenter'
import type { AuthorEditorController } from '../services/authorEditorWorkspace'
import type { WritingLifecycleController } from '../services/writingLifecycleCommands'
import FormalOutlinePanel from '../../outline/FormalOutlinePanel.vue'

type WorkspaceTab = 'prose' | 'outline' | 'review' | 'diff'
const props = defineProps<{
  model: ReadOnlyWritingWorkspaceModel
  editor: AuthorEditorController
  lifecycle: WritingLifecycleController
}>()
const activeTab = ref<WorkspaceTab>('prose')
const tabs: Array<{ id: WorkspaceTab; label: string; icon: typeof AlignLeft }> = [
  { id: 'prose', label: '正文 Prose', icon: AlignLeft },
  { id: 'outline', label: '大纲 Outline', icon: ListTree },
  { id: 'review', label: '审阅 Review', icon: ClipboardCheck },
  { id: 'diff', label: '差异 Diff', icon: FileDiff },
]
const chapterTitle = computed(() => {
  const base = `第 ${props.model.coordinate.volume} 卷 · 第 ${props.model.coordinate.chapter} 章`
  return props.model.coordinate.scene ? `${base} · 场景 ${props.model.coordinate.scene}` : base
})
const saveLabel = computed(() => ({
  idle: '尚未开始编辑', dirty: '有未保存修改', saving: '正在自动保存…', saved: '已自动保存',
  conflict: '检测到多窗口冲突', stale: '基稿已变化', error: '保存或提交失败', submitted: '已提交，等待审阅',
}[props.editor.state.status]))
const revisionAction = computed(() => props.model.actions.find((action) => action.command === 'authorize_revision'))
const revisionSelectable = computed(() => Boolean(
  revisionAction.value?.enabledByServer && revisionAction.value.compatible && !props.model.diff.authorizationPresent,
))
const lifecycleLabel = computed(() => props.lifecycle.busy.value ? props.lifecycle.progressLabel.value : props.model.lifecycle.label)
const lifecycleDescription = computed(() => props.lifecycle.busy.value ? props.lifecycle.progressDescription.value : props.model.lifecycle.description)
const showWritebackJourney = computed(() => ['state_delta', 'writeback', 'verification'].includes(props.model.lifecycle.phase)
  || props.model.writeback.stateDeltaAvailable || props.model.writeback.previewAvailable || props.model.writeback.committed)

async function selectTab(tab: WorkspaceTab, moveFocus = false) {
  activeTab.value = tab
  if (moveFocus) {
    await nextTick()
    document.getElementById(`workspace-tab-${tab}`)?.focus()
  }
}

function onTabKeydown(event: KeyboardEvent, index: number) {
  let nextIndex: number | null = null
  if (event.key === 'ArrowRight') nextIndex = (index + 1) % tabs.length
  if (event.key === 'ArrowLeft') nextIndex = (index - 1 + tabs.length) % tabs.length
  if (event.key === 'Home') nextIndex = 0
  if (event.key === 'End') nextIndex = tabs.length - 1
  if (nextIndex === null) return
  event.preventDefault()
  selectTab(tabs[nextIndex].id, true)
}
</script>

<template>
  <section class="writing-center" aria-labelledby="writing-workspace-title">
    <header class="writing-document-header">
      <div><p>{{ model.canonicalOnly ? 'Canonical · 已入库正稿' : 'Active Draft Workspace' }}</p><h1 id="writing-workspace-title">{{ chapterTitle }}</h1></div>
      <span class="read-only-badge"><LockKeyhole :size="13" aria-hidden="true" />{{ editor.state.mode === 'reading' ? '权威稿只读' : '作者工作区' }}</span>
    </header>

    <div class="workspace-tabs" role="tablist" aria-label="写作工作区视图">
      <button
        v-for="tab in tabs"
        :id="`workspace-tab-${tab.id}`"
        :key="tab.id"
        type="button"
        role="tab"
        :aria-selected="activeTab === tab.id"
        :aria-controls="`workspace-panel-${tab.id}`"
        :tabindex="activeTab === tab.id ? 0 : -1"
        @click="selectTab(tab.id)"
        @keydown="onTabKeydown($event, tabs.indexOf(tab))"
      ><component :is="tab.icon" :size="15" aria-hidden="true" />{{ tab.label }}</button>
    </div>

    <div class="workspace-tab-content">
      <section v-if="activeTab === 'prose'" id="workspace-panel-prose" class="workspace-tab-panel prose-panel" role="tabpanel" aria-labelledby="workspace-tab-prose" tabindex="0">
        <div v-if="model.prose.available && editor.state.mode === 'comparing'" class="editor-compare" aria-label="基稿与作者草稿对照">
          <section><h2>Runtime 当前稿</h2><article class="editor-paper">{{ model.prose.content }}</article></section>
          <section><h2>作者自动保存稿</h2><article class="editor-paper">{{ editor.state.buffer }}</article></section>
        </div>
        <textarea
          v-else-if="model.prose.available && editor.state.mode === 'editing'"
          class="editor-paper editor-textarea"
          aria-label="作者正文编辑器"
          spellcheck="true"
          :value="editor.state.buffer"
          @input="editor.input(($event.target as HTMLTextAreaElement).value)"
          @compositionstart="editor.compositionStart"
          @compositionend="editor.compositionEnd(($event.target as HTMLTextAreaElement).value)"
        />
        <article v-else-if="model.prose.available" class="editor-paper" aria-label="当前候选正文">{{ model.prose.content }}</article>
        <div v-else class="workspace-empty-state"><AlignLeft :size="24" aria-hidden="true" /><h2>当前没有可读取的候选正文</h2><p>{{ model.canonicalOnly ? '该章节无候选稿可展示；当前仅保留已入库正稿。' : '工作区只展示 Runtime 返回的 Active Draft。' }}</p></div>
      </section>

      <section v-else-if="activeTab === 'outline'" id="workspace-panel-outline" class="workspace-tab-panel" role="tabpanel" aria-labelledby="workspace-tab-outline" tabindex="0">
        <FormalOutlinePanel />
      </section>

      <section v-else-if="activeTab === 'review'" id="workspace-panel-review" class="workspace-tab-panel review-panel" role="tabpanel" aria-labelledby="workspace-tab-review" tabindex="0">
        <section class="runtime-progress-card" :data-busy="model.lifecycle.busy || lifecycle.busy.value" :data-failed="model.lifecycle.failed || lifecycle.state.status === 'error'" aria-live="polite">
          <component :is="model.lifecycle.busy || lifecycle.busy.value ? LoaderCircle : model.lifecycle.failed ? RotateCcw : CheckCircle2" :size="20" aria-hidden="true" />
          <div><span>Runtime lifecycle</span><h2>{{ lifecycleLabel }}</h2><p>{{ lifecycle.state.error || lifecycleDescription }}</p></div>
          <button v-if="lifecycle.state.status === 'error' || lifecycle.state.status === 'stale'" type="button" @click="lifecycle.reconcile"><RotateCcw :size="14" aria-hidden="true" />重新检查状态</button>
        </section>

        <header class="review-summary">
          <div><p>{{ model.review.kindLabel }}</p><h2>{{ model.review.resultLabel }}</h2></div>
          <strong :data-release="model.review.releaseAllowed">{{ model.review.issueCount }} 条意见</strong>
        </header>
        <ol v-if="model.review.issues.length" class="review-issue-list">
          <li v-for="issue in model.review.issues" :key="issue.key"><span>{{ issue.severity }}</span><div><h3>{{ issue.title }}</h3><p>{{ issue.description }}</p></div></li>
        </ol>
        <div v-else class="workspace-empty-state workspace-empty-state--compact"><ClipboardCheck :size="22" aria-hidden="true" /><h2>{{ model.review.available ? '审阅未返回具体问题' : '暂无有效审阅证据' }}</h2><p>这里只展示服务端针对当前候选稿投影的 Full Audit / Re-Audit 结果。</p></div>

        <section v-if="showWritebackJourney" class="writeback-journey" aria-labelledby="writeback-journey-title">
          <header><div><p>Formal save</p><h2 id="writeback-journey-title">State Delta 与正式保存</h2></div><strong>{{ model.writeback.verificationMessage }}</strong></header>
          <ol>
            <li data-complete="true"><Check :size="14" aria-hidden="true" /><span>精确批准</span></li>
            <li :data-complete="model.writeback.stateDeltaAvailable"><Check :size="14" aria-hidden="true" /><span>State Delta</span></li>
            <li :data-complete="model.writeback.previewAvailable"><Check :size="14" aria-hidden="true" /><span>事务验证</span></li>
            <li :data-complete="model.writeback.committed"><Check :size="14" aria-hidden="true" /><span>正式保存与验证</span></li>
          </ol>
        </section>
      </section>

      <section v-else id="workspace-panel-diff" class="workspace-tab-panel diff-panel" role="tabpanel" aria-labelledby="workspace-tab-diff" tabindex="0">
        <header v-if="model.diff.items.length" class="revision-plan-header">
          <div><p>Revision Plan</p><h2>{{ model.diff.authorizationPresent ? '已授权的修订计划' : '选择允许 Reviser 执行的项目' }}</h2></div>
          <button v-if="revisionSelectable" type="button" @click="lifecycle.selectAllActions"><ListChecks :size="14" aria-hidden="true" />全选</button>
        </header>
        <ol v-if="model.diff.items.length" class="diff-item-list revision-action-list">
          <li v-for="(item, index) in model.diff.items" :key="item.key" :data-selected="lifecycle.state.selectedActionIds.includes(item.actionId)">
            <label v-if="revisionSelectable" class="revision-checkbox">
              <input type="checkbox" :checked="lifecycle.state.selectedActionIds.includes(item.actionId)" :disabled="lifecycle.busy.value" @change="lifecycle.toggleAction(item.actionId)" />
              <span aria-hidden="true"><Check :size="13" /></span><span class="sr-only">授权 {{ item.title }}</span>
            </label>
            <span v-else>{{ String(index + 1).padStart(2, '0') }}</span>
            <div><h2>{{ item.title }}</h2><p>{{ item.description }}</p></div>
          </li>
        </ol>
        <div v-else class="workspace-empty-state"><FileDiff :size="24" aria-hidden="true" /><h2>{{ model.diff.available ? '当前修订计划没有差异项' : '暂无可读取的修订计划' }}</h2><p>前端不会根据 Artifact 拓扑自行推导修订项。</p></div>
        <footer v-if="revisionSelectable" class="revision-authorization-bar">
          <span>已选择 <strong>{{ lifecycle.state.selectedActionIds.length }}</strong> / {{ model.diff.items.length }} 项</span>
          <button type="button" :disabled="!lifecycle.canAuthorize.value" @click="lifecycle.requestRevisionAuthorization"><Send :size="14" aria-hidden="true" />授权选中修改</button>
        </footer>
      </section>
    </div>

    <footer class="author-edit-boundary" aria-label="作者编辑控制">
      <span class="autosave-status" :data-status="editor.state.status" role="status" aria-live="polite"><Save :size="15" aria-hidden="true" /><strong>{{ saveLabel }}</strong><small>{{ editor.state.error || '自动保存不会创建 Runtime Artifact，也不会触发审阅。' }}</small></span>
      <div class="author-edit-actions">
        <button v-if="editor.state.mode === 'reading'" type="button" :disabled="!editor.canStart.value" @click="editor.startEditing"><PenLine :size="14" aria-hidden="true" />{{ editor.state.status === 'submitted' ? '继续编辑当前稿' : '开始作者编辑' }}</button>
        <template v-else>
          <button v-if="editor.state.status === 'conflict'" type="button" @click="editor.restoreRemote"><RotateCcw :size="14" aria-hidden="true" />恢复服务器版本</button>
          <button v-if="editor.state.status === 'conflict' || editor.state.status === 'stale'" type="button" @click="editor.copyBuffer"><Clipboard :size="14" aria-hidden="true" />复制我的内容</button>
          <button type="button" @click="editor.compare"><FileDiff :size="14" aria-hidden="true" />{{ editor.state.mode === 'comparing' ? '返回编辑' : '手工对照' }}</button>
          <button type="button" :disabled="editor.state.status === 'conflict'" @click="editor.discard"><Trash2 :size="14" aria-hidden="true" />丢弃草稿</button>
          <button class="author-submit" type="button" :disabled="!editor.canSubmit.value" @click="editor.submit"><Send :size="14" aria-hidden="true" />{{ editor.state.submitting ? '正在提交并审阅…' : '提交作者修改' }}</button>
        </template>
      </div>
    </footer>
  </section>
</template>
