<script setup>
import { nextTick, ref, watch } from 'vue'
import { AlertTriangle, X } from 'lucide-vue-next'

const props = defineProps({
  open: Boolean,
  title: { type: String, default: '确认操作' },
  message: { type: String, default: '' },
  confirmLabel: { type: String, default: '确认' },
  busy: Boolean,
  danger: Boolean,
})
const emit = defineEmits(['confirm', 'close'])
const confirmButton = ref(null)

watch(() => props.open, async (open) => {
  if (open) {
    await nextTick()
    confirmButton.value?.focus()
  }
})

function keydown(event) {
  if (event.key === 'Escape' && !props.busy) emit('close')
}
</script>

<template>
  <Teleport to="body">
    <Transition name="dialog">
      <div v-if="open" class="dialog-backdrop" @mousedown.self="!busy && $emit('close')" @keydown="keydown">
        <section class="confirm-panel" role="alertdialog" aria-modal="true" :aria-labelledby="`${title}-title`">
          <button class="icon-button confirm-close" aria-label="关闭" :disabled="busy" @click="$emit('close')"><X :size="17" /></button>
          <span class="confirm-symbol" :class="{ danger }"><AlertTriangle :size="22" /></span>
          <p class="eyebrow">需要你的确认</p>
          <h2 :id="`${title}-title`">{{ title }}</h2>
          <p>{{ message }}</p>
          <div class="confirm-actions">
            <button class="button secondary" :disabled="busy" @click="$emit('close')">先等等</button>
            <button ref="confirmButton" class="button primary" :class="{ danger }" :disabled="busy" @click="$emit('confirm')">
              {{ busy ? '正在处理…' : confirmLabel }}
            </button>
          </div>
        </section>
      </div>
    </Transition>
  </Teleport>
</template>

