<script setup>
defineProps({ title: String, eyebrow: String, compact: Boolean })
</script>

<template>
  <div class="book-cover" :class="{ compact }" aria-hidden="true">
    <div class="cover-grain"></div>
    <div class="cover-orbit orbit-one"></div>
    <div class="cover-orbit orbit-two"></div>
    <div class="cover-seal">藤</div>
    <div class="cover-copy">
      <span>{{ eyebrow || 'LONG FORM FICTION' }}</span>
      <strong>{{ title }}</strong>
      <i></i>
      <small>NOVEL ARCHIVE · 01</small>
    </div>
  </div>
</template>

