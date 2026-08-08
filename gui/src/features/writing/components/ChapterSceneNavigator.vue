<script setup lang="ts">
import { computed } from 'vue'
import { BookMarked, CircleDot, History } from 'lucide-vue-next'
import type {
  ChapterNavigationItem,
  PresentedTaskHistoryItem,
  WritingCoordinate,
} from '../model/writingWorkspacePresenter'

const props = defineProps<{
  chapters: ChapterNavigationItem[]
  selected: WritingCoordinate | null
  tasks: PresentedTaskHistoryItem[]
}>()
const emit = defineEmits<{
  selectCoordinate: [coordinate: WritingCoordinate]
  selectTask: [taskId: string]
}>()

const volumes = computed(() => {
  const grouped = new Map<number, ChapterNavigationItem[]>()
  for (const chapter of props.chapters) {
    const rows = grouped.get(chapter.volume) || []
    rows.push(chapter)
    grouped.set(chapter.volume, rows)
  }
  return [...grouped.entries()].map(([volume, chapters]) => ({ volume, chapters }))
})

const isChapterSelected = (chapter: ChapterNavigationItem) => props.selected?.volume === chapter.volume
  && props.selected?.chapter === chapter.chapter
const isSceneSelected = (chapter: ChapterNavigationItem, scene: number) => isChapterSelected(chapter)
  && props.selected?.scene === scene
const selectChapter = (chapter: ChapterNavigationItem) => emit('selectCoordinate', {
  volume: chapter.volume,
  chapter: chapter.chapter,
})
</script>

<template>
  <aside class="writing-tree" aria-label="卷、章和场景导航">
    <header class="workspace-panel-header">
      <span class="workspace-panel-kicker"><BookMarked :size="14" aria-hidden="true" />作品结构</span>
      <strong>卷 / 章 / 场景</strong>
    </header>

    <nav class="chapter-tree" aria-label="章节目录">
      <section v-for="volume in volumes" :key="volume.volume" class="chapter-volume">
        <h2>第 {{ volume.volume }} 卷</h2>
        <div v-for="chapter in volume.chapters" :key="chapter.key" class="chapter-node">
          <button
            type="button"
            class="chapter-button"
            :class="{ 'is-selected': isChapterSelected(chapter) }"
            :aria-current="isChapterSelected(chapter) ? 'page' : undefined"
            @click="selectChapter(chapter)"
          >
            <span>{{ chapter.label }}</span>
            <small>{{ chapter.displayStatus }}</small>
          </button>
          <div v-if="chapter.scenes.length" class="scene-list" aria-label="场景">
            <button
              v-for="scene in chapter.scenes"
              :key="scene"
              type="button"
              class="scene-button"
              :class="{ 'is-selected': isSceneSelected(chapter, scene) }"
              :aria-pressed="isSceneSelected(chapter, scene)"
              @click="emit('selectCoordinate', { volume: chapter.volume, chapter: chapter.chapter, scene })"
            >
              <CircleDot :size="12" aria-hidden="true" />场景 {{ scene }}
            </button>
          </div>
        </div>
      </section>
    </nav>

    <section v-if="tasks.length" class="task-history" aria-labelledby="task-history-title">
      <h2 id="task-history-title"><History :size="13" aria-hidden="true" />任务记录</h2>
      <button
        v-for="task in tasks"
        :key="task.taskId"
        type="button"
        :class="{ 'is-active': task.isActive }"
        @click="emit('selectTask', task.taskId)"
      >
        <span>{{ task.label }}</span>
        <small>{{ task.isActive ? '当前候选' : '只读历史' }}</small>
      </button>
    </section>
  </aside>
</template>
