<script setup lang="ts">
import InspectionPlans from './InspectionPlans.vue'
import { http } from '@/api/client'
import { message } from 'ant-design-vue'
import { writeClipboard } from '@/utils/clipboard'
import { computed, ref } from 'vue'
import { phases, useBusinessChecks, type InspectionSummary, type ReplayTask } from '../preopen/business'

const props = withDefaults(defineProps<{ hideInLive?: boolean }>(), { hideInLive: false })

const { all, data, failed, loading, reload } = useBusinessChecks()
const feedback = computed(() => data.value?.feedback)
const summary = computed(() => data.value?.summary)
const isMock = computed(() => data.value?.source === 'mock')
const visible = computed(() => !props.hideInLive || isMock.value)

const metrics = computed(() => Object.fromEntries(all.value.map(row => [row.id, row])))
const names = computed(() => Object.fromEntries(all.value.map(row => [row.id, row.name])))
const reviewing = ref(false)
const followState = { pending: '待确认', read: '已读待确认', deferred: '暂不分析' }
const onlyPending = ref(false)
const groups = computed(() => {
  const batch = data.value?.log_replay
  if (!batch || batch.invalid) return []
  return batch.tasks.filter(t => !onlyPending.value || (t.group_id && t.state !== 'deferred'))
})

async function follow(task: ReplayTask, operation: 'read' | 'defer' | 'resume') {
  if (reviewing.value || loading.value || data.value?.source !== 'mock') return
  reviewing.value = true
  try {
    const { data: result } = await http.post('/v1/inspections/unknown', {
      platform: data.value.platform,
      group_id: task.group_id,
      revision: task.revision,
      operation,
    })
    if (!result?.updated_at) throw new Error()
  } catch {
    message.warning('跟进状态未确认，请核对最新样本')
  } finally {
    reviewing.value = false
    await reload()
  }
}

const report = ref('')
const reading = ref(false)
const title = ref('')

async function preview(kind: 'text' | 'handover') {
  const scope = data.value
  if (!scope || reading.value) return
  reading.value = true
  try {
    const { data: result } = await http.get('/v1/inspections/report', {
      params: { platform: scope.platform, source: scope.source },
    })
    if (result.source !== scope.source || result.platform !== scope.platform || typeof result[kind] !== 'string' || !result[kind]) {
      throw new Error()
    }
    title.value = kind === 'text' ? '巡检日报与复盘' : '交接班清单'
    report.value = result[kind]
  } catch {
    message.warning('报告暂不可用，请刷新后重试')
  } finally {
    reading.value = false
  }
}

async function copyReport() {
  try {
    await writeClipboard(report.value)
    message.success('已复制' + title.value)
  } catch {
    message.warning('复制失败，请手动选择文本')
  }
}

type Row = InspectionSummary['incidents'][number]
const labels = { pending: '待复核', investigating: '继续排查', resolved: '已验证解决' }
const actions = { handle: '登记处置', pass: '复核通过', fail: '复核失败' }
const selected = ref<Row>()
const operator = ref('')
const detail = ref('')
const saving = ref(false)

function openRecord(row: Row) {
  selected.value = row
  operator.value = ''
  detail.value = ''
}

async function save(operation: keyof typeof actions) {
  const row = selected.value
  if (!row || saving.value || data.value?.source !== 'mock') return
  if (!operator.value.trim() || !detail.value.trim()) return message.warning('请填写人员代号和具体内容')
  saving.value = true
  try {
    const result = await http.post('/v1/inspections/handling', {
      platform: data.value.platform,
      event_id: row.event_id,
      revision: row.handling?.revision ?? 0,
      operation,
      operator: operator.value,
      detail: detail.value,
    })
    if (!result.data?.entries) throw new Error()
    selected.value = undefined
    message.success('已记录模拟处置进度')
  } catch {
    message.warning('未保存，请核对最新事件状态。复核通过要求当前指标正常。')
  } finally {
    saving.value = false
    await reload()
  }
}

const states = { active: '异常', unknown: '待核实', recovered: '已恢复' }

defineExpose({ reload, preview, hasSummary: computed(() => !!summary.value), reading, loading })
</script>

<template>
  <section v-if="visible" class="surface-card business-overview" aria-label="业务告警概况">
    <header>
      <h2>业务告警 · {{ summary?.day ?? '今日' }}</h2>
      <span v-if="summary" class="meta-span">{{ isMock ? '模拟快照' : '业务快照' }} · 可判断 {{ summary.usable }} / {{ all.length }} 项</span>
    </header>
    <p v-if="failed">业务快照读取失败，当前状态未知。</p>
    <p v-else-if="!summary">{{ loading ? '正在读取…' : '暂无业务告警统计，不能判断是否正常。' }}</p>
    <template v-else>
      <InspectionPlans v-if="isMock" :key="data!.platform" :platform="data!.platform" :names="names" @refresh="reload" />
      <div class="totals">
        <span>累计事件 <b>{{ summary.total }}</b></span>
        <span>未恢复 <b :class="{ bad: summary.open }">{{ summary.open }}</b>（含待核实 {{ summary.unknown }}）</span>
        <span>高优先级 <b :class="{ accent: summary.high }">{{ summary.high }}</b></span>
        <span>已恢复 <b class="good">{{ summary.recovered }}</b></span>
        <span>复发 <b>{{ summary.recurrent }}</b></span>
        <span>平均恢复 <b>{{ summary.mean_recovery_seconds == null ? '—' : `${summary.mean_recovery_seconds} 秒` }}</b></span>
      </div>
      <p>仅统计本进程当日观察到的事件，每指标最多保留最近 50 次恢复。缺测时不判定恢复。</p>
      <details v-if="summary.risks?.length" class="risk-list">
        <summary>风险跟进 · {{ summary.risks.length }} 起（按事件去重）</summary>
        <div class="records">
          <div v-for="risk in summary.risks" :key="risk.event_id" class="entry">
            <router-link :to="{ name: 'preopen', query: { phase: metrics[risk.metric].phase, metric: risk.metric } }">
              {{ names[risk.metric] }} · 首次 {{ risk.first_at.slice(11, 19) }}
            </router-link>
            <span>{{ risk.reasons.join('、') }}</span>
          </div>
        </div>
      </details>
      <details v-if="summary.total">
        <summary>查看发生时段与事件（异常采样 {{ summary.samples }} 次）</summary>
        <div class="totals"><span v-for="(n, hour) in summary.hours" :key="hour">{{ hour }} · {{ n }} 起</span></div>
        <div class="records">
          <div v-for="row in summary.incidents" :key="row.event_id" class="entry">
            <router-link :to="{ name: 'preopen', query: { phase: row.phase, metric: row.metric } }">
              {{ phases[row.phase] }} · {{ names[row.metric] }}
            </router-link>
            <span>{{ states[row.state] }} · {{ row.samples }} 次</span>
            <span>首次 {{ row.first_at.slice(11, 19) }} · 最近 {{ row.last_at.slice(11, 19) }}</span>
            <span v-if="row.recovered_at">恢复 {{ row.recovered_at.slice(11, 19) }}</span>
            <a-button v-if="isMock && row.event_id" size="small" @click="openRecord(row)">
              {{ row.handling ? labels[row.handling.state] : '登记处置' }}
            </a-button>
          </div>
        </div>
      </details>
    </template>
    <details v-if="data?.log_replay && !data.log_replay.invalid">
      <summary>模拟日志回放 · 独立事件 {{ data.log_replay.unique }} 条 · 去重 {{ data.log_replay.replays }} 条 · 合计 {{ data.log_replay.tasks.length }} 组</summary>
      <p>未知异常仅供人工跟进。查看、已读和暂缓均不会启动分析。样本变化后需重新确认。</p>
      <label><input v-model="onlyPending" type="checkbox" /> 仅看待确认的未知异常</label>
      <p v-if="!groups.length">当前筛选下没有记录。</p>
      <div class="records">
        <div v-for="(task, i) in groups" :key="task.group_id ?? i" class="entry">
          <span>第 {{ i + 1 }} 组 · {{ task.count }} 条 · {{ task.first_at.slice(11, 19) }} 至 {{ task.last_at.slice(11, 19) }}</span>
          <template v-if="task.group_id">
            <strong>未知异常 · {{ followState[task.state] }}</strong>
            <span>{{ task.reason }} · 组号 {{ task.group_id.slice(0, 8) }}</span>
            <span v-if="task.updated_at">跟进于 {{ task.updated_at.slice(11, 19) }}</span>
            <a-button v-if="task.state === 'pending'" size="small" :disabled="reviewing || loading" @click="follow(task, 'read')">标为已读</a-button>
            <a-button v-if="task.state !== 'deferred'" size="small" :disabled="reviewing || loading" @click="follow(task, 'defer')">暂不分析</a-button>
            <a-button v-else size="small" :disabled="reviewing || loading" @click="follow(task, 'resume')">恢复待确认</a-button>
          </template>
          <div v-if="task.impacts?.length" class="impact">
            <strong>模拟业务依赖 · 仅提示排查范围，尚未确认因果关系</strong>
            <div v-for="link in task.impacts" :key="link.metric">
              <span v-if="link.upstream.length">{{ link.upstream.join(' → ') }} → </span>
              <strong>{{ link.origin }}（日志来源）</strong>
              <span v-if="link.downstream.length"> → {{ link.downstream.join(' → ') }}（可能受影响）</span>
              <div v-if="metrics[link.metric]">
                <router-link :to="{ name: 'preopen', query: { phase: metrics[link.metric].phase, metric: link.metric } }">
                  {{ names[link.metric] }} · 当前{{ metrics[link.metric].status }}
                </router-link>
                · 采样 {{ metrics[link.metric].stamp ?? '缺失' }} · 实际 {{ metrics[link.metric].value }} / 上限 {{ metrics[link.metric].limit }}
              </div>
            </div>
          </div>
          <span v-else>暂无模拟依赖映射，影响范围未知。</span>
          <span v-for="(n, m) in task.minutes" :key="m">{{ m }} · {{ n }} 条</span>
        </div>
      </div>
    </details>
    <details v-if="feedback?.total">
      <summary>模拟报告评价 · 已评价 {{ feedback.rated }} / {{ feedback.total }} 份</summary>
      <p>本平台当日最近 100 份可评价报告，只计最新反馈。未知计入评价覆盖，不计入已核实结果。</p>
      <p>判断已核实 {{ feedback.verified }} 份，其中正确 {{ feedback.correct }} 份，部分正确 {{ feedback.partial }} 份。</p>
      <p>已采用 {{ feedback.adopted }} 份建议，效果已知 {{ feedback.assessed }} 份，其中有效 {{ feedback.effective }} 份。</p>
    </details>
    <details v-if="data?.self_check">
      <summary>离线自检 · {{ { missing: '未收到快照', partial: '有待核实项', ready: '当前输入完整' }[data.self_check.state] }}</summary>
      <p>{{ data.self_check.scope }}</p>
      <p>三项专项规则 · {{ data.self_check.rules_ok ? '已配置' : '不完整' }}</p>
      <ul><li v-for="item in data.self_check.issues" :key="item">{{ item }}</li></ul>
    </details>
  </section>

  <a-modal v-if="selected" open :title="names[selected.metric] + ' · 模拟处置与复核'" :footer="null" @cancel="selected = undefined">
    <p>首次异常 {{ selected.first_at }} · {{ states[selected.state] }}</p>
    <p>仅记录模拟操作，保留最近 10 条。请勿填写敏感信息。指标恢复后仍需人工复核。</p>
    <div class="records">
      <p v-for="(item, i) in selected.handling?.entries" :key="i">
        {{ item.at.slice(11, 19) }} · {{ item.operator }} · {{ actions[item.operation] }} · {{ item.detail }}
      </p>
    </div>
    <template v-if="selected.handling?.state !== 'resolved'">
      <a-input v-model:value="operator" placeholder="人员代号" :maxlength="24" style="margin-bottom: 8px" />
      <a-textarea
        v-model:value="detail"
        :maxlength="160"
        :rows="3"
        :placeholder="selected.handling?.state === 'pending' ? '复核方法和结果' : '实际处置动作'"
        style="margin-bottom: 10px"
      />
      <div v-if="selected.handling?.state === 'pending'" class="totals">
        <a-button :disabled="saving" @click="save('fail')">复核失败</a-button>
        <a-button type="primary" :disabled="saving || data?.checks[selected.metric]?.status !== 'normal'" @click="save('pass')">复核通过</a-button>
      </div>
      <a-button v-else type="primary" :loading="saving" @click="save('handle')">保存处置</a-button>
    </template>
  </a-modal>

  <a-modal
    :open="!!report"
    :title="title"
    :ok-text="title === '交接班清单' ? '复制清单' : '复制日报'"
    cancel-text="关闭"
    :width="720"
    @ok="copyReport"
    @cancel="report = ''"
  >
    <pre>{{ report }}</pre>
  </a-modal>
</template>

<style scoped>
.business-overview {
  padding: 13px 15px;
  margin-bottom: 12px;
  font-size: 12.5px;
}

header,
.totals,
.entry {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px 18px;
}

h2 {
  font-size: 13.5px;
  font-weight: 600;
  margin: 0 auto 0 0;
}

.meta-span {
  font-size: 11.5px;
  color: var(--text-muted);
}

.totals {
  margin: 10px 0;
  font-variant-numeric: tabular-nums;
}

b {
  font-size: 15px;
  margin-left: 4px;
}

.bad { color: var(--danger); }
.accent { color: var(--accent); }
.good { color: var(--success); }

p {
  color: var(--text-secondary);
  margin: 8px 0;
  font-size: 12px;
}

details {
  margin-top: 9px;
}

summary {
  cursor: pointer;
  color: var(--text-secondary);
}

summary:hover {
  color: var(--text-primary);
}

pre {
  white-space: pre-wrap;
  overflow-wrap: anywhere;
  max-height: 60vh;
  overflow: auto;
  line-height: 1.65;
  font-size: 12px;
}

.impact {
  flex-basis: 100%;
  line-height: 1.75;
}

.records {
  max-height: 240px;
  overflow: auto;
}

.entry {
  border-top: 1px solid var(--border-soft);
  padding: 7px 0;
}
</style>
