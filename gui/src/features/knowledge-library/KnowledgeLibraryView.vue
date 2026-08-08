<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { RouterLink, useRoute } from 'vue-router'
import {
  AlertTriangle, Archive, BookOpenText, CheckCircle2, ChevronRight, Database,
  FileSearch, Filter, History, LibraryBig, Plus, RefreshCw, Search, ShieldCheck,
} from 'lucide-vue-next'
import { useGuiCompositionRoot } from '../../app/compositionRoot'
import type { KnowledgeRetrievalEvidenceView } from '../../services/generated/contracts'
import {
  presentKnowledgeDetail, presentKnowledgeLibrary,
  type KnowledgeDetailModel, type KnowledgeDocumentModel,
} from './model/knowledgeLibraryPresenter'

const route = useRoute()
const { knowledge, scopeSession } = useGuiCompositionRoot()
const storyId = computed(() => String(route.params.storyId || ''))
const timelineId = computed(() => String(route.params.timelineId || ''))
const scope = computed(() => ({ kind: 'story', story_id: storyId.value, timeline_id: timelineId.value }))

const documents = ref<KnowledgeDocumentModel[]>([])
const detail = ref<KnowledgeDetailModel | null>(null)
const selectedId = ref('')
const searchQuery = ref('')
const authorityFilter = ref('all')
const typeFilter = ref('all')
const statusFilter = ref('all')
const retrievalQuery = ref('')
const retrievalResults = ref<KnowledgeRetrievalEvidenceView[]>([])
const retrievalRan = ref(false)
const retrievalLoading = ref(false)
const retrievalError = ref('')
const loading = ref(true)
const detailLoading = ref(false)
const error = ref('')
const detailError = ref('')
let libraryAbort: AbortController | null = null
let detailAbort: AbortController | null = null

const errorMessage = (value: unknown, fallback: string) => value instanceof Error ? value.message : fallback

const types = computed(() => [...new Set(documents.value.map((item) => item.type))].sort())
const statuses = computed(() => [...new Set(documents.value.map((item) => item.status))].sort())
const filteredDocuments = computed(() => {
  const query = searchQuery.value.trim().toLocaleLowerCase()
  return documents.value.filter((item) => {
    if (authorityFilter.value !== 'all' && item.authority !== authorityFilter.value) return false
    if (typeFilter.value !== 'all' && item.type !== typeFilter.value) return false
    if (statusFilter.value !== 'all' && item.status !== statusFilter.value) return false
    if (!query) return true
    return [item.title, item.entity, item.type, item.status, item.version]
      .some((value) => value.toLocaleLowerCase().includes(query))
  })
})
const canonCount = computed(() => documents.value.filter((item) => item.authority === 'canon').length)
const referenceCount = computed(() => documents.value.length - canonCount.value)

async function loadLibrary() {
  libraryAbort?.abort()
  libraryAbort = new AbortController()
  loading.value = true
  error.value = ''
  detail.value = null
  detailError.value = ''
  try {
    scopeSession.bind({ storyId: storyId.value, timelineId: timelineId.value })
    documents.value = presentKnowledgeLibrary(await knowledge.getLibrary(scope.value, { signal: libraryAbort.signal }))
    const next = documents.value.some((item) => item.documentId === selectedId.value)
      ? selectedId.value : documents.value[0]?.documentId || ''
    selectedId.value = next
    if (next) await loadDetail(next)
  } catch (caught) {
    if (!libraryAbort.signal.aborted) error.value = errorMessage(caught, '无法读取正式资料库。')
  } finally {
    if (!libraryAbort.signal.aborted) loading.value = false
  }
}

async function loadDetail(documentId: string) {
  detailAbort?.abort()
  detailAbort = new AbortController()
  selectedId.value = documentId
  detailLoading.value = true
  detailError.value = ''
  try {
    detail.value = presentKnowledgeDetail(await knowledge.getDocument(documentId, scope.value, { signal: detailAbort.signal }))
  } catch (caught) {
    if (!detailAbort.signal.aborted) {
      detail.value = null
      detailError.value = errorMessage(caught, '无法读取资料详情。')
    }
  } finally {
    if (!detailAbort.signal.aborted) detailLoading.value = false
  }
}

async function testRetrieval() {
  const query = retrievalQuery.value.trim()
  retrievalRan.value = true
  retrievalResults.value = []
  retrievalError.value = ''
  if (!query) {
    retrievalError.value = '请输入要测试召回的内容。'
    return
  }
  retrievalLoading.value = true
  try {
    const result = await knowledge.testRetrieval(query, scope.value)
    retrievalResults.value = result.results
  } catch (caught) {
    retrievalError.value = errorMessage(caught, '检索测试失败。')
  } finally {
    retrievalLoading.value = false
  }
}

watch(filteredDocuments, (values) => {
  if (values.length && !values.some((item) => item.documentId === selectedId.value)) loadDetail(values[0].documentId)
}, { flush: 'post' })
onMounted(loadLibrary)
onBeforeUnmount(() => { libraryAbort?.abort(); detailAbort?.abort() })
</script>

<template>
  <section class="knowledge-library-page" aria-labelledby="knowledge-library-title">
    <header class="knowledge-library-header">
      <div>
        <p class="entry-kicker"><LibraryBig :size="14" aria-hidden="true" /> Formal knowledge</p>
        <h1 id="knowledge-library-title">资料库</h1>
        <p>只展示已进入正式系统的资料。Proposal、Quarantine 与未批准导入不会出现在这里。</p>
      </div>
      <div class="knowledge-library-header__summary" aria-label="资料库概览">
        <span><ShieldCheck :size="15" aria-hidden="true" /><strong>{{ canonCount }}</strong> Canon</span>
        <span><BookOpenText :size="15" aria-hidden="true" /><strong>{{ referenceCount }}</strong> Reference</span>
        <RouterLink :to="`/projects/${encodeURIComponent(storyId)}/${encodeURIComponent(timelineId)}/import`"><Plus :size="16" aria-hidden="true" />添加资料</RouterLink>
      </div>
    </header>

    <div v-if="loading" class="knowledge-library-loading" aria-label="正在读取正式资料库">
      <div class="knowledge-skeleton knowledge-skeleton--filters" /><div class="knowledge-skeleton knowledge-skeleton--list" /><div class="knowledge-skeleton knowledge-skeleton--detail" />
    </div>
    <section v-else-if="error" class="entry-state-panel" role="alert">
      <AlertTriangle :size="26" aria-hidden="true" /><h2>无法读取资料库</h2><p>{{ error }}</p>
      <button type="button" @click="loadLibrary"><RefreshCw :size="16" aria-hidden="true" />重新读取</button>
    </section>
    <section v-else-if="documents.length === 0" class="entry-state-panel">
      <Archive :size="28" aria-hidden="true" /><h2>还没有正式资料</h2><p>上传中的文件和待确认 Proposal 不会出现在资料库。确认发布后，可在这里查看正式版本。</p>
      <RouterLink class="knowledge-empty-action" :to="`/projects/${encodeURIComponent(storyId)}/${encodeURIComponent(timelineId)}/import`"><Plus :size="16" aria-hidden="true" />前往添加资料</RouterLink>
    </section>
    <div v-else class="knowledge-library-workspace">
      <aside class="knowledge-filters" aria-label="资料筛选">
        <div class="knowledge-pane-heading"><Filter :size="16" aria-hidden="true" /><div><strong>筛选</strong><span>{{ filteredDocuments.length }} / {{ documents.length }} 份</span></div></div>
        <label for="knowledge-search">搜索资料</label>
        <div class="knowledge-search"><Search :size="16" aria-hidden="true" /><input id="knowledge-search" v-model="searchQuery" type="search" placeholder="标题、实体、类型或版本" /></div>
        <label for="authority-filter">权威类型</label>
        <select id="authority-filter" v-model="authorityFilter"><option value="all">全部权威类型</option><option value="canon">Canon · 正式事实</option><option value="reference">Reference · 参考材料</option></select>
        <label for="type-filter">文档类型</label>
        <select id="type-filter" v-model="typeFilter"><option value="all">全部文档类型</option><option v-for="type in types" :key="type" :value="type">{{ type }}</option></select>
        <label for="status-filter">版本状态</label>
        <select id="status-filter" v-model="statusFilter"><option value="all">全部版本状态</option><option v-for="status in statuses" :key="status" :value="status">{{ status }}</option></select>
        <p class="knowledge-scope-note"><Database :size="14" aria-hidden="true" />作用域：{{ storyId }} / {{ timelineId }}</p>
      </aside>

      <section class="knowledge-results" aria-labelledby="knowledge-results-title">
        <div class="knowledge-pane-heading"><FileSearch :size="16" aria-hidden="true" /><div><strong id="knowledge-results-title">正式资料</strong><span>搜索仅作用于当前正式列表</span></div></div>
        <div v-if="filteredDocuments.length" class="knowledge-result-list">
          <button v-for="item in filteredDocuments" :key="item.documentId" type="button" :class="{ 'is-selected': item.documentId === selectedId }" :aria-pressed="item.documentId === selectedId" @click="loadDetail(item.documentId)">
            <span class="knowledge-authority" :data-authority="item.authority">{{ item.authority === 'canon' ? 'Canon' : 'Reference' }}</span>
            <strong>{{ item.title }}</strong><small>{{ item.entity }} · {{ item.type }}</small>
            <span class="knowledge-result-meta">v{{ item.version }} · {{ item.status }}<ChevronRight :size="15" aria-hidden="true" /></span>
          </button>
        </div>
        <div v-else class="knowledge-no-results" role="status"><Search :size="22" aria-hidden="true" /><strong>没有匹配的正式资料</strong><p>调整关键词或筛选条件；待确认 Proposal 不属于搜索范围。</p></div>
      </section>

      <article class="knowledge-detail" aria-live="polite">
        <div v-if="detailLoading" class="knowledge-detail-state"><RefreshCw class="entry-spin" :size="22" aria-hidden="true" /><p>正在读取资料正文与证据…</p></div>
        <div v-else-if="detailError" class="knowledge-detail-state knowledge-detail-state--error" role="alert"><AlertTriangle :size="22" aria-hidden="true" /><strong>无法读取资料详情</strong><p>{{ detailError }}</p><button type="button" @click="loadDetail(selectedId)">重试</button></div>
        <template v-else-if="detail">
          <header class="knowledge-detail__header"><span class="knowledge-authority" :data-authority="detail.authority">{{ detail.authorityLabel }}</span><h2>{{ detail.title }}</h2><p>{{ detail.entity }} · {{ detail.type }}</p></header>
          <dl class="knowledge-metadata"><div><dt>版本</dt><dd>v{{ detail.version }}</dd></div><div><dt>状态</dt><dd>{{ detail.status }}</dd></div><div><dt>更新时间</dt><dd>{{ detail.updatedAt }}</dd></div><div><dt>来源</dt><dd>{{ detail.source }}</dd></div></dl>
          <section class="knowledge-content" aria-labelledby="knowledge-content-title"><h3 id="knowledge-content-title">正文</h3><pre>{{ detail.content }}</pre></section>
          <section class="knowledge-evidence" aria-labelledby="knowledge-evidence-title"><div><h3 id="knowledge-evidence-title"><CheckCircle2 :size="16" aria-hidden="true" />检索证据</h3><p>来自当前作用域只读索引，不包含数据库或文件路径。</p></div><ul><li><span>已进入索引</span><strong>{{ detail.retrieval.indexed ? '是' : '否' }}</strong></li><li><span>作用域一致</span><strong>{{ detail.retrieval.scopeVerified ? '是' : '否' }}</strong></li><li><span>可被正式检索</span><strong>{{ detail.retrieval.searchable ? '是' : '否' }}</strong></li></ul></section>
          <section class="knowledge-history" aria-labelledby="knowledge-history-title"><h3 id="knowledge-history-title"><History :size="16" aria-hidden="true" />版本关系</h3><ol><li v-for="version in detail.versionHistory" :key="version.documentId"><span>v{{ version.version }}</span><div><strong>{{ version.status }}</strong><small v-if="version.supersedes.length">替代 {{ version.supersedes.join('、') }}</small><small v-else>版本起点</small></div></li></ol></section>
        </template>
      </article>
    </div>
    <section class="knowledge-retrieval-test knowledge-retrieval-test--standalone" aria-labelledby="retrieval-test-title">
      <h2 id="retrieval-test-title">测试真实召回</h2>
      <p>对当前作品与时间线的正式索引执行查询；此功能独立于左侧列表过滤。</p>
      <label for="retrieval-query">检索内容</label>
      <div class="knowledge-search">
        <Search :size="16" aria-hidden="true" />
        <input id="retrieval-query" v-model="retrievalQuery" type="search" placeholder="输入希望系统召回的词句" @keydown.enter.prevent="testRetrieval" />
        <button type="button" aria-label="运行真实召回测试" :disabled="retrievalLoading" @click="testRetrieval">测试召回</button>
      </div>
      <p v-if="retrievalError" class="knowledge-retrieval-error" role="alert">{{ retrievalError }}</p>
      <p v-else-if="retrievalLoading" role="status">正在查询正式索引…</p>
      <p v-else-if="retrievalRan && retrievalResults.length === 0" role="status">没有召回匹配片段。</p>
      <ol v-else-if="retrievalResults.length" class="knowledge-retrieval-results">
        <li v-for="(item, index) in retrievalResults" :key="`${item.document_id}-${index}`">
          <strong>{{ item.title }}</strong>
          <small>{{ item.document_id }} · 相关度 {{ item.score.toFixed(3) }}</small>
          <p>{{ item.content }}</p>
        </li>
      </ol>
    </section>
  </section>
</template>
