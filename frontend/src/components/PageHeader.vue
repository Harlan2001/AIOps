<script setup lang="ts">
defineProps<{
  title: string
  description?: string
}>()
</script>

<template>
  <header class="page-header">
    <div class="page-heading">
      <div class="heading-row">
        <h1>{{ title }}</h1>
        <slot name="title-extra" />
      </div>
      <p v-if="description">{{ description }}</p>
    </div>
    <div v-if="$slots.extra" class="page-actions">
      <slot name="extra" />
    </div>
  </header>
</template>

<style scoped>
.page-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  margin-bottom: 12px;
}

.page-heading {
  min-width: 0;
}

.heading-row {
  display: flex;
  align-items: center;
  gap: 12px;
  flex-wrap: wrap;
}

h1 {
  margin: 0;
  color: var(--text-primary);
  font-size: 18px;
  font-weight: 600;
  line-height: 1.25;
  letter-spacing: -0.015em;
}

p {
  max-width: 760px;
  margin: 4px 0 0;
  color: var(--text-secondary);
  font-size: 12px;
  line-height: 1.55;
}

.page-actions {
  display: flex;
  flex: none;
  gap: 7px;
  align-items: center;
  flex-wrap: wrap;
}

@media (max-width: 640px) {
  .page-header {
    flex-direction: column;
    align-items: flex-start;
    gap: 10px;
    margin-bottom: 12px;
  }

  .page-actions {
    width: 100%;
  }
}
</style>
