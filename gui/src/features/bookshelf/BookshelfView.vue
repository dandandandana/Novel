<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { AlertTriangle, ArrowRight, BookOpen, BookPlus, CheckCircle2, Clock3, LibraryBig, LoaderCircle, RefreshCw } from 'lucide-vue-next'
import { useGuiCompositionRoot } from '../../app/compositionRoot'
import { GuiApiError } from '../../services/transport/errors'
import type { ProjectInitializationTransportView } from '../../services/generated/contracts'
import CreateProjectDialog from './components/CreateProjectDialog.vue'
import { presentBookshelf, presentCreatedInitialization, type PresentedBook } from './model/projectEntryPresenter'
import { markProjectRecent, readRecentProjects } from './services/recentProjects'

const root = useGuiCompositionRoot()
const router = useRouter()
const books = ref<PresentedBook[]>([])
const recentIds = ref<string[]>([])
const loading = ref(true)
const loadError = ref('')
const createOpen = ref(false)
const mutationBusy = ref(false)
const mutationError = ref('')
const activeInitialization = ref<ProjectInitializationTransportView | null>(null)
let controller: AbortController | null = null

const sortedBooks = computed(() => [...books.value].sort((left, right) => {
  const leftRecent = recentIds.value.indexOf(left.storyId)
  const rightRecent = recentIds.value.indexOf(right.storyId)
  if (leftRecent >= 0 || rightRecent >= 0) return (leftRecent < 0 ? 999 : leftRecent) - (rightRecent < 0 ? 999 : rightRecent)
  return left.title.localeCompare(right.title, 'zh-CN')
}))
const recentBook = computed(() => recentIds.value.map((id) => books.value.find((book) => book.storyId === id && book.readyToOpen)).find(Boolean) || null)
const activeStatus = computed(() => activeInitialization.value ? presentCreatedInitialization(activeInitialization.value) : null)

function newId(prefix: string) {
  const id = globalThis.crypto?.randomUUID?.().toLowerCase() || `${Date.now().toString(36)}-${Math.random().toString(16).slice(2)}`
  return `${prefix}-${id}`
}

async function loadBooks() {
  controller?.abort()
  controller = new AbortController()
  loading.value = true
  loadError.value = ''
  try {
    books.value = presentBookshelf(await root.project.listBooks({ signal: controller.signal }))
  } catch (error) {
    if (!controller.signal.aborted) loadError.value = error instanceof Error ? error.message : '无法读取书架。'
  } finally {
    if (!controller.signal.aborted) loading.value = false
  }
}

async function openBook(book: PresentedBook) {
  if (!book.readyToOpen) return
  recentIds.value = markProjectRecent(book.storyId)
  await router.push({ name: 'project-home', params: { storyId: book.storyId } })
}

async function createProject(value: { title: string; description: string }) {
  mutationBusy.value = true
  mutationError.value = ''
  activeInitialization.value = null
  try {
    const result = await root.project.createProject({
      command_id: newId('create-project'),
      project: {
        title: value.title,
        description: value.description,
        story_id: newId('story'),
        initial_timeline_id: 'main',
        initial_timeline_name: '主时间线',
        language: 'zh-CN',
        inherit_shared: true,
      },
    })
    activeInitialization.value = result
    createOpen.value = false
    await loadBooks()
    const status = presentCreatedInitialization(result)
    if (status.ready) {
      recentIds.value = markProjectRecent(result.story_id)
      await router.push({ name: 'project-home', params: { storyId: result.story_id } })
    }
  } catch (error) {
    mutationError.value = error instanceof Error ? error.message : '作品创建未完成。'
    const initializationId = error instanceof GuiApiError
      ? String((error.presented as unknown as Record<string, unknown> | null)?.initialization_id || '')
      : ''
    if (initializationId) {
      try { activeInitialization.value = await root.project.getInitialization(initializationId) } catch { /* Keep the original error visible. */ }
      await loadBooks()
    }
  } finally {
    mutationBusy.value = false
  }
}

async function retryInitialization(book?: PresentedBook) {
  const id = book?.initialization.initializationId || activeStatus.value?.initializationId
  if (!id || mutationBusy.value) return
  mutationBusy.value = true
  mutationError.value = ''
  try {
    const result = await root.project.retryInitialization(id)
    activeInitialization.value = result
    await loadBooks()
    if (presentCreatedInitialization(result).ready) {
      recentIds.value = markProjectRecent(result.story_id)
      await router.push({ name: 'project-home', params: { storyId: result.story_id } })
    }
  } catch (error) {
    mutationError.value = error instanceof Error ? error.message : '重试未完成。'
    try { activeInitialization.value = await root.project.getInitialization(id) } catch { /* Reconciliation remains available on the next retry. */ }
    await loadBooks()
  } finally {
    mutationBusy.value = false
  }
}

onMounted(() => {
  recentIds.value = readRecentProjects()
  loadBooks()
})
onBeforeUnmount(() => controller?.abort())
</script>

<template>
  <section class="entry-page bookshelf-page" aria-labelledby="bookshelf-title">
    <header class="entry-page-header">
      <div><p class="entry-kicker">Your writing library</p><h1 id="bookshelf-title">书架</h1><p>选择一部已经准备好的作品，或创建新的小说工程。</p></div>
      <button class="entry-primary-button" type="button" @click="mutationError = ''; createOpen = true"><BookPlus :size="17" aria-hidden="true" />新建作品</button>
    </header>

    <div v-if="activeStatus" class="initialization-banner" :data-failed="activeStatus.failed" role="status" aria-live="polite">
      <LoaderCircle v-if="activeStatus.busy || mutationBusy" class="entry-spin" :size="20" aria-hidden="true" />
      <AlertTriangle v-else-if="activeStatus.failed" :size="20" aria-hidden="true" />
      <CheckCircle2 v-else :size="20" aria-hidden="true" />
      <div><strong>{{ activeStatus.message }}</strong><p>{{ mutationError || activeStatus.failureMessage || '初始化收据已经保留。' }}</p></div>
      <button v-if="activeStatus.retryAllowed" type="button" :disabled="mutationBusy" @click="retryInitialization()"><RefreshCw :size="15" aria-hidden="true" />重试初始化</button>
    </div>

    <section v-if="recentBook" class="recent-project" aria-labelledby="recent-project-title">
      <div><p class="entry-kicker"><Clock3 :size="13" aria-hidden="true" />Recent</p><h2 id="recent-project-title">继续最近的作品</h2></div>
      <button type="button" @click="openBook(recentBook)"><span><strong>{{ recentBook.title }}</strong><small>{{ recentBook.summaryLine }}</small></span><ArrowRight :size="18" aria-hidden="true" /></button>
    </section>

    <div v-if="loading" class="entry-loading-grid" role="status" aria-label="正在读取书架">
      <div v-for="index in 3" :key="index" class="entry-skeleton" aria-hidden="true" />
    </div>
    <section v-else-if="loadError" class="entry-state-panel" role="alert">
      <AlertTriangle :size="25" aria-hidden="true" /><h2>无法读取书架</h2><p>{{ loadError }}</p><button type="button" @click="loadBooks"><RefreshCw :size="15" aria-hidden="true" />重新读取</button>
    </section>
    <section v-else-if="!books.length" class="entry-state-panel" aria-labelledby="empty-bookshelf-title">
      <LibraryBig :size="28" aria-hidden="true" /><h2 id="empty-bookshelf-title">书架还是空的</h2><p>创建第一部作品后，系统会先完成初始化和验证，再开放创作入口。</p><button class="entry-primary-button" type="button" @click="createOpen = true"><BookPlus :size="16" aria-hidden="true" />创建第一部作品</button>
    </section>
    <section v-else aria-labelledby="all-projects-title">
      <div class="entry-section-heading"><div><p class="entry-kicker">All projects</p><h2 id="all-projects-title">全部作品</h2></div><span>{{ books.length }} 部</span></div>
      <div class="book-grid">
        <article v-for="book in sortedBooks" :key="book.storyId" class="book-entry-card" :data-ready="book.readyToOpen">
          <div class="book-entry-card__mark"><BookOpen :size="24" aria-hidden="true" /></div>
          <div class="book-entry-card__body">
            <span class="entry-status" :data-tone="book.initialization.failed ? 'warning' : book.readyToOpen ? 'success' : 'neutral'">
              <CheckCircle2 v-if="book.readyToOpen" :size="13" aria-hidden="true" />
              <AlertTriangle v-else-if="book.initialization.failed" :size="13" aria-hidden="true" />
              <LoaderCircle v-else class="entry-spin" :size="13" aria-hidden="true" />
              {{ book.initialization.message }}
            </span>
            <h3>{{ book.title }}</h3><p>{{ book.initialization.failureMessage || book.description }}</p>
            <small>{{ book.summaryStale ? '摘要可能已过期 · ' : '' }}{{ book.summaryLine }}</small>
          </div>
          <div class="book-entry-card__actions">
            <button v-if="book.readyToOpen" type="button" @click="openBook(book)">打开作品<ArrowRight :size="15" aria-hidden="true" /></button>
            <button v-else-if="book.initialization.retryAllowed" type="button" :disabled="mutationBusy" @click="retryInitialization(book)"><RefreshCw :size="15" aria-hidden="true" />重试初始化</button>
            <span v-else>完成验证后可打开</span>
          </div>
        </article>
      </div>
    </section>
  </section>

  <CreateProjectDialog v-if="createOpen" :busy="mutationBusy" :error="mutationError" @close="createOpen = false" @create="createProject" />
</template>
