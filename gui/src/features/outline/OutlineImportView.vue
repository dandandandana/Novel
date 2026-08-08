<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { useRoute } from 'vue-router'
import { AlertTriangle, CheckCircle2, FileDiff, ListTree, LoaderCircle, Save, ScanSearch, ShieldCheck } from 'lucide-vue-next'
import { useGuiCompositionRoot } from '../../app/compositionRoot'
import type { JsonObject, OutlineEditableProposalDocumentView, OutlineEditableProposalView, OutlineImportSnapshotView, ProposalAnalysisRequest } from '../../services/generated/contracts'

type Doc = OutlineEditableProposalDocumentView
const route = useRoute(), { outline } = useGuiCompositionRoot()
const storyId = computed(() => String(route.params.storyId)), timelineId = computed(() => String(route.params.timelineId)), importId = computed(() => String(route.params.importId))
const scope = computed(() => ({ kind: 'story', story_id: storyId.value, timeline_id: timelineId.value }))
const snapshot = ref<OutlineImportSnapshotView | null>(null), proposal = ref<OutlineEditableProposalView | null>(null), preview = ref<JsonObject | null>(null)
const docs = ref<Doc[]>([]), busy = ref(false), error = ref(''), dirty = ref(false)
const commands = computed(() => new Set((snapshot.value?.actions || []).filter(a => a.enabled).map(a => a.command)))
const rows = computed(() => Array.isArray(preview.value?.documents) ? preview.value!.documents as Array<Record<string, unknown>> : [])
const command = (name: string) => commands.value.has(name)
const id = () => `outline-ui-${crypto.randomUUID()}`
async function load() {
  busy.value = true; error.value = ''
  try {
    snapshot.value = await outline.getSnapshot(importId.value, scope.value)
    if (snapshot.value.proposal_sha256) {
      proposal.value = await outline.getProposal(importId.value, scope.value)
      docs.value = JSON.parse(JSON.stringify(proposal.value.documents || [])) as Doc[]
    }
    if (snapshot.value.preview_sha256) preview.value = await outline.getPreview(importId.value, scope.value)
  } catch (caught) { error.value = caught instanceof Error ? caught.message : '无法读取 Outline Proposal。' }
  finally { busy.value = false }
}
async function run(action: 'analyze'|'retry'|'save'|'validate'|'confirm') {
  if (!snapshot.value) return
  busy.value = true; error.value = ''
  try {
    const analysisRequest: ProposalAnalysisRequest = {
      command_id: id(), target_scope: scope.value, expected_snapshot_token: snapshot.value.snapshot_token,
    }
    if (action === 'analyze') snapshot.value = await outline.analyze(importId.value, analysisRequest)
    if (action === 'retry') snapshot.value = await outline.retry(importId.value, { ...analysisRequest, command_id: id() })
    if (action === 'save') snapshot.value = await outline.updateProposal(importId.value, {
      command_id: id(), target_scope: scope.value, expected_snapshot_token: snapshot.value.snapshot_token,
      documents: docs.value,
    }); dirty.value = false
    if (action === 'validate') snapshot.value = await outline.validate(importId.value, { command_id: id(), target_scope: scope.value })
    if (action === 'confirm') snapshot.value = await outline.confirm(importId.value, {
      command_id: id(), target_scope: scope.value, expected_snapshot_token: snapshot.value.snapshot_token,
      approved_plan_sha256: snapshot.value.plan_sha256 || '', documents: rows.value.map(row => ({ proposal_document_id: String(row.proposal_document_id), normalized_document_sha256: String(row.normalized_document_sha256) })),
    })
    await load()
  } catch (caught) { error.value = caught instanceof Error ? caught.message : 'Outline 操作失败。' }
  finally { busy.value = false }
}
function changed() { dirty.value = true; preview.value = null }
function operationChanged(doc: Doc) {
  if (doc.operation_intention === 'replace' && !doc.version_intention) doc.version_intention = 'auto_increment'
  if (doc.operation_intention === 'add') doc.version_intention = null
  changed()
}
function contentText(doc: Doc) { return JSON.stringify(doc.content, null, 2) }
function setContent(doc: Doc, value: string) { try { doc.content = JSON.parse(value) as Doc['content']; changed() } catch { error.value = '大纲正文必须是合法 JSON。' } }
onMounted(load)
</script>
<template>
  <section class="outline-proposal-page" aria-labelledby="outline-proposal-title">
    <header class="outline-proposal-header"><div><p class="entry-kicker"><ListTree :size="14" /> Outline proposal</p><h1 id="outline-proposal-title">大纲建议</h1><p>所有编辑都停留在 Proposal；只有检查后的精确计划可以交给 Outline Core 发布。</p></div><span>{{ snapshot?.state || '读取中' }}</span></header>
    <div v-if="error" class="outline-banner" role="alert"><AlertTriangle :size="18" /><p>{{ error }}</p><button @click="load">重新读取</button></div>
    <div v-if="busy && !snapshot" class="entry-state-panel"><LoaderCircle class="entry-spin" :size="24" /><h2>正在读取交互状态</h2></div>
    <div v-else-if="snapshot" class="outline-proposal-workspace">
      <aside class="outline-steps"><h2>正式流程</h2><ol><li :data-done="!!snapshot.proposal_sha256">1 <span>AI Proposal</span></li><li :data-done="!!snapshot.validation_sha256">2 <span>确定性检查</span></li><li :data-done="!!snapshot.preview_sha256">3 <span>Current → Proposed</span></li><li :data-done="!!snapshot.verification_sha256">4 <span>发布验证</span></li></ol><button v-if="command('analyze_outline_import')" :disabled="busy" @click="run('analyze')"><ScanSearch :size="15" />分析上传内容</button></aside>
      <button v-if="command('retry_analysis')" :disabled="busy" @click="run('retry')"><ScanSearch :size="15" />重新分析</button>
      <main class="outline-proposal-editor">
        <header><h2>层级与坐标</h2><span v-if="dirty">内容已修改，需要保存并重新检查</span></header>
        <article v-for="doc in docs" :key="doc.proposal_document_id" class="outline-doc-card">
          <label><input v-model="doc.included" type="checkbox" @change="changed" />包含此文档</label>
          <div class="outline-fields"><label>标题<input v-model="doc.title" @input="changed" /></label><label>层级<select v-model="doc.level" @change="changed"><option v-for="level in ['series','volume','chapter','scene']" :key="level">{{ level }}</option></select></label><label>操作<select v-model="doc.operation_intention" @change="operationChanged(doc)"><option value="add">新增</option><option value="replace">替换</option></select></label><label v-if="doc.operation_intention === 'replace'">版本策略<select v-model="doc.version_intention" @change="changed"><option value="auto_increment">自动递增新版本</option></select></label><label>卷<input v-model.number="doc.coordinate_intention.volume" type="number" min="0" @input="changed" /></label><label>章<input v-model.number="doc.coordinate_intention.chapter" type="number" min="0" @input="changed" /></label><label>场景<input v-model.number="doc.coordinate_intention.scene" type="number" min="0" @input="changed" /></label></div>
          <label>大纲正文<textarea :value="contentText(doc)" @input="setContent(doc, ($event.target as HTMLTextAreaElement).value)" /></label>
        </article>
        <div v-if="!docs.length" class="outline-empty"><ListTree :size="24" /><p>{{ command('analyze_outline_import') ? '先分析上传内容生成可编辑 Proposal。' : '当前 Proposal 没有文档。' }}</p></div>
        <footer><button v-if="command('update_outline_proposal')" :disabled="busy || !dirty" @click="run('save')"><Save :size="15" />保存 Proposal</button><button v-if="command('validate_outline_proposal')" :disabled="busy || dirty" @click="run('validate')"><ShieldCheck :size="15" />检查并生成 Diff</button></footer>
      </main>
      <aside class="outline-preview"><header><FileDiff :size="17" /><div><h2>影响预览</h2><p>Current → Proposed</p></div></header><article v-for="row in rows" :key="String(row.proposal_document_id)"><strong>{{ row.resolved_level }} · {{ row.operation }}</strong><p>{{ row.current_version || '无当前版本' }} → {{ row.proposed_version }}</p><pre>{{ (row.diff as any)?.unified || '无正文差异' }}</pre></article><div v-if="!rows.length" class="outline-empty"><p>检查通过后显示精确版本与 Diff。</p></div><button v-if="command('confirm_outline_import')" :disabled="busy || dirty || !rows.length" @click="run('confirm')"><CheckCircle2 :size="15" />精确确认并发布</button></aside>
    </div>
  </section>
</template>
