<script setup lang="ts">
import { computed } from 'vue'
import { useRoute } from 'vue-router'

const route = useRoute()
const title = computed(() => String(route.meta.screenTitle || 'Novel GUI'))
</script>

<template>
  <section class="shell-boundary-page" aria-labelledby="phase-boundary-title">
    <p class="shell-kicker">Formal route boundary</p>
    <h1 id="phase-boundary-title">{{ title }}</h1>
    <p>正式界面将在后续获授权的产品阶段接入；当前路由、作用域和 typed client 边界已经建立。</p>
  </section>
</template>
