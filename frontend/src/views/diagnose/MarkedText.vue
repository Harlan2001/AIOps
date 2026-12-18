<script setup lang="ts">
import { computed } from 'vue'
const props = defineProps<{ text: string; sql?: boolean }>()
const tokens = computed(() => {
  const pattern = props.sql
    ? /('(?:''|[^'])*'|\b(?:SELECT|FROM|WHERE|ORDER BY|AND|LIMIT|IN|AS|OR|NULL|DESC|NULLS LAST)\b|:\w+)/gi
    : /(\bERROR\b|\bFATAL\b|[\w.$]+(?:Exception|Error)\b|\b(?:resultId|tradePart|instId|tradeId|orderId|taskId|stepId|securityId)\b|(?<=\[)[a-f0-9]{12,32}(?=\]))/g
  return props.text.split(pattern)
})
</script>
<template>
  <template v-for="(part, i) in tokens" :key="i"><strong v-if="i%2" :class="{ danger: !sql && /ERROR|FATAL|Exception|Error/.test(part) }">{{ part }}</strong><template v-else>{{ part }}</template></template>
</template>
<style scoped>
strong{color:var(--blue-text);background:var(--brand-soft);border-radius:3px}
.danger{background:var(--danger-soft);color:var(--danger)}
</style>
