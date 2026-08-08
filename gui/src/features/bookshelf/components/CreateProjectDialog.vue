<script setup lang="ts">
import { nextTick, onMounted, reactive, ref } from 'vue'
import { BookPlus, LoaderCircle, X } from 'lucide-vue-next'

const props = defineProps<{ busy: boolean; error: string }>()
const emit = defineEmits<{
  close: []
  create: [value: { title: string; description: string }]
}>()
const panel = ref<HTMLElement | null>(null)
const titleInput = ref<HTMLInputElement | null>(null)
const form = reactive({ title: '', description: '' })

function close() {
  if (!props.busy) emit('close')
}

function submit() {
  const title = form.title.trim()
  if (!title || props.busy) return
  emit('create', { title, description: form.description.trim() })
}

function onKeydown(event: KeyboardEvent) {
  if (event.key === 'Escape') {
    event.preventDefault()
    close()
    return
  }
  if (event.key !== 'Tab' || !panel.value) return
  const items = Array.from(panel.value.querySelectorAll<HTMLElement>('button:not(:disabled), input:not(:disabled), textarea:not(:disabled)'))
  if (!items.length) return
  const first = items[0]
  const last = items[items.length - 1]
  if (event.shiftKey && document.activeElement === first) { event.preventDefault(); last.focus() }
  else if (!event.shiftKey && document.activeElement === last) { event.preventDefault(); first.focus() }
}

onMounted(async () => {
  await nextTick()
  titleInput.value?.focus()
})
</script>

<template>
  <div class="entry-dialog-backdrop" @mousedown.self="close">
    <section
      ref="panel"
      class="entry-dialog"
      role="dialog"
      aria-modal="true"
      aria-labelledby="create-project-title"
      aria-describedby="create-project-help"
      @keydown="onKeydown"
    >
      <button class="entry-dialog__close" type="button" aria-label="关闭新建作品窗口" :disabled="busy" @click="close"><X :size="18" aria-hidden="true" /></button>
      <span class="entry-dialog__symbol"><BookPlus :size="20" aria-hidden="true" /></span>
      <p class="entry-kicker">New project</p>
      <h1 id="create-project-title">创建一部新作品</h1>
      <p id="create-project-help">只需要填写作者可理解的信息。作品和初始时间线的逻辑标识由界面安全生成。</p>

      <form @submit.prevent="submit">
        <label for="project-title">作品名 <span aria-hidden="true">*</span></label>
        <input id="project-title" ref="titleInput" v-model="form.title" type="text" maxlength="120" autocomplete="off" required :disabled="busy" />

        <label for="project-description">作品简介 <small>可选</small></label>
        <textarea id="project-description" v-model="form.description" rows="4" maxlength="1000" :disabled="busy" />

        <p v-if="error" class="entry-inline-error" role="alert">{{ error }}</p>
        <p class="entry-form-note">创建后系统会初始化目录、Registry、时间线和独立索引，并完成验证后才允许打开。</p>

        <div class="entry-dialog__actions">
          <button type="button" :disabled="busy" @click="close">取消</button>
          <button class="entry-primary-button" type="submit" :disabled="busy || !form.title.trim()">
            <LoaderCircle v-if="busy" class="entry-spin" :size="16" aria-hidden="true" />
            <BookPlus v-else :size="16" aria-hidden="true" />
            {{ busy ? '正在初始化作品…' : '创建作品' }}
          </button>
        </div>
      </form>
    </section>
  </div>
</template>
