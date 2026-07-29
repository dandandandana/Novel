<script setup>
import { computed, onMounted, ref } from 'vue'
import { ArrowDown, BookPlus, RefreshCw, Sparkles } from 'lucide-vue-next'
import BookCard from '../components/BookCard.vue'
import { api } from '../lib/api'

const books = ref([])
const loading = ref(true)
const error = ref('')
const greeting = computed(() => {
  const hour = new Date().getHours()
  return hour < 11 ? '早上好' : hour < 18 ? '下午好' : '晚上好'
})

async function load() {
  loading.value = true
  error.value = ''
  try {
    books.value = (await api.books()).books || []
  } catch (caught) {
    error.value = caught.message
  } finally {
    loading.value = false
  }
}

onMounted(load)
</script>

<template>
  <section class="bookshelf-page page-wrap">
    <div class="shelf-intro">
      <div>
        <p class="eyebrow"><Sparkles :size="14" /> {{ greeting }}，创作者</p>
        <h1>你的故事，<br><em>都在这里。</em></h1>
      </div>
      <div class="intro-aside">
        <p>从作品进入章节。技术状态会安静待在幕后，只有需要你处理时才出现。</p>
        <span class="scroll-hint"><ArrowDown :size="15" /> 向下浏览书架</span>
      </div>
    </div>

    <div v-if="loading" class="shelf-loading" aria-live="polite">
      <span></span><span></span><span></span>
      <p>正在整理书架…</p>
    </div>

    <div v-else-if="error" class="error-state" role="alert">
      <p class="eyebrow">连接没有建立</p>
      <h2>暂时拿不到你的书架</h2>
      <p>{{ error }}</p>
      <button class="button primary" @click="load"><RefreshCw :size="16" />再试一次</button>
    </div>

    <div v-else class="book-grid" aria-label="作品书架">
      <BookCard v-for="(book, index) in books" :key="book.story_id" :book="book" :index="index" />
      <article class="new-book-card" aria-disabled="true">
        <span class="new-book-icon"><BookPlus :size="22" /></span>
        <h2>新的作品</h2>
        <p>新建作品入口将在资料初始化流程完成后开放。</p>
        <span class="coming-label">即将推出</span>
      </article>
    </div>

    <footer class="shelf-footer">
      <span>{{ books.length }} 部作品</span>
      <i></i>
      <span>本地资料库</span>
      <i></i>
      <span>权威状态来自 Novel Core</span>
    </footer>
  </section>
</template>

