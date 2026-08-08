<script setup>
import { CircleAlert, CircleCheck, LoaderCircle, Sparkles } from 'lucide-vue-next'
import { computed } from 'vue'
import { statusTone } from '../lib/format'

const props = defineProps({ status: String, label: String })
const tone = computed(() => statusTone(props.status))
const icon = computed(() => tone.value === 'danger' ? CircleAlert : tone.value === 'live' ? LoaderCircle : tone.value === 'attention' ? Sparkles : CircleCheck)
</script>

<template>
  <span class="status-pill" :class="tone">
    <component :is="icon" :size="13" :class="{ spin: tone === 'live' }" />
    {{ label || status }}
  </span>
</template>

