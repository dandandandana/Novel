<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, ref, watch } from 'vue'
import { AlertTriangle, X } from 'lucide-vue-next'

const props = withDefaults(defineProps<{
  open: boolean
  title?: string
  message?: string
  confirmLabel?: string
  busy?: boolean
  danger?: boolean
}>(), {
  title: '确认操作', message: '', confirmLabel: '确认', busy: false, danger: false,
})
const emit = defineEmits<{ confirm: []; close: [] }>()
const panel = ref<HTMLElement | null>(null)
const confirmButton = ref<HTMLButtonElement | null>(null)
const titleId = computed(() => `confirm-title-${props.title.length}`)
let returnFocus: HTMLElement | null = null

watch(() => props.open, async (open) => {
  if (open) {
    returnFocus = document.activeElement instanceof HTMLElement ? document.activeElement : null
    await nextTick()
    confirmButton.value?.focus()
  } else {
    returnFocus?.focus()
    returnFocus = null
  }
})

function close() {
  if (!props.busy) emit('close')
}

function keydown(event: KeyboardEvent) {
  if (event.key === 'Escape') {
    event.preventDefault()
    close()
    return
  }
  if (event.key !== 'Tab' || !panel.value) return
  const focusable = [...panel.value.querySelectorAll<HTMLElement>('button:not(:disabled), [href], [tabindex]:not([tabindex="-1"])')]
  if (!focusable.length) return
  const first = focusable[0]
  const last = focusable[focusable.length - 1]
  if (event.shiftKey && document.activeElement === first) {
    event.preventDefault()
    last.focus()
  } else if (!event.shiftKey && document.activeElement === last) {
    event.preventDefault()
    first.focus()
  }
}

onBeforeUnmount(() => returnFocus?.focus())
</script>

<template>
  <Teleport to="body">
    <Transition name="dialog">
      <div v-if="open" class="dialog-backdrop" @mousedown.self="close" @keydown="keydown">
        <section ref="panel" class="confirm-panel" role="alertdialog" aria-modal="true" :aria-labelledby="titleId" :aria-describedby="`${titleId}-message`">
          <button class="confirm-close" type="button" aria-label="关闭确认窗口" :disabled="busy" @click="close"><X :size="17" aria-hidden="true" /></button>
          <span class="confirm-symbol" :class="{ danger }"><AlertTriangle :size="22" aria-hidden="true" /></span>
          <p class="confirm-kicker">需要你的明确确认</p>
          <h2 :id="titleId">{{ title }}</h2>
          <p :id="`${titleId}-message`">{{ message }}</p>
          <div class="confirm-actions">
            <button type="button" :disabled="busy" @click="close">先不执行</button>
            <button ref="confirmButton" type="button" class="confirm-primary" :class="{ danger }" :disabled="busy" @click="$emit('confirm')">
              {{ busy ? '正在处理…' : confirmLabel }}
            </button>
          </div>
        </section>
      </div>
    </Transition>
  </Teleport>
</template>
