<script setup lang="ts">
import { message } from 'ant-design-vue'

import type { ReadonlySql } from '@/types/contract'
import { writeClipboard } from '@/utils/clipboard'

const props = defineProps<{ query: ReadonlySql }>()

async function copySql() {
  try {
    await writeClipboard(props.query.sql)
    message.success(props.query.missing.length ? '已复制 SQL 模板' : '已复制只读查询 SQL')
  } catch {
    message.error('复制失败，可选中 SQL 手动复制')
  }
}
</script>

<template>
  <div class="readonly-sql">
    <div class="query-heading">
      <strong>{{ query.missing.length ? '只读查询 SQL 模板' : '只读查询 SQL' }}</strong>
      <a-button size="small" @click="copySql">
        {{ query.missing.length ? '复制 SQL 模板' : '复制只读查询 SQL' }}
      </a-button>
    </div>
    <p v-if="query.missing.length" class="query-missing">
      当前证据还不能绑定 {{ query.missing.map(name => `:${name}`).join('、') }}。
    </p>
    <pre class="query-preview" tabindex="0" aria-label="只读查询 SQL">{{ query.sql }}</pre>
  </div>
</template>

<style scoped>
.readonly-sql {
  margin-block: 8px;
}

.query-heading {
  display: flex;
  flex-wrap: wrap;
  justify-content: space-between;
  align-items: center;
  gap: 8px;
  margin-bottom: 8px;
}

.query-missing {
  margin: 0 0 8px;
}

.query-preview {
  max-height: 22rem;
  margin: 0;
  padding: 12px;
  overflow: auto;
  overflow-wrap: anywhere;
  white-space: pre-wrap;
  color: #19314e;
  background: #f4f7fb;
  border: 1px solid #dce5ef;
  border-radius: 6px;
}
</style>
