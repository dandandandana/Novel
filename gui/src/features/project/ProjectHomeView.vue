<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { useRoute } from 'vue-router'
import {
  AlertTriangle, ArrowRight, BookOpenCheck, CheckCircle2, Clock3, FileInput,
  LibraryBig, ListTree, LoaderCircle, PenLine, RefreshCw, ShieldCheck, Wrench,
} from 'lucide-vue-next'
import { useGuiCompositionRoot } from '../../app/compositionRoot'
import { useAppearanceController } from '../../app/preferences/appearance'
import { presentProjectHome, type PresentedProjectHome } from '../bookshelf/model/projectEntryPresenter'
import { markProjectRecent } from '../bookshelf/services/recentProjects'

const route = useRoute()
const root = useGuiCompositionRoot()
const appearance = useAppearanceController()
const model = ref<PresentedProjectHome | null>(null)
const selectedTimelineId = ref('')
const loading = ref(true)
const error = ref('')
let controller: AbortController | null = null

const storyId = computed(() => {
  const value = route.params.storyId
  return Array.isArray(value) ? value[0] : String(value || '')
})
const selectedTimeline = computed(() => model.value?.timelines.find((item) => item.timelineId === selectedTimelineId.value) || null)
const developerAllowed = computed(() => appearance.preference.value.developerUiVisible && root.authority.developerCapabilityEnabled.value)
const destinations = computed(() => {
  const timelineId = selectedTimelineId.value
  const params = { storyId: storyId.value, timelineId }
  const rows = [
    { key: 'write', label: '普通作者界面', description: '正文、大纲、审阅、Diff、作者修改与批准。', icon: PenLine, to: { name: 'write', params }, primary: true },
    { key: 'library', label: '资料库', description: '浏览已经进入正式系统的 Canon 与 Reference。', icon: LibraryBig, to: { name: 'library', params }, primary: false },
    { key: 'import', label: '添加资料', description: '上传文件并进入 Outline / Knowledge Proposal 流程。', icon: FileInput, to: { name: 'import', params }, primary: false },
  ]
  if (developerAllowed.value) rows.push({ key: 'developer', label: '开发者界面', description: '查看 Runtime、Artifact、日志、索引和事务证据。', icon: Wrench, to: { name: 'developer', params }, primary: false })
  return rows
})

async function loadHome() {
  controller?.abort()
  controller = new AbortController()
  loading.value = true
  error.value = ''
  try {
    const view = await root.project.getProjectHome(storyId.value, { signal: controller.signal })
    const presented = presentProjectHome(storyId.value, view)
    model.value = presented
    selectedTimelineId.value = presented.timelines[0]?.timelineId || ''
    markProjectRecent(storyId.value)
  } catch (caught) {
    if (!controller.signal.aborted) error.value = caught instanceof Error ? caught.message : '无法读取作品主页。'
  } finally {
    if (!controller.signal.aborted) loading.value = false
  }
}

onMounted(loadHome)
onBeforeUnmount(() => controller?.abort())
</script>

<template>
  <section class="entry-page project-home-page" aria-labelledby="project-home-title">
    <div v-if="loading" class="project-home-loading" role="status" aria-label="正在读取作品主页">
      <div class="entry-skeleton entry-skeleton--hero" aria-hidden="true" />
      <div class="entry-loading-grid"><div v-for="index in 4" :key="index" class="entry-skeleton" aria-hidden="true" /></div>
    </div>
    <section v-else-if="error" class="entry-state-panel" role="alert">
      <AlertTriangle :size="25" aria-hidden="true" /><h1>无法读取作品主页</h1><p>{{ error }}</p><button type="button" @click="loadHome"><RefreshCw :size="15" aria-hidden="true" />重新读取</button>
    </section>
    <template v-else-if="model">
      <header class="project-hero">
        <div class="project-hero__mark"><BookOpenCheck :size="28" aria-hidden="true" /></div>
        <div class="project-hero__copy"><p class="entry-kicker">Project home</p><h1 id="project-home-title">{{ model.title }}</h1><p>{{ model.description }}</p></div>
        <label class="timeline-picker" for="project-timeline"><span>当前时间线</span><select id="project-timeline" v-model="selectedTimelineId" :disabled="model.timelines.length < 2"><option v-for="timeline in model.timelines" :key="timeline.timelineId" :value="timeline.timelineId">{{ timeline.name }}</option></select></label>
      </header>

      <div v-if="!model.summaryAvailable || model.summaryStale" class="summary-freshness" :data-stale="model.summaryStale" role="status">
        <Clock3 :size="17" aria-hidden="true" />
        <div><strong>{{ model.summaryAvailable ? '作品摘要可能已过期' : '还没有已发布的作品摘要' }}</strong><p>{{ model.summaryAvailable ? '入口仍可使用；状态卡只展示最近一次正式发布的读模型。' : '不会临时打开 story DB 拼装主页，正式摘要发布后会自动显示。' }}</p></div>
      </div>

      <section class="project-overview" aria-labelledby="project-overview-title">
        <div class="entry-section-heading"><div><p class="entry-kicker">Published read model</p><h2 id="project-overview-title">作品概览</h2></div><span v-if="model.summaryUpdatedAt">更新于 {{ model.summaryUpdatedAt }}</span></div>
        <div class="project-metric-grid">
          <article v-for="metric in model.metrics" :key="metric.key" class="project-metric" :data-tone="metric.tone">
            <component :is="metric.key === 'outline' ? ListTree : metric.key === 'knowledge' ? LibraryBig : metric.key === 'writeback' ? ShieldCheck : metric.key === 'pending' ? AlertTriangle : PenLine" :size="18" aria-hidden="true" />
            <span>{{ metric.label }}</span><h3>{{ metric.value }}</h3><p>{{ metric.detail }}</p>
          </article>
        </div>
      </section>

      <section class="project-destinations" aria-labelledby="project-destinations-title">
        <div class="entry-section-heading"><div><p class="entry-kicker">Workspace modes</p><h2 id="project-destinations-title">进入工作界面</h2></div><span>{{ selectedTimeline?.name || '尚无可用时间线' }}</span></div>
        <div v-if="model.timelines.length" class="destination-grid">
          <RouterLink v-for="destination in destinations" :key="destination.key" :to="destination.to" class="destination-card" :data-primary="destination.primary">
            <span class="destination-card__icon"><component :is="destination.icon" :size="21" aria-hidden="true" /></span>
            <div><h3>{{ destination.label }}</h3><p>{{ destination.description }}</p></div><ArrowRight :size="18" aria-hidden="true" />
          </RouterLink>
        </div>
        <div v-else class="entry-state-panel entry-state-panel--compact">
          <AlertTriangle :size="22" aria-hidden="true" /><h3>没有可用时间线</h3><p>作品初始化尚未提供正式时间线，因此所有领域入口保持禁用。</p>
        </div>
        <p v-if="!developerAllowed" class="developer-entry-note"><CheckCircle2 :size="14" aria-hidden="true" />开发者入口仅在本地可见性偏好和服务端诊断能力同时开启时显示。</p>
      </section>
    </template>
  </section>
</template>
