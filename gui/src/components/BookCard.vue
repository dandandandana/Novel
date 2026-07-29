<script setup>
import { ArrowUpRight, Clock3 } from 'lucide-vue-next'
import { useRouter } from 'vue-router'
import BookCover from './BookCover.vue'
import { displayTitle } from '../lib/format'

const props = defineProps({ book: { type: Object, required: true }, index: Number })
const router = useRouter()

function tilt(event) {
  if (matchMedia('(prefers-reduced-motion: reduce)').matches) return
  const card = event.currentTarget
  const rect = card.getBoundingClientRect()
  card.style.setProperty('--rx', `${((event.clientY - rect.top) / rect.height - 0.5) * -4}deg`)
  card.style.setProperty('--ry', `${((event.clientX - rect.left) / rect.width - 0.5) * 5}deg`)
}

function reset(event) {
  event.currentTarget.style.setProperty('--rx', '0deg')
  event.currentTarget.style.setProperty('--ry', '0deg')
}
</script>

<template>
  <article class="book-card" :style="{ '--delay': `${(index || 0) * 70}ms` }" @pointermove="tilt" @pointerleave="reset">
    <button class="book-card-hit" :aria-label="`打开《${displayTitle(book)}》`" @click="router.push(`/book/${book.story_id}`)"></button>
    <div class="book-stage">
      <BookCover :title="displayTitle(book)" :eyebrow="book.published_summary?.eyebrow" />
      <span class="book-shadow"></span>
    </div>
    <div class="book-meta">
      <p class="eyebrow">{{ book.published_summary?.eyebrow || '长篇小说' }}</p>
      <h2>{{ displayTitle(book) }}</h2>
      <p class="book-summary">{{ book.published_summary?.working_summary || '打开作品，继续你的创作。' }}</p>
      <div class="book-foot">
        <span><Clock3 :size="14" /> 第 {{ book.current_volume || '—' }} 卷 · 第 {{ book.current_chapter || '—' }} 章</span>
        <span class="open-mark"><ArrowUpRight :size="16" /></span>
      </div>
    </div>
  </article>
</template>

