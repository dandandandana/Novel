<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { useRoute } from 'vue-router'
import {
  AlertTriangle, ArrowDownToLine, BookOpenCheck, CheckCircle2, FileDiff,
  GitMerge, LoaderCircle, Save, ScanSearch, ShieldCheck, Wand2, XCircle,
} from 'lucide-vue-next'
import ConfirmDialog from '../../components/ConfirmDialog.vue'
import { useGuiCompositionRoot } from '../../app/compositionRoot'
import type {
  KnowledgeImportPreviewView,
  KnowledgeEditableProposalDocumentView,
  KnowledgeEditableProposalView,
  KnowledgeImportSnapshotView,
  KnowledgeImportValidationView,
  KnowledgeImportVerificationView,
  ProposalAnalysisRequest,
} from '../../services/generated/contracts'

type ConfirmCommand = 'confirm_reference_import' | 'approve_knowledge_publish'
type KnowledgeImportSnapshotWithAnalysis = KnowledgeImportSnapshotView & {
  analysis_available?: boolean | null
  analysis_unavailable_reason?: string | null
}

const route = useRoute()
const { knowledge } = useGuiCompositionRoot()
const storyId = computed(() => String(route.params.storyId))
const timelineId = computed(() => String(route.params.timelineId))
const importId = computed(() => String(route.params.importId))
const scope = computed(() => ({ kind: 'story', story_id: storyId.value, timeline_id: timelineId.value }))
const snapshot = ref<KnowledgeImportSnapshotWithAnalysis | null>(null)
const proposal = ref<KnowledgeEditableProposalView | null>(null)
const validation = ref<KnowledgeImportValidationView | null>(null)
const preview = ref<KnowledgeImportPreviewView | null>(null)
const verification = ref<KnowledgeImportVerificationView | null>(null)
const documents = ref<KnowledgeEditableProposalDocumentView[]>([])
const busy = ref(false)
const error = ref('')
const dirty = ref(false)
const confirmCommand = ref<ConfirmCommand | null>(null)
const splitOffsets = ref<Record<string, number>>({})

const actions = computed(() => (snapshot.value?.actions || []).filter(action => action.enabled))
const action = (command: string) => actions.value.find(item => item.command === command)
const analysisAction = computed(() => snapshot.value?.actions.find(item => item.command === 'analyze_import'))
const analysisAvailable = computed(() => {
  if (!snapshot.value || snapshot.value.state !== 'STAGED') return true
  return typeof snapshot.value.analysis_available === 'boolean'
    ? snapshot.value.analysis_available
    : Boolean(analysisAction.value?.enabled)
})
const analysisUnavailableReason = computed(() => snapshot.value?.analysis_unavailable_reason || 'Proposal model is not configured for this session.')
const editable = computed(() => Boolean(action('update_proposal')))
const commandId = (name: string) => `knowledge-ui-${name}-${crypto.randomUUID()}`
const progress = computed(() => [
  { label: 'AI Proposal', done: Boolean(snapshot.value?.proposal_sha256) },
  { label: '确定性检查', done: Boolean(snapshot.value?.validation_sha256) },
  { label: '版本与冲突预览', done: Boolean(snapshot.value?.preview_sha256) },
  { label: '发布与检索验证', done: Boolean(snapshot.value?.verification_sha256) },
])
const clone = <T>(value: T): T => JSON.parse(JSON.stringify(value)) as T

async function load() {
  busy.value = true
  error.value = ''
  try {
    snapshot.value = await knowledge.getSnapshot(importId.value, scope.value)
    proposal.value = snapshot.value.proposal_sha256
      ? await knowledge.getProposal(importId.value, scope.value)
      : null
    documents.value = proposal.value
      ? clone(proposal.value.documents)
      : []
    splitOffsets.value = {}
    validation.value = snapshot.value.validation_sha256
      ? await knowledge.getValidation(importId.value, scope.value)
      : null
    preview.value = snapshot.value.preview_sha256
      ? await knowledge.getPreview(importId.value, scope.value)
      : null
    verification.value = snapshot.value.verification_sha256
      ? await knowledge.getResult(importId.value, scope.value)
      : null
    dirty.value = false
  } catch (caught) {
    error.value = caught instanceof Error ? caught.message : '无法读取 Knowledge Import。'
  } finally {
    busy.value = false
  }
}

async function run(command: 'analyze_import' | 'retry_analysis' | 'update_proposal' | 'validate_proposal' | 'cancel_import') {
  if (!snapshot.value || busy.value) return
  busy.value = true
  error.value = ''
  try {
    const request = { command_id: commandId(command), target_scope: scope.value }
    const analysisRequest: ProposalAnalysisRequest = { ...request, expected_snapshot_token: snapshot.value.snapshot_token }
    if (command === 'analyze_import') await knowledge.analyze(importId.value, analysisRequest)
    if (command === 'retry_analysis') await knowledge.retry(importId.value, analysisRequest)
    if (command === 'update_proposal') {
      if (!proposal.value) return
      await knowledge.updateProposal(importId.value, {
        ...request, expected_snapshot_token: snapshot.value.snapshot_token,
        documents: documents.value.map(document => ({
          proposal_document_id: document.proposal_document_id,
          title: document.title,
          knowledge_kind: document.knowledge_kind,
          entity: document.entity,
          normalized_content: document.normalized_content,
          document_key_intention: document.document_key_intention,
          version_intention: document.version_intention,
          retrieval_queries: document.retrieval_queries,
          included: document.included,
        })),
      })
    }
    if (command === 'validate_proposal') await knowledge.validate(importId.value, request)
    if (command === 'cancel_import') await knowledge.cancel(importId.value, request)
    await load()
  } catch (caught) {
    error.value = caught instanceof Error ? caught.message : 'Knowledge Import 操作失败。'
  } finally {
    busy.value = false
  }
}

const repairableCount = computed(() => {
  const items = preview.value?.structural_conflicts || []
  return items.filter(item => typeof item === 'object' && item !== null && (item as Record<string, unknown>).repairable === true).length
})

async function repairConflicts() {
  if (!snapshot.value || busy.value || dirty.value) return
  busy.value = true
  error.value = ''
  try {
    const request = { command_id: commandId('repair_structural_conflicts'), target_scope: scope.value }
    await knowledge.repairStructuralConflicts(importId.value, request)
    await knowledge.validate(importId.value, { command_id: commandId('validate_proposal'), target_scope: scope.value })
    await load()
  } catch (caught) {
    error.value = caught instanceof Error ? caught.message : '一键补全格式失败。'
  } finally {
    busy.value = false
  }
}


function changed() {
  dirty.value = true
  validation.value = null
  preview.value = null
  verification.value = null
}

function optionChanged(document: KnowledgeEditableProposalDocumentView) {
  const option = proposal.value?.knowledge_kind_options.find(item => item.knowledge_kind === document.knowledge_kind)
  document.proposed_document_type = option?.document_type || null
  changed()
}

function contentText(document: KnowledgeEditableProposalDocumentView): string {
  return typeof document.normalized_content === 'string'
    ? document.normalized_content
    : JSON.stringify(document.normalized_content, null, 2)
}

function setContent(document: KnowledgeEditableProposalDocumentView, value: string) {
  try { document.normalized_content = JSON.parse(value) }
  catch { document.normalized_content = value }
  changed()
}

function setQueries(document: KnowledgeEditableProposalDocumentView, value: string) {
  document.retrieval_queries = value.split('\n').map(item => item.trim()).filter(Boolean)
  changed()
}

function rememberSplitOffset(document: KnowledgeEditableProposalDocumentView, event: Event) {
  const target = event.target as HTMLTextAreaElement
  splitOffsets.value[document.proposal_document_id] = Array.from(target.value.slice(0, target.selectionStart)).length
}

async function splitDocument(document: KnowledgeEditableProposalDocumentView) {
  if (!snapshot.value || busy.value || dirty.value || typeof document.normalized_content !== 'string') return
  const length = Array.from(document.normalized_content).length
  const selected = splitOffsets.value[document.proposal_document_id]
  const splitOffset = selected > 0 && selected < length ? selected : Math.floor(length / 2)
  if (splitOffset <= 0 || splitOffset >= length) {
    error.value = '资料正文太短，无法拆分。'
    return
  }
  busy.value = true
  error.value = ''
  try {
    await knowledge.splitProposalDocument(importId.value, {
      command_id: commandId('split_proposal_document'),
      target_scope: scope.value,
      expected_snapshot_token: snapshot.value.snapshot_token,
      proposal_document_id: document.proposal_document_id,
      split_offset: splitOffset,
    })
    await load()
  } catch (caught) {
    error.value = caught instanceof Error ? caught.message : '拆分资料失败。'
  } finally {
    busy.value = false
  }
}

function mergeWithPrevious(index: number) {
  if (index < 1) return
  const previous = documents.value[index - 1]
  const current = documents.value[index]
  previous.normalized_content = `${contentText(previous).trim()}\n\n${contentText(current).trim()}`.trim()
  current.included = false
  changed()
}


function conflictId(item: unknown): string {
  if (typeof item !== 'object' || item === null) return '未知文档'
  const id = (item as Record<string, unknown>).proposal_document_id
  return typeof id === 'string' && id ? id : '未知文档'
}

function conflictText(item: unknown): string {
  if (typeof item !== 'object' || item === null) return '当前资料存在需要处理的结构冲突。'
  const record = item as Record<string, unknown>
  if (typeof record.message === 'string' && record.message) return record.message
  if (Array.isArray(record.errors)) {
    const joined = record.errors
      .map(value => (typeof value === 'string' ? value : String(value)))
      .join('；')
    if (joined) return joined
  }
  return '当前资料存在需要处理的结构冲突。'
}

function openConfirmation(command: ConfirmCommand) {
  if (!dirty.value && preview.value?.documents.length) confirmCommand.value = command
}

async function confirmPublish() {
  if (!snapshot.value || !preview.value || !confirmCommand.value || busy.value) return
  busy.value = true
  error.value = ''
  const request = {
    command_id: commandId(confirmCommand.value),
    target_scope: scope.value,
    expected_snapshot_token: snapshot.value.snapshot_token,
    approved_plan_sha256: preview.value.import_plan_sha256,
    documents: preview.value.documents.map(row => ({
      proposal_document_id: row.proposal_document_id,
      normalized_document_sha256: row.normalized_document_sha256,
    })),
  }
  try {
    if (confirmCommand.value === 'confirm_reference_import') await knowledge.confirmReference(importId.value, request)
    else await knowledge.approvePublish(importId.value, request)
    confirmCommand.value = null
    await load()
  } catch (caught) {
    error.value = caught instanceof Error ? caught.message : '精确确认失败，请重新读取当前预览。'
  } finally {
    busy.value = false
  }
}

onMounted(load)
</script>

<template>
  <section class="knowledge-import-page" aria-labelledby="knowledge-import-title">
    <header class="knowledge-import-header">
      <div>
        <p class="entry-kicker"><BookOpenCheck :size="14" aria-hidden="true" /> Knowledge proposal</p>
        <h1 id="knowledge-import-title">资料导入建议</h1>
        <p>所有拆分、合并、排除和正文修改都停留在 Proposal；精确确认前不会写入正式资料。</p>
      </div>
      <div class="knowledge-state" aria-live="polite">
        <strong>{{ snapshot?.state_label || '正在读取导入状态' }}</strong>
        <span>{{ snapshot?.state_description }}</span>
      </div>
    </header>

    <div v-if="error" class="knowledge-import-banner" role="alert">
      <AlertTriangle :size="18" aria-hidden="true" /><p>{{ error }}</p><button type="button" @click="load">重新读取</button>
    </div>
    <div v-if="snapshot?.state === 'STAGED' && !analysisAvailable" class="knowledge-import-banner knowledge-provider-unavailable" role="status">
      <AlertTriangle :size="18" aria-hidden="true" />
      <p>{{ analysisUnavailableReason }} Open the top-right settings to configure the Proposal model, then reload this status. Analysis will still start only when you click the analysis button.</p>
      <button type="button" :disabled="busy" @click="load">重新读取状态</button>
    </div>
    <div v-if="busy && !snapshot" class="entry-state-panel">
      <LoaderCircle class="entry-spin" :size="24" aria-hidden="true" /><h2>正在读取导入会话</h2>
    </div>

    <div v-else-if="snapshot" class="knowledge-import-workspace">
      <aside class="knowledge-import-steps" aria-label="资料导入进度">
        <h2>正式流程</h2>
        <ol>
          <li v-for="(step, index) in progress" :key="step.label" :data-done="step.done"><span>{{ index + 1 }}</span><strong>{{ step.label }}</strong></li>
        </ol>
        <button v-if="action('analyze_import')" type="button" :disabled="busy" @click="run('analyze_import')">
          <ScanSearch :size="16" aria-hidden="true" />{{ action('analyze_import')?.label }}
        </button>
        <button v-if="action('retry_analysis')" type="button" :disabled="busy" @click="run('retry_analysis')">
          <ScanSearch :size="16" aria-hidden="true" />{{ action('retry_analysis')?.label }}
        </button>
        <button v-if="action('cancel_import')" type="button" class="secondary" :disabled="busy" @click="run('cancel_import')">
          <XCircle :size="16" aria-hidden="true" />{{ action('cancel_import')?.label }}
        </button>
        <button v-if="(preview?.structural_conflicts || []).length > 0" type="button" :disabled="busy || dirty" @click="repairConflicts">
          <Wand2 :size="16" aria-hidden="true" />一键补全格式<template v-if="repairableCount > 0">（{{ repairableCount }} 个可自动修复）</template>
        </button>
      </aside>

      <main class="knowledge-proposal-editor">
        <header>
          <div><h2>可编辑 Proposal</h2><p>{{ documents.length }} 份候选资料</p></div>
          <span v-if="dirty">内容已修改，需要保存并重新检查</span>
        </header>

        <section v-if="validation?.errors.length" class="knowledge-validation" role="alert" aria-labelledby="knowledge-validation-title">
          <h3 id="knowledge-validation-title"><AlertTriangle :size="16" aria-hidden="true" />检查发现 {{ validation.errors.length }} 个问题</h3>
          <ul><li v-for="item in validation.errors" :key="`${item.code}-${item.field}`"><strong>{{ item.field }}</strong><span>{{ item.message }}</span></li></ul>
        </section>

        <article v-for="(document, index) in documents" :key="document.proposal_document_id" class="knowledge-document-card" :data-excluded="!document.included">
          <header>
            <label><input v-model="document.included" type="checkbox" :disabled="!editable" @change="changed" />包含此资料</label>
            <div class="knowledge-document-tools">
              <button type="button" :disabled="busy || dirty || !action('split_proposal_document') || !document.included || typeof document.normalized_content !== 'string' || Array.from(document.normalized_content).length < 2" @click="splitDocument(document)"><GitMerge :size="14" aria-hidden="true" />拆分资料</button>
              <button type="button" :disabled="!editable || index === 0 || !document.included" @click="mergeWithPrevious(index)"><GitMerge :size="14" aria-hidden="true" />合并到上一份</button>
            </div>
          </header>
          <div class="knowledge-fields">
            <label>标题<input v-model="document.title" :disabled="!editable || !document.included" @input="changed" /></label>
            <label>资料类型
              <select v-model="document.knowledge_kind" :disabled="!editable || !document.included" @change="optionChanged(document)">
                <option v-for="option in proposal?.knowledge_kind_options || []" :key="option.knowledge_kind" :value="option.knowledge_kind">{{ option.label }} · {{ option.document_type }}</option>
              </select>
            </label>
            <label>实体<input v-model="document.entity" :disabled="!editable || !document.included" @input="changed" /></label>
            <label>资料键<input v-model="document.document_key_intention" :disabled="!editable || !document.included" @input="changed" /></label>
            <label>版本意图
              <select v-model="document.version_intention" :disabled="!editable || !document.included" @change="changed">
                <option :value="null">由规划器判断</option><option value="new_version">创建新版本</option>
              </select>
            </label>
          </div>
          <label class="knowledge-content-field">资料正文<textarea :value="contentText(document)" :disabled="!editable || !document.included" @input="setContent(document, ($event.target as HTMLTextAreaElement).value)" @select="rememberSplitOffset(document, $event)" @click="rememberSplitOffset(document, $event)" @keyup="rememberSplitOffset(document, $event)" /></label>
          <label class="knowledge-query-field">检索验证语句<textarea :value="document.retrieval_queries.join('\n')" :disabled="!editable || !document.included" @input="setQueries(document, ($event.target as HTMLTextAreaElement).value)" /></label>
        </article>

        <div v-if="!documents.length" class="knowledge-import-empty">
          <ArrowDownToLine :size="26" aria-hidden="true" /><strong>尚未生成资料建议</strong><p>使用左侧服务端动作分析已上传文件。</p>
        </div>
        <footer>
          <button v-if="action('update_proposal')" type="button" :disabled="busy || !dirty" @click="run('update_proposal')"><Save :size="15" aria-hidden="true" />{{ action('update_proposal')?.label }}</button>
          <button v-if="action('validate_proposal')" type="button" :disabled="busy || dirty" @click="run('validate_proposal')"><ShieldCheck :size="15" aria-hidden="true" />{{ action('validate_proposal')?.label }}</button>
        </footer>
      </main>

      <aside class="knowledge-impact-preview">
        <header><FileDiff :size="17" aria-hidden="true" /><div><h2>影响预览</h2><p>版本、依赖、冲突与 Diff</p></div></header>
        <section v-if="preview?.structural_conflicts.length" class="knowledge-conflicts" role="alert"><h3>阻塞冲突</h3><ul><li v-for="(item, index) in preview.structural_conflicts" :key="index"><strong>{{ conflictId(item) }}</strong><span>{{ conflictText(item) }}</span></li></ul><p v-if="repairableCount > 0" class="knowledge-conflict-hint">其中 {{ repairableCount }} 个可通过左侧「一键补全格式」自动修复。</p><p v-else class="knowledge-conflict-hint">当前预览未标记可修复项，仍可点击左侧「一键补全格式」尝试自动修复；如无可修复冲突，页面会给出提示。</p></section>
        <article v-for="row in preview?.documents || []" :key="row.proposal_document_id">
          <header><strong>{{ row.title }}</strong><span>{{ row.document_type }}</span></header>
          <dl><div><dt>版本</dt><dd>{{ row.current_version || '新资料' }} → {{ row.proposed_version }}</dd></div><div><dt>版本判断</dt><dd>{{ row.duplicate_label }}</dd></div><div><dt>替代关系</dt><dd>{{ row.resolved_supersedes || '无' }}</dd></div><div><dt>检索影响</dt><dd>{{ row.index_effect_label }}</dd></div></dl>
          <ul v-if="row.semantic_conflict_advisories.length"><li v-for="(item, index) in row.semantic_conflict_advisories" :key="index">{{ item }}</li></ul>
          <pre>{{ row.diff.join('\n') || '内容无差异' }}</pre>
        </article>
        <div v-if="!preview?.documents.length" class="knowledge-import-empty"><p>确定性检查通过后显示精确版本、冲突和正文差异。</p></div>
        <section v-if="verification" class="knowledge-verification" :data-passed="verification.status === 'passed'">
          <CheckCircle2 :size="18" aria-hidden="true" /><div><strong>发布验证 {{ verification.status === 'passed' ? '通过' : '未通过' }}</strong><span>索引块 {{ verification.chunk_count }} · 跨作品泄漏 {{ verification.cross_story_leaks }}</span></div>
        </section>
        <button v-for="item in actions.filter(value => ['confirm_reference_import','approve_knowledge_publish'].includes(value.command))" :key="item.command" type="button" :class="{ danger: item.danger_level === 'danger' }" :disabled="busy || dirty || !preview?.documents.length || !!preview?.structural_conflicts.length" @click="openConfirmation(item.command as ConfirmCommand)">
          <CheckCircle2 :size="15" aria-hidden="true" />{{ item.label }}
        </button>
      </aside>
    </div>

    <ConfirmDialog
      :open="confirmCommand !== null"
      :busy="busy"
      :danger="confirmCommand === 'approve_knowledge_publish'"
      title="确认发布当前资料计划"
      :message="`将严格按当前预览发布 ${preview?.documents.length || 0} 份资料。任何内容或版本变化都会使本次确认失效。`"
      confirm-label="确认当前计划并发布"
      @close="confirmCommand = null"
      @confirm="confirmPublish"
    />
  </section>
</template>
