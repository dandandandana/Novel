<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { AlertTriangle, BookOpenCheck, ChevronRight, FilePenLine, Layers3, LoaderCircle, RotateCcw } from 'lucide-vue-next'
import { useGuiCompositionRoot } from '../../app/compositionRoot'
import type { FormalOutlineDocumentView, FormalOutlineReadView } from '../../services/generated/contracts'

const route = useRoute()
const router = useRouter()
const { outline } = useGuiCompositionRoot()
const model = ref<FormalOutlineReadView | null>(null)
const selected = ref<FormalOutlineDocumentView | null>(null)
const loading = ref(true)
const creating = ref(false)
const error = ref('')
const storyId = computed(() => String(route.params.storyId || ''))
const timelineId = computed(() => String(route.params.timelineId || ''))
const scope = computed(() => ({ kind: 'story', story_id: storyId.value, timeline_id: timelineId.value }))
const editAction = computed(() => model.value?.actions.find(action => action.command === 'create_outline_edit_proposal' && action.enabled))

function chooseInitial(view: FormalOutlineReadView) {
  selected.value = view.hierarchy.series[0]
    || view.hierarchy.volumes[0]?.document
    || view.hierarchy.orphan_chapters[0]?.document
    || view.hierarchy.orphan_scenes[0]
    || null
}

async function load() {
  loading.value = true
  error.value = ''
  try {
    const view = await outline.getFormalOutline(scope.value)
    model.value = view
    chooseInitial(view)
  } catch (caught) {
    error.value = caught instanceof Error ? caught.message : '无法读取正式大纲。'
  } finally {
    loading.value = false
  }
}

async function createProposal() {
  if (!model.value || !editAction.value || creating.value) return
  creating.value = true
  error.value = ''
  try {
    const snapshot = await outline.createEditProposal({
      command_id: `outline-edit-${crypto.randomUUID()}`,
      target_scope: scope.value,
      expected_outline_snapshot_token: model.value.outline_snapshot_token,
    })
    await router.push(`/projects/${encodeURIComponent(storyId.value)}/${encodeURIComponent(timelineId.value)}/import/outline/${encodeURIComponent(snapshot.import_id)}`)
  } catch (caught) {
    error.value = caught instanceof Error ? caught.message : '无法创建大纲编辑 Proposal。'
  } finally {
    creating.value = false
  }
}

const contentText = computed(() => selected.value ? JSON.stringify(selected.value.content, null, 2) : '')
onMounted(load)
</script>

<template>
  <section class="formal-outline-panel" aria-labelledby="formal-outline-title" :aria-busy="loading || creating">
    <header class="formal-outline-header">
      <div><p>Formal Outline</p><h2 id="formal-outline-title">正式大纲</h2><span v-if="model">{{ model.document_count }} 份权威文档</span></div>
      <button v-if="editAction" type="button" :disabled="creating" @click="createProposal">
        <LoaderCircle v-if="creating" class="entry-spin" :size="15" aria-hidden="true" />
        <FilePenLine v-else :size="15" aria-hidden="true" />
        {{ creating ? '正在创建 Proposal…' : editAction.label }}
      </button>
    </header>

    <div v-if="error" class="formal-outline-error" role="alert">
      <AlertTriangle :size="18" aria-hidden="true" /><span>{{ error }}</span>
      <button type="button" @click="load"><RotateCcw :size="14" aria-hidden="true" />重新读取</button>
    </div>
    <div v-if="loading" class="formal-outline-state" role="status"><LoaderCircle class="entry-spin" :size="22" aria-hidden="true" /><span>正在读取权威层级…</span></div>
    <div v-else-if="model && model.document_count" class="formal-outline-body">
      <nav class="formal-outline-tree" aria-label="正式大纲层级">
        <section v-if="model.hierarchy.series.length" aria-labelledby="outline-series-label">
          <h3 id="outline-series-label"><Layers3 :size="14" aria-hidden="true" />系列</h3>
          <button v-for="document in model.hierarchy.series" :key="document.document_id" type="button" :aria-current="selected?.document_id === document.document_id ? 'true' : undefined" @click="selected = document">
            <span>{{ document.title }}</span><small>v{{ document.version }}</small>
          </button>
        </section>
        <section v-for="volume in model.hierarchy.volumes" :key="volume.document.document_id" class="outline-tree-volume">
          <button type="button" :aria-current="selected?.document_id === volume.document.document_id ? 'true' : undefined" @click="selected = volume.document">
            <ChevronRight :size="13" aria-hidden="true" /><span>{{ volume.document.title }}</span><small>v{{ volume.document.version }}</small>
          </button>
          <div v-for="chapter in volume.chapters" :key="chapter.document.document_id" class="outline-tree-chapter">
            <button type="button" :aria-current="selected?.document_id === chapter.document.document_id ? 'true' : undefined" @click="selected = chapter.document">
              <ChevronRight :size="12" aria-hidden="true" /><span>{{ chapter.document.title }}</span><small>v{{ chapter.document.version }}</small>
            </button>
            <button v-for="scene in chapter.scenes" :key="scene.document_id" class="outline-tree-scene" type="button" :aria-current="selected?.document_id === scene.document_id ? 'true' : undefined" @click="selected = scene">
              <span>{{ scene.title }}</span><small>v{{ scene.version }}</small>
            </button>
          </div>
        </section>
        <section v-if="model.hierarchy.orphan_chapters.length || model.hierarchy.orphan_scenes.length" aria-labelledby="outline-unlinked-label">
          <h3 id="outline-unlinked-label">服务端标记的未关联节点</h3>
          <button v-for="chapter in model.hierarchy.orphan_chapters" :key="chapter.document.document_id" type="button" @click="selected = chapter.document"><span>{{ chapter.document.title }}</span><small>v{{ chapter.document.version }}</small></button>
          <button v-for="scene in model.hierarchy.orphan_scenes" :key="scene.document_id" type="button" @click="selected = scene"><span>{{ scene.title }}</span><small>v{{ scene.version }}</small></button>
        </section>
      </nav>

      <article v-if="selected" class="formal-outline-detail">
        <header><div><p>{{ selected.level }}</p><h3>{{ selected.title }}</h3></div><span>v{{ selected.version }} · {{ selected.status }}</span></header>
        <dl><template v-for="(value, key) in selected.coordinate" :key="key"><dt>{{ key }}</dt><dd>{{ value }}</dd></template></dl>
        <pre>{{ contentText }}</pre>
      </article>
    </div>
    <div v-else-if="model" class="formal-outline-state formal-outline-empty">
      <BookOpenCheck :size="22" aria-hidden="true" /><strong>当前时间线没有正式大纲</strong><span>界面不会从文件路径或候选内容推断层级。</span>
    </div>
  </section>
</template>
