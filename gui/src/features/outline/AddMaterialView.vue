<script setup lang="ts">
import { computed, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { BookOpenCheck, FileUp, ListTree, LoaderCircle, ShieldCheck } from 'lucide-vue-next'
import { useGuiCompositionRoot } from '../../app/compositionRoot'

type ImportMode = 'outline' | 'knowledge'

const route = useRoute()
const router = useRouter()
const { outline, knowledge } = useGuiCompositionRoot()
const storyId = computed(() => String(route.params.storyId))
const timelineId = computed(() => String(route.params.timelineId))
const files = ref<Record<ImportMode, File | null>>({ outline: null, knowledge: null })
const busyMode = ref<ImportMode | null>(null)
const errors = ref<Record<ImportMode, string>>({ outline: '', knowledge: '' })
const scope = computed(() => ({ kind: 'story', story_id: storyId.value, timeline_id: timelineId.value }))

function choose(mode: ImportMode, event: Event) {
  files.value[mode] = (event.target as HTMLInputElement).files?.[0] || null
  errors.value[mode] = ''
}

async function submit(mode: ImportMode) {
  const file = files.value[mode]
  if (!file || busyMode.value) return
  busyMode.value = mode
  errors.value[mode] = ''
  try {
    const commandId = `${mode}-upload-${crypto.randomUUID()}`
    const value = mode === 'outline'
      ? await outline.createUpload({ commandId, scope: scope.value, file })
      : await knowledge.createUpload({ commandId, scope: scope.value, file })
    await router.push(`/projects/${storyId.value}/${timelineId.value}/import/${mode}/${encodeURIComponent(value.import_id)}`)
  } catch (caught) {
    errors.value[mode] = caught instanceof Error ? caught.message : '无法安全接收文件，请重试。'
  } finally {
    busyMode.value = null
  }
}
</script>

<template>
  <section class="outline-entry-page" aria-labelledby="add-material-title">
    <header>
      <div>
        <p class="entry-kicker"><FileUp :size="14" aria-hidden="true" /> Add material</p>
        <h1 id="add-material-title">添加资料</h1>
        <p>文件先进入隔离上传区，再由对应领域生成可编辑 Proposal；上传不会直接修改正式资料。</p>
      </div>
    </header>

    <div class="material-mode-grid">
      <form class="outline-upload-card" @submit.prevent="submit('outline')">
        <span><ListTree :size="28" aria-hidden="true" /></span>
        <div><h2>Outline Import</h2><p>导入大纲层级与坐标，进入验证、Current → Proposed Diff 和精确确认。</p></div>
        <label for="outline-file">选择大纲文件</label>
        <input id="outline-file" type="file" accept=".yaml,.yml,.md,.txt,text/*" @change="choose('outline', $event)" />
        <p v-if="files.outline" class="outline-file-name">已选择：{{ files.outline.name }}</p>
        <p v-if="errors.outline" role="alert" class="outline-inline-error">{{ errors.outline }}</p>
        <button type="submit" :disabled="!files.outline || busyMode !== null">
          <LoaderCircle v-if="busyMode === 'outline'" class="entry-spin" :size="16" aria-hidden="true" />
          <ShieldCheck v-else :size="16" aria-hidden="true" />
          {{ busyMode === 'outline' ? '正在隔离上传…' : '创建 Outline Proposal' }}
        </button>
      </form>

      <form class="outline-upload-card knowledge-upload-card" @submit.prevent="submit('knowledge')">
        <span><BookOpenCheck :size="28" aria-hidden="true" /></span>
        <div><h2>Knowledge Import</h2><p>拆分和整理人物、世界、关系、规则与风格资料，再选择 Reference 或 Canon 意图。</p></div>
        <label for="knowledge-file">选择资料文件</label>
        <input id="knowledge-file" type="file" accept=".yaml,.yml,.md,.txt,text/*" @change="choose('knowledge', $event)" />
        <p v-if="files.knowledge" class="outline-file-name">已选择：{{ files.knowledge.name }}</p>
        <p v-if="errors.knowledge" role="alert" class="outline-inline-error">{{ errors.knowledge }}</p>
        <button type="submit" :disabled="!files.knowledge || busyMode !== null">
          <LoaderCircle v-if="busyMode === 'knowledge'" class="entry-spin" :size="16" aria-hidden="true" />
          <ShieldCheck v-else :size="16" aria-hidden="true" />
          {{ busyMode === 'knowledge' ? '正在隔离上传…' : '创建 Knowledge Proposal' }}
        </button>
      </form>
    </div>
  </section>
</template>
