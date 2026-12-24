<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { SettingOutlined } from '@ant-design/icons-vue'
import { message } from 'ant-design-vue'
import { http } from '@/api/client'
import { account } from '@/stores/account'
import { usePlatformStore } from '@/stores/platform'
import { phaseKeys, phases, type BusinessSnapshot, type businessRows } from './business'

const props = defineProps<{
  rows: ReturnType<typeof businessRows>
  metric: string
  snapshot?: BusinessSnapshot
  loading: boolean
}>()
const emit = defineEmits<{ reload: [] }>()
const platform = usePlatformStore()
const open = ref(false)
const saving = ref(false)
const activeId = ref('')
const limit = ref<number | null>(null)
const row = computed(() => props.rows.find(r => r.id === activeId.value) ?? props.rows[0])
// 仅模拟快照支持后端试算。现场草稿按平台和账号留在本标签页，不参与调度和告警。
const key = 'aiops.preview.limits.v1.' + JSON.stringify([account.name, platform.platform])
function valid(n: unknown): n is number {
  return typeof n === 'number' && Number.isFinite(n) && n >= 0
}
function restore(): Record<string, number> {
  try {
    const saved = JSON.parse(sessionStorage.getItem(key) ?? '{}')
    return Object.fromEntries(props.rows.filter(r => valid(saved?.[r.id])).map(r => [r.id, saved[r.id]]))
  } catch {
    return {}
  }
}
const local = ref(restore())
const remote = computed(() => (props.snapshot?.source === 'mock' ? row.value.check?.draft : undefined))
function draftFor(r: typeof row.value) {
  if (props.snapshot?.source === 'mock' && r.check?.draft) return r.check.draft.limit
  return local.value[r.id]
}
const saved = computed(() => draftFor(row.value))
const point = computed(() => props.snapshot?.phases[row.value.phase]?.metrics[row.value.id])
const preview = computed(() => {
  const value = point.value?.value
  if (!valid(limit.value)) return '请输入非负上限'
  if (!valid(value) || !['normal', 'alert', 'unconfigured'].includes(row.value.check?.status ?? '')) {
    return '缺少有效快照，暂不能试算'
  }
  return value > limit.value
    ? '试算异常 · 超出 ' + Number((value - limit.value).toFixed(6)) + ' ' + row.value.unit
    : '试算正常 · 未超过上限'
})
function select(id: string) {
  activeId.value = id
  limit.value = saved.value ?? point.value?.limit ?? null
}
function show() {
  select(props.metric)
  open.value = true
}
watch(
  () => remote.value?.revision,
  () => {
    if (!saving.value && open.value) limit.value = saved.value ?? point.value?.limit ?? null
  },
)
async function save(value: number | null) {
  if (saving.value || props.loading || (value !== null && !valid(value))) return
  const item = row.value
  saving.value = true
  try {
    if (remote.value) {
      await http.post('/v1/inspections/threshold', {
        platform: platform.platform,
        metric: item.id,
        checked_at: item.stamp,
        limit: value,
        revision: remote.value.revision,
      })
      emit('reload')
    } else {
      const draft = { ...local.value }
      if (value === null) delete draft[item.id]
      else draft[item.id] = value
      sessionStorage.setItem(key, JSON.stringify(draft))
      local.value = draft
    }
    limit.value = value ?? point.value?.limit ?? null
    message.success(value === null ? '已撤销草稿' : '试算草稿已保存，正式规则未变更')
  } catch {
    message.warning(remote.value ? '请核对采样时间和版本，草稿未确认' : '浏览器无法保存本地草稿')
    if (remote.value) emit('reload')
  } finally {
    saving.value = false
  }
}

defineExpose({ show })
</script>

<template>
  <a-button class="rule-entry" aria-label="巡检规则" size="small" @click="show"><SettingOutlined />巡检规则</a-button>
  <a-drawer title="业务巡检规则" :open="open" width="min(640px, 96vw)" @close="open = false">
    <div class="rules" @keydown.esc="open = false">
      <p>{{ platform.current.name }} · {{ rows.length }} 项指标。实际值超过上限时告警，等于上限时正常。缺测和过期数据不判通过。</p>
      <section class="editor">
        <h3>{{ phases[row.phase] }} · {{ row.name }}</h3>
        <p>{{ row.help }}</p>
        <p>{{ row.source }} · 实际值 {{ row.value }} · 现行上限 {{ row.limit }} · {{ row.status }}</p>
        <div class="op-inline">
          <label for="rule-limit">草稿上限（{{ row.unit }}）</label>
          <a-input-number id="rule-limit" v-model:value="limit" :min="0" placeholder="草稿上限" :disabled="saving" />
          <a-button type="primary" size="small" :disabled="!valid(limit) || loading" :loading="saving" @click="save(limit)">
            保存并试算
          </a-button>
          <a-button v-if="saved != null" size="small" :disabled="saving || loading" @click="save(null)">撤销草稿</a-button>
        </div>
        <p class="preview" role="status">{{ preview }}</p>
        <small>{{ remote ? '模拟草稿仅当日有效，服务重启清空' : '仅保存在当前浏览器标签页' }}，不会改变正式巡检、告警和调度。</small>
      </section>
      <div class="rule-row head"><span>选择指标编辑</span><span>现行上限</span><span>试算草稿</span></div>
      <template v-for="phase in phaseKeys" :key="phase">
        <button
          v-for="r in rows.filter(item => item.phase === phase)"
          :key="r.id"
          class="rule-row"
          :aria-pressed="r.id === row.id"
          :disabled="saving"
          @click="select(r.id)"
        >
          <span><b>{{ phases[phase] }}</b>{{ r.name }}</span>
          <span>{{ r.limit === '—' ? '未提供' : r.limit }}</span>
          <span>{{ draftFor(r) != null ? draftFor(r) + ' ' + r.unit : '—' }}</span>
        </button>
      </template>
    </div>
  </a-drawer>
</template>

<style scoped>
.rule-entry.ant-btn {
  font-size: 12px;
}

.rules {
  font-size: 12.5px;
  font-variant-numeric: tabular-nums;
}

.editor {
  background: var(--surface-subtle);
  padding: 13px 15px;
  border: 1px solid var(--border);
  border-radius: 9px;
  margin: 12px 0;
}

h3 {
  font-size: 14px;
  margin-bottom: 6px;
}

p,
small,
.head {
  color: var(--text-secondary);
  line-height: 1.6;
  margin-bottom: 7px;
}

small,
.head {
  font-size: 11.5px;
}

.preview {
  color: var(--accent);
  margin: 8px 0 2px;
  font-weight: 500;
}

.rule-row {
  display: grid;
  width: 100%;
  grid-template-columns: 2fr 1fr 1fr;
  gap: 6px;
  text-align: right;
  border: 0;
  border-bottom: 1px solid var(--border-soft);
  padding: 8px 10px;
  background: transparent;
  overflow-wrap: anywhere;
  border-radius: 6px;
}

.rule-row span:first-child {
  text-align: left;
}

b {
  color: var(--text-muted);
  margin-right: 9px;
  font-size: 11.5px;
  font-weight: 400;
}

button {
  cursor: pointer;
  color: inherit;
}

button:hover,
button[aria-pressed="true"] {
  background: var(--surface-hover);
  color: var(--accent);
}
</style>
