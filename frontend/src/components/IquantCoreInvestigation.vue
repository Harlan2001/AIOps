<script setup lang="ts">
import { ref } from 'vue'
import { message } from 'ant-design-vue'

import { investigateIquant } from '@/api/diagnose'
import ReadonlySqlPreview from '@/components/ReadonlySqlPreview.vue'
import StatusTag from '@/components/StatusTag.vue'
import type { CoreInvestigationRun } from '@/types/contract'
import { writeClipboard } from '@/utils/clipboard'

const props = defineProps<{ text: string }>()
const running = ref(false)
const outcome = ref<CoreInvestigationRun | null>(null)
const error = ref('')

async function investigate() {
  running.value = true
  outcome.value = null
  error.value = ''
  try {
    outcome.value = await investigateIquant(props.text)
  } catch (failure) {
    error.value = failure instanceof Error ? failure.message : '只读取证请求失败'
  } finally {
    running.value = false
  }
}

async function copyHandoff() {
  if (!outcome.value) return
  try {
    await writeClipboard(outcome.value.handoff)
    message.success('已复制取证单')
  } catch {
    message.error('复制失败，可展开取证单后手动复制')
  }
}
</script>

<template>
  <a-card size="small" title="核心服务只读取证">
    <template #extra>
      <a-button type="primary" size="small" :loading="running" @click="investigate">
        {{ outcome ? '重新查证' : '运行取证脚本' }}
      </a-button>
    </template>
    <a-alert v-if="error" type="error" show-icon :message="error" />
    <div v-if="outcome" class="investigation" aria-live="polite">
      <p>
        <StatusTag :tone="outcome.status === 'observed' ? 'success' : 'warning'"
                   :label="outcome.status === 'observed' ? '日志证实' : '仍需补证'" />
        <strong>{{ outcome.title }}</strong>
      </p>
      <p>{{ outcome.detail }}</p>
      <p><strong>建议联系</strong> {{ outcome.team }}</p>
      <a-alert type="info" show-icon :message="outcome.action" />
      <a-button size="small" @click="copyHandoff">复制取证单</a-button>
      <details>
        <summary>预览取证单</summary>
        <pre>{{ outcome.handoff }}</pre>
      </details>
      <dl v-if="outcome.facts.length">
        <template v-for="fact in outcome.facts" :key="fact.label">
          <dt>{{ fact.label }}</dt>
          <dd>{{ fact.value }}</dd>
        </template>
      </dl>
      <section v-if="outcome.snapshot">
        <h4>当前库只读结果</h4>
        <p>{{ outcome.snapshot.message || outcome.snapshot.error }}</p>
        <ReadonlySqlPreview v-if="outcome.snapshot.query" :query="outcome.snapshot.query" />
        <div v-if="outcome.snapshot.rows?.length" class="snapshot">
          <table>
            <thead><tr><th v-for="column in outcome.snapshot.cols" :key="column">{{ column }}</th></tr></thead>
            <tbody>
              <tr v-for="(row, index) in outcome.snapshot.rows" :key="index">
                <td v-for="(value, position) in row" :key="position">{{ value ?? 'NULL' }}</td>
              </tr>
            </tbody>
          </table>
        </div>
      </section>
      <section>
        <h4>查证来源</h4>
        <ul>
          <li v-for="(item, index) in outcome.evidence" :key="index">
            {{ item.label }} · {{ item.source }}
            <span v-if="item.detail"> · {{ item.detail }}</span>
          </li>
        </ul>
      </section>
      <section v-if="outcome.pending.length">
        <h4>待取证</h4>
        <ul><li v-for="item in outcome.pending" :key="item">{{ item }}</li></ul>
      </section>
      <section v-if="outcome.recovery.length">
        <h4>恢复验证</h4>
        <ul><li v-for="item in outcome.recovery" :key="item">{{ item }}</li></ul>
      </section>
    </div>
  </a-card>
</template>

<style scoped>
.investigation {
  display: grid;
  gap: 12px;
  overflow-wrap: anywhere;
}
.investigation p, .investigation ul, .investigation dl, .investigation pre {
  margin: 0;
}
.investigation strong {
  margin-inline-start: 4px;
}
.investigation button {
  justify-self: start;
}
.investigation summary {
  cursor: pointer;
}
.investigation pre {
  max-height: 18rem;
  overflow: auto;
  white-space: pre-wrap;
}
.investigation dt {
  font-weight: 600;
}
.snapshot {
  overflow: auto;
}
.snapshot td, .snapshot th {
  padding: 4px 8px;
  text-align: left;
}
</style>
