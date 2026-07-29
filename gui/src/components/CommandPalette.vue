<script setup>
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import { ArrowRight, BookOpen, CornerDownLeft, LibraryBig, Search, X } from 'lucide-vue-next'
import { api } from '../lib/api'
import { displayTitle } from '../lib/format'

const props = defineProps({ open: Boolean })
const emit = defineEmits(['close'])
const router = useRouter()
const query = ref('')
const input = ref(null)
const books = ref([])

const actions = computed(() => {
  const base = [
    { id: 'bookshelf', label: '返回书架', detail: '所有作品', icon: LibraryBig, to: '/' },
  ]
  for (const book of books.value) {
    base.push({ id: book.story_id, label: displayTitle(book), detail: '打开作品', icon: BookOpen, to: `/book/${book.story_id}` })
  }
  const needle = query.value.trim().toLowerCase()
  return needle ? base.filter((item) => `${item.label} ${item.detail}`.toLowerCase().includes(needle)) : base
})

async function load() {
  if (books.value.length) return
  try {
    books.value = (await api.books()).books || []
  } catch {
    books.value = []
  }
}

function choose(item) {
  router.push(item.to)
  emit('close')
}

function onKeydown(event) {
  if (event.key === 'Escape') emit('close')
  if (event.key === 'Enter' && actions.value[0]) choose(actions.value[0])
}

watch(() => props.open, async (open) => {
  if (!open) return
  query.value = ''
  await load()
  await nextTick()
  input.value?.focus()
})
onMounted(() => document.addEventListener('keydown', onKeydown))
onBeforeUnmount(() => document.removeEventListener('keydown', onKeydown))
</script>

<template>
  <Teleport to="body">
    <Transition name="dialog">
      <div v-if="open" class="dialog-backdrop" role="presentation" @mousedown.self="$emit('close')">
        <section class="command-panel" role="dialog" aria-modal="true" aria-label="快速前往">
          <div class="command-search">
            <Search :size="19" />
            <input ref="input" v-model="query" aria-label="搜索作品或页面" placeholder="输入作品名或页面…" />
            <button class="icon-button" aria-label="关闭" @click="$emit('close')"><X :size="17" /></button>
          </div>
          <div class="command-caption">建议</div>
          <div class="command-list">
            <button v-for="item in actions" :key="item.id" class="command-row" @click="choose(item)">
              <span class="command-icon"><component :is="item.icon" :size="17" /></span>
              <span><strong>{{ item.label }}</strong><small>{{ item.detail }}</small></span>
              <ArrowRight :size="16" />
            </button>
            <p v-if="!actions.length" class="empty-command">没有匹配的内容</p>
          </div>
          <footer class="command-footer">
            <span><CornerDownLeft :size="13" /> 进入</span><span><kbd>Esc</kbd> 关闭</span>
          </footer>
        </section>
      </div>
    </Transition>
  </Teleport>
</template>
