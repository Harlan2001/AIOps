<script setup lang="ts">
import { computed } from 'vue'
import { DatabaseOutlined } from '@ant-design/icons-vue'

import ReadonlySqlPreview from './ReadonlySqlPreview.vue'
import StatusTag from '@/components/StatusTag.vue'
import type { DatabaseSnapshot } from '@/types/contract'

const props = withDefaults(defineProps<{
  snapshot: DatabaseSnapshot
  running: boolean
  title: string
  showAction?: boolean
}>(), { showAction: true })
defineEmits<{ query: [] }>()

const canQuery = computed(() => ['ready', 'ok', 'error'].includes(props.snapshot.status)
  && props.snapshot.target?.database && props.snapshot.query && !props.snapshot.query.missing.length)
const state = computed(() => {
  switch (props.snapshot.status) {
    case 'ready': return { label: '本报告尚未查询', tone: 'processing' } as const
    case 'ok': return props.snapshot.matched === 0
      ? { label: '查无记录', tone: 'neutral' } as const
      : { label: '已查询', tone: 'success' } as const
    case 'denied': return { label: '无权读取', tone: 'error' } as const
    case 'error': return { label: '查询失败', tone: 'error' } as const
    case 'not_configured': return { label: '数据源待配置', tone: 'warning' } as const
    default: return { label: '未执行', tone: 'warning' } as const
  }
})
</script>

<template>
  <section class="database-snapshot" aria-live="polite">
    <div class="snapshot-heading">
      <div>
        <h4><DatabaseOutlined /> {{ title }}</h4>
        <StatusTag v-bind="state" />
      </div>
      <a-button v-if="showAction" size="small" type="primary" :disabled="!canQuery" :loading="running" @click="$emit('query')">
        {{ snapshot.checked_at ? '重新查询' : '执行只读查询' }}
      </a-button>
    </div>
    <p v-if="snapshot.target" class="snapshot-target">
      {{ snapshot.target.environment || '环境待确认' }} ·
      {{ snapshot.target.database || '数据库待配置' }} ·
      <code>{{ snapshot.target.table }}</code>
    </p>
    <p>{{ snapshot.message || snapshot.detail || snapshot.error }}</p>
    <p v-if="snapshot.checked_at" class="snapshot-target">
      查询时间 <time :datetime="snapshot.checked_at">{{ new Date(snapshot.checked_at).toLocaleString() }}</time>
      · {{ snapshot.truncated ? '至少 ' : '' }}{{ snapshot.matched }} 条匹配 · 当前快照
    </p>
    <ReadonlySqlPreview v-if="snapshot.query" :query="snapshot.query" />
    <div v-if="snapshot.rows?.length" class="snapshot-rows">
      <table>
        <thead><tr><th v-for="column in snapshot.cols" :key="column" scope="col">{{ column }}</th></tr></thead>
        <tbody>
          <tr v-for="(row, index) in snapshot.rows" :key="index">
            <td v-for="(value, position) in row" :key="position">{{ value ?? 'NULL' }}</td>
          </tr>
        </tbody>
      </table>
    </div>
  </section>
</template>

<style scoped>
.database-snapshot {
  display: grid;
  gap: 8px;
  border: 1px solid var(--border-soft);
  border-radius: 8px;
  padding: 12px;
  overflow-wrap: anywhere;
}
.snapshot-heading, .snapshot-heading > div {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
}
.snapshot-heading { justify-content: space-between; }
.snapshot-heading h4, .database-snapshot p { margin: 0; }
.snapshot-target { color: var(--text-muted); }
.snapshot-rows { overflow: auto; }
.snapshot-rows td, .snapshot-rows th { padding: 4px 8px; text-align: left; }
</style>
