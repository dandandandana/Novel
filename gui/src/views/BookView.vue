<script setup>
import { computed, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ArrowLeft, ArrowRight, BookMarked, ChevronDown, CircleCheck, Layers3, RefreshCw } from 'lucide-vue-next'
import BookCover from '../components/BookCover.vue'
import StatusPill from '../components/StatusPill.vue'
import { api } from '../lib/api'
import { chapterLabel, displayTitle } from '../lib/format'

const route = useRoute()
const router = useRouter()
const home = ref(null)
const chapters = ref([])
const timelineId = ref('main')
const loading = ref(true)
const error = ref('')

const grouped = computed(() => {
  const result = new Map()
  for (const chapter of chapters.value) {
    if (!result.has(chapter.volume)) result.set(chapter.volume, [])
    result.get(chapter.volume).push(chapter)
  }
  return [...result.entries()].sort((a, b) => b[0] - a[0])
})

async function load() {
  loading.value = true
  error.value = ''
  try {
    home.value = await api.book(route.params.storyId)
    timelineId.value = home.value.story.primary_timeline || home.value.timelines?.[0]?.timeline_id || 'main'
    chapters.value = (await api.chapters(route.params.storyId, timelineId.value)).chapters || []
  } catch (caught) {
    error.value = caught.message
  } finally {
    loading.value = false
  }
}

function openChapter(chapter) {
  router.push(`/book/${route.params.storyId}/chapter/${chapter.volume}/${chapter.chapter}`)
}

onMounted(load)
watch(() => route.params.storyId, load)
</script>

<template>
  <section class="book-page page-wrap">
    <button class="text-back" @click="router.push('/')"><ArrowLeft :size="16" />返回书架</button>

    <div v-if="loading" class="book-page-skeleton"><span></span><span></span><span></span></div>
    <div v-else-if="error" class="error-state"><h2>作品暂时无法打开</h2><p>{{ error }}</p><button class="button primary" @click="load"><RefreshCw :size="16" />重试</button></div>

    <template v-else-if="home">
      <header class="book-hero">
        <BookCover compact :title="displayTitle({ ...home.story, published_summary: home.published_summary })" :eyebrow="home.published_summary?.eyebrow" />
        <div class="book-hero-copy">
          <p class="eyebrow">{{ home.published_summary?.eyebrow || '作品档案' }}</p>
          <h1>{{ displayTitle({ ...home.story, published_summary: home.published_summary }) }}</h1>
          <p>{{ home.published_summary?.working_summary || '作品资料已就绪。' }}</p>
          <div class="hero-facts">
            <span><Layers3 :size="15" />{{ grouped.length }} 卷</span>
            <span><BookMarked :size="15" />{{ chapters.length }} 个章节</span>
            <span><CircleCheck :size="15" />资料已连接</span>
          </div>
        </div>
        <button v-if="chapters[0]" class="continue-card" @click="openChapter(chapters[0])">
          <span class="eyebrow">继续最近章节</span>
          <strong>{{ chapterLabel(chapters[0].volume, chapters[0].chapter) }}</strong>
          <small>{{ chapters[0].display_status }}</small>
          <ArrowRight :size="18" />
        </button>
      </header>

      <div class="directory-head">
        <div><p class="eyebrow">CHAPTER DIRECTORY</p><h2>章节目录</h2></div>
        <label class="timeline-select">世界线<select v-model="timelineId" @change="load"><option v-for="timeline in home.timelines" :key="timeline.timeline_id" :value="timeline.timeline_id">{{ timeline.name || timeline.timeline_id }}</option></select><ChevronDown :size="15" /></label>
      </div>

      <div class="volume-list">
        <section v-for="[volume, rows] in grouped" :key="volume" class="volume-section">
          <header><span>VOL. {{ String(volume).padStart(2, '0') }}</span><h3>第 {{ volume }} 卷</h3><i></i><small>{{ rows.length }} 章</small></header>
          <div class="chapter-list">
            <button v-for="row in rows" :key="row.chapter" class="chapter-row" @click="openChapter(row)">
              <span class="chapter-number">{{ String(row.chapter).padStart(2, '0') }}</span>
              <span class="chapter-title"><strong>第 {{ row.chapter }} 章</strong><small>{{ row.display_status }}</small></span>
              <StatusPill :status="row.working_status" :label="row.canonical_status === 'committed' ? '已有正式版本' : row.working_status" />
              <ArrowRight :size="17" />
            </button>
          </div>
        </section>
      </div>
    </template>
  </section>
</template>

