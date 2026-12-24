<script setup lang="ts">
import { computed, ref, onMounted, onBeforeUnmount, watch, nextTick } from 'vue'
import { onBeforeRouteLeave, onBeforeRouteUpdate, useRoute, useRouter } from 'vue-router'
import {
  SearchOutlined,
  EditOutlined,
  SyncOutlined,
  InfoCircleOutlined,
  LinkOutlined,
  SafetyOutlined,
  PlusOutlined,
  BookOutlined,
  LeftOutlined,
  RightOutlined,
  FileTextOutlined,
} from '@ant-design/icons-vue'
import { message } from 'ant-design-vue'
import KnowledgeCharts from './KnowledgeCharts.vue'
import KnowledgeGraph from './KnowledgeGraph.vue'
import MemoryCharts from './MemoryCharts.vue'
import ExperienceEditor from './ExperienceEditor.vue'
import { buildKnowledgeRelations, classifyRuleDomain } from './knowledgeGraph'
import { templatesForPlatform, ttlPresetIso, type ExperienceTemplate } from './experienceTemplates'
import { conditionsOf, methodsOf, distribution } from './distribution'
import PageHeader from '@/components/PageHeader.vue'
import { getRules } from '@/api/meta'
import { usePlatformStore } from '@/stores/platform'
import { useExperience, type Experience } from '@/stores/experience'
import type { RuleItem } from '@/types/contract'

const route = useRoute()
const router = useRouter()
const platform = usePlatformStore()
const memory = useExperience()
const tab = computed(() => (route.query.tab === 'experience' ? 'experience' : 'knowledge'))
const label = computed(() => (tab.value === 'experience' ? '经验' : '知识'))
const library = computed(() => memory.libraries[platform.platform])
const local = computed(() => library.value[tab.value])
const rules = ref<RuleItem[]>([])
const loading = ref(false)
const failed = ref(false)
const query = ref('')
const filter = ref('all')
const chosen = ref(String(route.query.rule || ''))
const draft = ref<Experience>()
const draftTemplateId = ref('')
const chartMode = ref<'graph' | 'dist'>('graph')
const activeDomain = ref('')
const starterTemplates = computed(() => templatesForPlatform(platform.platform).slice(0, 4))

const published = computed<Experience[]>(() =>
  rules.value.map(rule => ({
    id: rule.id,
    title: rule.title,
    scope: [...(rule.keywords ?? []), ...(rule.err_codes ?? [])].join(' · '),
    method: rule.guidance?.join('\n') || rule.runbook || '',
    limit: '以现场证据为准，匹配关键词不能单独确定根因。',
    source: rule.id,
    revision: 0,
    disabled: false,
    reason: '',
  })),
)
const knowledge = computed(() => [
  ...library.value.knowledge,
  ...published.value.filter(rule => !library.value.knowledge.some(r => r.id === rule.id)),
])
const records = computed(() => (tab.value === 'knowledge' ? knowledge.value : local.value))
const firstExperience = computed(() => tab.value === 'experience' && !records.value.length)
const byId = computed(() => new Map(rules.value.map(rule => [rule.id, rule])))

const graphModel = computed(() =>
  buildKnowledgeRelations(platform.platform, rules.value, library.value.experience),
)

function summary(row: Experience) {
  const codes = tab.value === 'knowledge' && !row.revision ? byId.value.get(row.id)?.err_codes : undefined
  if (codes?.length) return `错误码 ${codes[0]}${codes.length > 1 ? ` 等 ${codes.length} 个` : ''}`
  return row.method.split('\n', 1)[0]
}

const chartKey = ref('')
const chartData = computed(() => distribution(records.value))
const group = computed(() =>
  chartKey.value ? [...chartData.value.segments, ...chartData.value.bars].find(item => item.key === chartKey.value) : undefined,
)

function resetFilters() {
  query.value = ''
  filter.value = 'all'
  chartKey.value = ''
  activeDomain.value = ''
}

function domainOfEntry(row: Experience) {
  if (tab.value === 'knowledge' && graphModel.value.domainOf.has(row.id)) {
    return graphModel.value.domainOf.get(row.id)!
  }
  const haystack = `${row.source} ${row.scope} ${row.title}`.toLowerCase()
  const matched = rules.value.find(
    r => row.source === r.id || haystack.includes(r.id.toLowerCase()) || (r.title.length >= 4 && haystack.includes(r.title.toLowerCase())),
  )
  if (matched) return classifyRuleDomain(platform.platform, matched)
  return classifyRuleDomain(platform.platform, { id: row.id, title: row.title, keywords: [row.scope, row.source] })
}

const visible = computed(() =>
  records.value.filter(row => {
    if (group.value && !group.value.ids.has(row.id)) return false
    if (activeDomain.value && domainOfEntry(row) !== activeDomain.value) return false
    if (filter.value !== 'all') {
      if (filter.value === 'edited' && row.revision <= 0) return false
      if (filter.value !== 'edited' && row.disabled !== (filter.value === 'disabled')) return false
    }
    const q = query.value.trim().toLowerCase()
    if (!q) return true
    return [row.title, row.scope, row.source, row.method, tab.value === 'knowledge' ? byId.value.get(row.id)?.runbook : '']
      .join(' ')
      .toLowerCase()
      .includes(q)
  }),
)

const size = 6
const index = computed(() => Math.max(0, visible.value.findIndex(r => r.id === chosen.value)))
const selected = computed(() => visible.value[index.value])
const archives = computed(() => library.value.history.filter(item => item.tab === tab.value && item.row.id === selected.value?.id))
const compareFields = {
  title: '标题',
  scope: '适用条件',
  method: '核对方法',
  limit: '结论限制',
  source: '依据来源',
  disabled: '停用状态',
  expiresAt: '引用期限',
}
const original = computed(() => (tab.value === 'knowledge' ? published.value.find(r => r.id === selected.value?.id) : undefined))
const activeRule = computed(() => (tab.value === 'knowledge' ? byId.value.get(selected.value?.id) : undefined))
const relatedRules = computed(() => (selected.value && tab.value === 'knowledge' ? graphModel.value.relations.get(selected.value.id) ?? [] : []))
const relatedMemories = computed(() => (selected.value && tab.value === 'knowledge' ? graphModel.value.expByRule.get(selected.value.id) ?? [] : []))
const linkedKnowledgeRule = computed(() => {
  if (tab.value !== 'experience' || !selected.value) return undefined
  const s = selected.value
  const hay = `${s.source} ${s.scope} ${s.title}`.toLowerCase()
  return rules.value.find(
    r => s.source === r.id || hay.includes(r.id.toLowerCase()) || (r.title.length >= 4 && hay.includes(r.title.toLowerCase())),
  )
})

const methods = computed(() => methodsOf(selected.value?.method ?? ''))
const conditions = computed(() => conditionsOf(selected.value?.scope ?? ''))
const page = computed(() => Math.floor(index.value / size) + 1)
const pageCount = computed(() => Math.max(1, Math.ceil(visible.value.length / size)))
const rows = computed(() => visible.value.slice((page.value - 1) * size, page.value * size))
const list = ref<HTMLElement>()
const editor = ref<HTMLElement>()
const catalog = ref<HTMLElement>()

function showDetail(id: string) {
  chosen.value = id
  if (window.matchMedia('(max-width:845px)').matches || (editor.value && editor.value.getBoundingClientRect().top < 0)) {
    void nextTick(() => editor.value?.scrollIntoView({ block: 'start' }))
  }
}

watch([page, query, filter, tab, chartKey, activeDomain], () => {
  if (list.value) list.value.scrollTop = 0
}, { flush: 'post' })

watch(selected, async () => {
  await nextTick()
  const box = list.value
  const active = box?.querySelector<HTMLElement>('[aria-pressed=true]')
  if (!box || !active || box.scrollHeight <= box.clientHeight) return
  const delta = active.getBoundingClientRect().top - box.getBoundingClientRect().top
  if (delta < 0 || delta + active.offsetHeight > box.clientHeight) box.scrollTop += delta
})

watch([query, filter, chartKey, activeDomain], () => {
  chosen.value = ''
}, { flush: 'sync' })

function changePage(next: number) {
  if (draft.value || !Number.isInteger(next) || next < 1 || next > pageCount.value) return
  chosen.value = visible.value[(next - 1) * size]?.id ?? ''
}

function jump(event: Event) {
  const input = event.target as HTMLInputElement
  changePage(Number(input.value))
  input.value = String(page.value)
}

async function refresh() {
  loading.value = true
  failed.value = false
  try {
    rules.value = (await getRules(platform.platform)).rules
  } catch {
    failed.value = true
  } finally {
    loading.value = false
  }
}

function close() {
  draft.value = undefined
  draftTemplateId.value = ''
  memory.editing = false
}

function discard() {
  if (draft.value && !window.confirm('放弃本次未保存的修改？')) return false
  close()
  return true
}

function beforeUnload(event: BeforeUnloadEvent) {
  if (draft.value) {
    event.preventDefault()
    event.returnValue = ''
  }
}

onMounted(() => {
  void refresh()
  window.addEventListener('beforeunload', beforeUnload)
})
onBeforeRouteLeave(discard)
onBeforeRouteUpdate(discard)
onBeforeUnmount(() => {
  close()
  window.removeEventListener('beforeunload', beforeUnload)
})

watch(
  () => route.query,
  () => {
    resetFilters()
    chosen.value = String(route.query.rule || '')
  },
)

function switchTab(next: string, ruleId?: string) {
  const queryNext = next === 'experience' ? { tab: 'experience', rule: ruleId } : { rule: ruleId }
  void router.replace({ name: 'knowledge', query: queryNext })
}

function jumpToRule(ruleId: string) {
  resetFilters()
  chosen.value = ruleId
  if (tab.value !== 'knowledge') switchTab('knowledge', ruleId)
}

function edit(row?: Experience) {
  memory.editing = true
  draftTemplateId.value = ''
  void nextTick(() => editor.value?.scrollIntoView({ block: 'nearest' }))
  draft.value = row
    ? { ...row, reason: '' }
    : {
        id: 'local-' + crypto.getRandomValues(new Uint32Array(3)).join('-'),
        title: '',
        scope: '',
        method: '',
        limit: '',
        source: '',
        reason: '',
        revision: 0,
        disabled: false,
      }
}

function editFromTemplate(tpl: ExperienceTemplate) {
  memory.editing = true
  draftTemplateId.value = tpl.id
  const preferredSource =
    tpl.preferredRuleId && rules.value.some(r => r.id === tpl.preferredRuleId)
      ? tpl.preferredRuleId
      : `${platform.platform}_${tpl.id}_template`
  draft.value = {
    id: 'local-' + crypto.getRandomValues(new Uint32Array(3)).join('-'),
    title: tpl.title,
    scope: tpl.scope,
    method: tpl.steps.join('\n'),
    limit: tpl.limit,
    source: preferredSource,
    reason: tpl.reason,
    expiresAt: ttlPresetIso(tpl.ttlDays),
    revision: 0,
    disabled: false,
  }
}

function save(row?: Experience, remove = false) {
  if (!row) return
  if (!remove && ![row.title, row.method, row.source, row.reason].every(s => s.trim())) return
  try {
    memory.update(platform.platform, tab.value, row, remove)
  } catch {
    message.error('浏览器存储不可用，修改未保存')
    return
  }
  resetFilters()
  chosen.value = row.id
  close()
  message.success(remove ? '已移除本地副本' : '已保存到当前标签页')
}

function toggle(row: Experience) {
  save({ ...row, disabled: !row.disabled, reason: row.disabled ? '恢复本地条目' : '停用本地条目' })
}

const status = (row: Experience) => (row.disabled ? '已停用' : row.revision ? `本地 v${row.revision}` : '已发布')
</script>

<template>
  <div class="page-shell knowledge-page">
    <PageHeader title="知识与记忆">
      <template #extra>
        <a-button v-if="tab === 'knowledge'" size="small" :disabled="!!draft" :loading="loading" @click="refresh">
          <SyncOutlined v-if="!loading" />刷新规则
        </a-button>
        <a-button v-if="!draft" type="primary" size="small" @click="edit()">
          <PlusOutlined />新增{{ label }}
        </a-button>
      </template>
    </PageHeader>

    <nav class="view-tabs" aria-label="资料类别">
      <button :aria-pressed="tab === 'knowledge'" @click="switchTab('knowledge')">
        <BookOutlined /><span>平台知识</span>
        <span v-if="!loading && !failed" class="tab-badge">{{ knowledge.length }}</span>
      </button>
      <button :aria-pressed="tab === 'experience'" @click="switchTab('experience')">
        <FileTextOutlined /><span>排障经验</span>
        <span class="tab-badge">{{ library.experience.length }}</span>
      </button>
      <span class="local-note"><InfoCircleOutlined />修改仅保存在当前标签页，不会发布到诊断引擎</span>
    </nav>

    <a-alert v-if="tab === 'knowledge' && failed" type="warning" show-icon style="margin-bottom: 10px" message="平台规则读取失败，可继续编辑本地资料。" />
    <a-alert v-else-if="route.query.rule && !loading && !records.some(r => r.id === route.query.rule)" type="warning" style="margin-bottom: 10px" message="当前平台没有该规则，请重新搜索。" />

    <!-- 全宽结构化新增/编辑工作台（排障经验含场景模板快选、步骤条与实时预览） -->
    <div v-if="draft" ref="editor">
      <ExperienceEditor
        :draft="draft"
        :tab="tab"
        :platform="platform.platform"
        :platform-name="platform.current.name"
        :rules="rules"
        :initial-template-id="draftTemplateId"
        @save="row => save(row)"
        @cancel="discard"
      />
    </div>

    <template v-else>
      <!-- 平台知识：默认非对称星系知识图谱，支持一键切回原有分布筛选（零功能丢失） -->
      <template v-if="tab === 'knowledge' && records.length">
        <KnowledgeGraph
          v-if="chartMode === 'graph' && rules.length"
          :platform="platform.platform"
          :platform-name="platform.current.name"
          :rules="rules"
          :experiences="library.experience"
          :active-domain="activeDomain"
          :selected-rule-id="selected?.id"
          @select-domain="d => (activeDomain = d)"
          @select-rule="id => showDetail(id)"
          @open-experience="switchTab('experience')"
        >
          <template #switch>
            <div class="seg-pills">
              <button type="button" :aria-pressed="true" @click="chartMode = 'graph'">星系图谱</button>
              <button type="button" :aria-pressed="false" @click="chartMode = 'dist'">分布筛选</button>
            </div>
          </template>
        </KnowledgeGraph>

        <KnowledgeCharts
          v-else
          :data="chartData"
          :total="records.length"
          :label="label"
          :active="chartKey"
          :disabled="!!draft"
          @select="key => (chartKey = chartKey === key ? '' : key)"
        >
          <template #switch>
            <div v-if="rules.length" class="seg-pills">
              <button type="button" :aria-pressed="false" @click="chartMode = 'graph'">星系图谱</button>
              <button type="button" :aria-pressed="true" @click="chartMode = 'dist'">分布筛选</button>
            </div>
          </template>
        </KnowledgeCharts>
      </template>

      <!-- 排障经验（记忆）：现代桑基流向图 + 极坐标玫瑰图 -->
      <MemoryCharts
        v-if="tab === 'experience' && local.length"
        :platform="platform.platform"
        :rules="rules"
        :experiences="local"
        :active-domain="activeDomain"
        @select-domain="d => (activeDomain = d)"
      />

      <!-- 首次空白排障经验页：暖光引导卡 + 4 套高频场景模板画廊 -->
      <section v-if="firstExperience" ref="catalog" class="starter-shell">
        <div class="surface-card starter-hero">
          <div class="hero-copy">
            <h2>沉淀你的第一条排障经验</h2>
            <p>
              把已核实的排查顺序、适用条件和结论边界记下来，下次遇到同类报错可直接复用，并自动挂接到知识星系图谱与记忆流向图中。请勿记录账号、密码或真实客户信息。
            </p>
          </div>
          <div class="hero-acts">
            <a-button type="primary" size="small" @click="edit()"><PlusOutlined />从空白新建</a-button>
          </div>
        </div>

        <div class="gallery-head">
          <h3>按高频运维场景快速起草 · {{ platform.current.name }}</h3>
          <span>点击任意模板直接带入脱敏骨架，支持自由修改</span>
        </div>

        <div class="starter-grid">
          <article
            v-for="tpl in starterTemplates"
            :key="tpl.id"
            class="surface-card tpl-gallery-card"
            @click="editFromTemplate(tpl)"
          >
            <div class="tgc-head">
              <div class="tgc-left">
                <span class="tgc-ico" :style="{ color: tpl.color, background: `${tpl.color}20` }">{{ tpl.icon }}</span>
                <div>
                  <h4>{{ tpl.name }}</h4>
                  <small>{{ tpl.summary }}</small>
                </div>
              </div>
              <button type="button" class="tgc-btn" @click.stop="editFromTemplate(tpl)">使用模板 →</button>
            </div>
            <div class="tgc-steps">
              <div v-for="(step, idx) in tpl.steps" :key="idx">
                <b>0{{ idx + 1 }}</b>
                <span>{{ step }}</span>
              </div>
            </div>
            <div class="tgc-foot">
              <span>默认周期：{{ tpl.ttlDays ? `${tpl.ttlDays} 天试验期` : '长期使用' }}</span>
              <span>{{ tpl.domainHint }}</span>
            </div>
          </article>
        </div>
      </section>

      <div v-else ref="catalog" class="library">
        <aside class="surface-card">
          <div class="tools">
            <a-input
              v-model:value="query"
              allow-clear
              size="small"
              :placeholder="`搜索${label}标题、错误码或手册`"
              aria-label="搜索资料"
            >
              <template #prefix><SearchOutlined /></template>
            </a-input>
            <a-select
              v-model:value="filter"
              size="small"
              aria-label="资料状态"
              :options="[
                { value: 'all', label: '全部状态' },
                { value: 'edited', label: '本地编辑' },
                { value: 'active', label: '使用中' },
                { value: 'disabled', label: '已停用' },
              ]"
            />
          </div>
          <div v-if="group || activeDomain" class="active-group">
            <span>
              {{ group ? `${chartKey.startsWith('scope-') ? '适用条件' : '核对步骤'} · ${group.label}` : '已按业务域筛选' }}
            </span>
            <button @click="chartKey = ''; activeDomain = ''">清除筛选</button>
          </div>
          <div class="column-labels"><span>序号</span><span>{{ label }}名称</span><span>状态</span></div>
          <div ref="list" class="list">
            <button
              v-for="(row, i) in rows"
              :key="row.id"
              :aria-pressed="selected?.id === row.id"
              @click="showDetail(row.id)"
            >
              <span class="number">{{ String((page - 1) * size + i + 1).padStart(2, '0') }}</span>
              <span class="row-text">
                <span class="title" :title="row.title">{{ row.title }}</span>
                <span class="preview" :title="summary(row)">{{ summary(row) }}</span>
              </span>
              <small :class="{ active: !row.disabled, local: !row.disabled && row.revision > 0 }">{{ status(row) }}</small>
            </button>
            <p v-if="!rows.length" class="hint">
              {{ loading ? '正在读取…' : records.length ? '没有匹配的条目' : `暂无${label}，可从右上角新增` }}
            </p>
          </div>
          <footer class="pagination">
            <span>共 {{ visible.length }} 条</span>
            <nav v-if="pageCount > 1" aria-label="资料分页">
              <button aria-label="上一页" :disabled="page === 1" @click="changePage(page - 1)"><LeftOutlined /></button>
              <input
                :key="page"
                :value="page"
                aria-label="页码"
                inputmode="numeric"
                :maxlength="String(pageCount).length"
                @focus="($event.target as HTMLInputElement).select()"
                @change="jump"
                @keydown.enter.prevent="($event.target as HTMLInputElement).blur()"
                @keydown.esc="($event.target as HTMLInputElement).value = String(page)"
              />
              <span class="slash">/</span><span>{{ pageCount }}</span>
              <button aria-label="下一页" :disabled="page === pageCount" @click="changePage(page + 1)"><RightOutlined /></button>
            </nav>
          </footer>
        </aside>

        <article v-if="selected" ref="editor" class="surface-card detail">
        <button class="back" @click="catalog?.scrollIntoView({ block: 'start' })"><LeftOutlined />返回目录</button>
        <header>
          <div class="doc-heading">
            <div>
              <h2>
                {{ selected.title }}
                <span class="state" :class="{ enabled: !selected.disabled }">{{ status(selected) }}</span>
                <span v-if="tab === 'experience' && selected.caseKey" class="origin-pill">报告核实</span>
              </h2>
              <small>{{ platform.current.name }} · {{ tab === 'knowledge' ? '平台知识' : '排障经验' }}</small>
            </div>
          </div>
          <a-button size="small" @click="edit(selected)"><EditOutlined />编辑{{ label }}</a-button>
        </header>

        <div :key="selected.id" class="detail-scroll" tabindex="0" aria-label="资料正文">
          <!-- 排障经验反向链接到平台知识 -->
          <div v-if="linkedKnowledgeRule" class="linked-bar">
            <span>关联平台知识</span>
            <button type="button" class="rel-chip blue" @click="jumpToRule(linkedKnowledgeRule.id)">
              ↗ {{ linkedKnowledgeRule.title }}
            </button>
            <small v-if="selected.expiresAt">引用期限 {{ selected.expiresAt }}</small>
          </div>

          <section class="conditions">
            <h3>适用条件</h3>
            <div>
              <span v-for="(item, i) in conditions" :key="i">{{ item }}</span>
              <span v-if="!conditions.length">未限定</span>
            </div>
          </section>

          <!-- 平台知识的关联手册与关联经验快速跳转 -->
          <section v-if="relatedRules.length || relatedMemories.length" class="conditions">
            <h3>关联知识</h3>
            <div>
              <button
                v-for="rel in relatedRules.slice(0, 5)"
                :key="rel.targetId"
                type="button"
                class="rel-chip"
                :title="rel.reason"
                @click="jumpToRule(rel.targetId)"
              >
                ↗ {{ rel.targetTitle }}
              </button>
              <button
                v-if="relatedMemories.length"
                type="button"
                class="rel-chip mint"
                @click="switchTab('experience', relatedMemories[0].id)"
              >
                ✦ {{ relatedMemories.length }} 条关联排障经验
              </button>
            </div>
          </section>

          <section class="instructions">
            <h3>核对方法</h3>
            <ol v-if="methods.length">
              <li v-for="(line, i) in methods" :key="i"><span>{{ i + 1 }}</span><p>{{ line }}</p></li>
            </ol>
            <p v-else class="hint">尚未提供核对方法</p>
          </section>

          <dl class="meta-dl">
            <dt><SafetyOutlined />结论限制</dt><dd>{{ selected.limit || '未填写' }}</dd>
            <template v-if="activeRule?.runbook && activeRule.guidance?.length">
              <dt><BookOutlined />关联手册</dt><dd class="identifier">{{ activeRule.runbook }}</dd>
            </template>
            <template v-if="selected.expiresAt">
              <dt>引用期限</dt><dd>{{ selected.expiresAt }} · {{ selected.caseKey }}</dd>
            </template>
            <dt><LinkOutlined />依据来源</dt><dd class="identifier">{{ selected.source }}</dd>
            <template v-if="selected.revision">
              <dt><EditOutlined />变更说明</dt><dd>{{ selected.reason }}</dd>
            </template>
            <template v-if="selected.revision && original">
              <dt><FileTextOutlined />发布版对照</dt><dd>{{ original.title }}<br>{{ original.method }}</dd>
            </template>
          </dl>

          <!-- 保留本地修订历史差异对照，美化为精致圆角卡片 -->
          <details v-if="archives.length" class="archives">
            <summary>本地修订历史（{{ archives.length }}）</summary>
            <p class="arch-hint">仅本标签页，每条最多 10 个旧版本。暖橙高亮字段与当前版本不同。</p>
            <details v-for="item in archives" :key="item.row.revision" class="arch-item">
              <summary>v{{ item.row.revision }} · {{ item.row.reason }} · {{ new Date(item.archivedAt).toLocaleString() }} 归档</summary>
              <dl>
                <template v-for="(text, key) in compareFields" :key="key">
                  <dt>{{ text }}</dt>
                  <dd :class="{ changed: item.row[key] !== selected[key] }">
                    {{ key === 'disabled' ? (item.row.disabled ? '已停用' : '使用中') : item.row[key] || '—' }}
                    <strong v-if="item.row[key] !== selected[key]">（与当前不同）</strong>
                  </dd>
                </template>
              </dl>
            </details>
          </details>
        </div>

        <footer v-if="selected.revision">
          <a-button size="small" @click="toggle(selected)">{{ selected.disabled ? '恢复使用' : '停用本地条目' }}</a-button>
          <a-popconfirm title="确认移除本地修改及其修订历史？此操作无法撤销。" ok-text="确认" cancel-text="取消" @confirm="save(selected, true)">
            <a-button size="small" danger>{{ original ? '还原发布版' : '删除本地条目' }}</a-button>
          </a-popconfirm>
        </footer>
      </article>

        <article v-else class="surface-card blank">
          <BookOutlined />
          <h2>{{ records.length ? '没有匹配的资料' : loading ? '正在读取平台规则' : '暂无资料' }}</h2>
          <p>{{ records.length ? '尝试更短的关键词，或切换资料状态。' : '可新增本地条目，记录适用条件、核对步骤和依据来源。' }}</p>
          <a-button v-if="records.length" size="small" @click="resetFilters">清空筛选</a-button>
          <a-button v-else size="small" @click="edit()">新增{{ label }}</a-button>
        </article>
      </div>
    </template>
  </div>
</template>

<style scoped>
.local-note {
  display: flex;
  gap: 5px;
  align-items: center;
  margin-left: auto;
  color: var(--text-muted);
  font-size: 11.5px;
}

.tab-badge {
  display: inline-grid;
  place-items: center;
  padding: 0 5px;
  min-width: 19px;
  height: 17px;
  border-radius: 99px;
  background: var(--surface-2);
  color: var(--text-secondary);
  font-size: 11px;
  font-variant-numeric: tabular-nums;
}

.view-tabs button[aria-pressed="true"] .tab-badge {
  background: var(--accent-soft);
  color: var(--accent);
}

.view-tabs button {
  display: inline-flex;
  gap: 6px;
  align-items: center;
}

.starter-shell {
  display: flex;
  flex-direction: column;
  gap: 12px;
}

.starter-hero {
  padding: 22px 24px;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 20px;
  flex-wrap: wrap;
  background:
    radial-gradient(400px 180px at 88% 18%, rgba(255, 159, 67, 0.1), transparent 70%),
    var(--surface);
}

.hero-copy h2 {
  margin: 0 0 6px;
  font-size: 16px;
  font-weight: 600;
  color: var(--text-primary);
}

.hero-copy p {
  margin: 0;
  font-size: 12.5px;
  color: var(--text-secondary);
  max-width: 580px;
  line-height: 1.65;
}

.gallery-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  padding: 2px 2px 0;
  flex-wrap: wrap;
}

.gallery-head h3 {
  margin: 0;
  font-size: 13px;
  font-weight: 600;
  color: var(--text-primary);
}

.gallery-head span {
  font-size: 11.5px;
  color: var(--text-muted);
}

.starter-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 12px;
}

.tpl-gallery-card {
  padding: 14px 16px;
  display: flex;
  flex-direction: column;
  gap: 10px;
  cursor: pointer;
  transition: border-color 180ms ease, transform 180ms cubic-bezier(0.22, 1, 0.36, 1), background 180ms ease;
}

.tpl-gallery-card:hover {
  border-color: rgba(255, 159, 67, 0.45);
  background: var(--surface-subtle);
  transform: translateY(-2px);
}

.tgc-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
}

.tgc-left {
  display: flex;
  align-items: center;
  gap: 10px;
  min-width: 0;
}

.tgc-ico {
  width: 30px;
  height: 30px;
  border-radius: 8px;
  display: grid;
  place-items: center;
  font-size: 12.5px;
  font-weight: 700;
  flex: none;
}

.tgc-left h4 {
  margin: 0;
  font-size: 13.5px;
  font-weight: 600;
  color: var(--text-primary);
}

.tgc-left small {
  font-size: 11px;
  color: var(--text-muted);
}

.tgc-btn {
  height: 25px;
  padding: 0 9px;
  border-radius: 6px;
  border: 1px solid var(--border);
  background: var(--surface-subtle);
  color: var(--text-secondary);
  font-size: 11px;
  cursor: pointer;
  flex: none;
  transition: border-color 150ms ease, color 150ms ease, background 150ms ease;
}

.tpl-gallery-card:hover .tgc-btn {
  border-color: var(--brand-border);
  background: var(--accent-soft);
  color: var(--accent);
}

.tgc-steps {
  background: #121212;
  border: 1px solid var(--border-soft);
  border-radius: 8px;
  padding: 9px 11px;
  display: flex;
  flex-direction: column;
  gap: 5px;
  font-size: 11.5px;
  color: var(--text-secondary);
}

.tgc-steps div {
  display: flex;
  gap: 7px;
  line-height: 1.45;
}

.tgc-steps b {
  color: var(--accent);
  font-weight: 600;
  font-variant-numeric: tabular-nums;
}

.tgc-foot {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  font-size: 11px;
  color: var(--text-muted);
}

.back {
  display: none;
}

.library {
  display: grid;
  grid-template-columns: minmax(320px, 36%) minmax(0, 1fr);
  align-items: start;
  gap: 12px;
  font-variant-numeric: tabular-nums;
}

aside,
article,
.tools > *,
.doc-heading > div {
  min-width: 0;
}

aside {
  display: flex;
  flex-direction: column;
  overflow: hidden;
  background: var(--surface);
}

.active-group {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  padding: 0 12px 8px;
  color: var(--accent);
  font-size: 11.5px;
}

.active-group button {
  cursor: pointer;
  background: none;
  border: 0;
  color: var(--text-secondary);
  padding: 0;
}

.library {
  --panel-height: clamp(360px, calc(100dvh - 380px), 520px);
}

.library > aside,
.library > article,
.library > .example {
  height: var(--panel-height);
  overflow: hidden;
}

.list,
.detail-scroll,
.editor .fields {
  overflow-y: auto;
  scrollbar-width: thin;
  min-height: 0;
  flex: 1;
}

.editor,
.editor form,
.detail-scroll {
  display: flex;
  flex-direction: column;
}

.tools {
  display: grid;
  grid-template-columns: minmax(0, 1fr) 98px;
  gap: 8px;
  padding: 11px 12px;
}

.column-labels,
.list button {
  display: grid;
  grid-template-columns: 28px minmax(0, 1fr) 62px;
  align-items: center;
  column-gap: 8px;
  padding: 0 9px;
  text-align: left;
}

.column-labels {
  margin: 0 6px;
  min-height: 28px;
  color: var(--text-muted);
  font-size: 11px;
}

.list {
  margin: 0 6px 8px;
}

/* 彻底取消左侧竖条，改用干净柔和微亮底色 + 暖橙序号 */
.list button {
  width: 100%;
  min-height: 44px;
  border: 1px solid transparent;
  border-radius: 7px;
  background: none;
  color: var(--text-secondary);
  cursor: pointer;
  line-height: 18px;
  transition: background 120ms ease, border-color 120ms ease;
}

.list button:hover:not(:disabled, [aria-pressed="true"]) {
  background: var(--surface-subtle);
  color: var(--text-primary);
}

.list button[aria-pressed="true"] {
  background: var(--surface-hover);
  border-color: var(--border);
  color: var(--text-primary);
}

.number,
.hint,
small,
footer {
  font-size: 11.5px;
  color: var(--text-secondary);
}

.number {
  color: var(--text-muted);
  text-align: center;
}

[aria-pressed="true"] .number {
  color: var(--accent);
  font-weight: 600;
}

.row-text {
  display: grid;
  min-width: 0;
  gap: 2px;
}

.title {
  white-space: nowrap;
  text-overflow: ellipsis;
  overflow: hidden;
  font-size: 12.5px;
  font-weight: 500;
  color: var(--text-primary);
}

.preview {
  white-space: nowrap;
  text-overflow: ellipsis;
  overflow: hidden;
  color: var(--text-muted);
  font-size: 11px;
}

.list small {
  display: inline-flex;
  align-items: center;
  justify-self: end;
  gap: 5px;
  white-space: nowrap;
  font-size: 11px;
}

.list small::before {
  content: '';
  height: 5px;
  width: 5px;
  border-radius: 50%;
  background: var(--text-muted);
}

.list small.active::before {
  background: var(--success);
}

.list small.local {
  color: var(--accent);
}

.list small.local::before {
  background: var(--accent);
}

.pagination {
  height: 42px;
  padding: 0 12px;
  background: #131313;
  border-top: 1px solid var(--border-soft);
  display: flex;
  align-items: center;
  justify-content: space-between;
}

.pagination nav {
  display: inline-grid;
  grid-template-columns: 24px 32px 8px minmax(18px, auto) 24px;
  align-items: center;
  justify-items: center;
  gap: 4px;
}

.pagination button,
.pagination input {
  height: 24px;
  border: 1px solid var(--border);
  border-radius: 5px;
  color: var(--text-primary);
  background: var(--surface-subtle);
  text-align: center;
  font-size: 12px;
}

.pagination input {
  width: 32px;
}

.pagination button {
  width: 24px;
  cursor: pointer;
}

.pagination button:disabled {
  opacity: 0.4;
  cursor: default;
}

article {
  padding: 15px 18px;
  overflow-wrap: anywhere;
  min-height: 0;
}

.detail {
  display: flex;
  flex-direction: column;
}

.detail header {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 10px;
  padding-bottom: 12px;
  border-bottom: 1px solid var(--border-soft);
}

.detail h2 {
  font-size: 15px;
  line-height: 1.4;
  font-weight: 600;
  margin: 0 0 3px;
}

.state,
.origin-pill {
  display: inline-block;
  font-size: 10.5px;
  font-weight: 500;
  vertical-align: middle;
  padding: 1px 6px;
  border-radius: 4px;
  margin-left: 6px;
  color: var(--text-muted);
  background: var(--surface-2);
}

.state.enabled {
  color: var(--success);
  background: var(--success-soft);
}

.origin-pill {
  color: var(--accent);
  background: var(--accent-soft);
}

.linked-bar {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
  margin-top: 12px;
  padding: 7px 10px;
  border-radius: 8px;
  background: var(--surface-subtle);
  border: 1px solid var(--border-soft);
  font-size: 11.5px;
  color: var(--text-muted);
}

.linked-bar small {
  margin-left: auto;
}

h3 {
  font-size: 12px;
  font-weight: 600;
  color: var(--text-secondary);
  margin: 0;
  line-height: 22px;
}

.conditions {
  display: flex;
  align-items: baseline;
  gap: 12px;
  margin: 12px 0;
}

.conditions h3 {
  flex: none;
  width: 56px;
}

.conditions > div {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}

.conditions span {
  background: var(--surface-subtle);
  border: 1px solid var(--border);
  color: var(--text-primary);
  padding: 2px 8px;
  border-radius: 5px;
  font-size: 11.5px;
}

.rel-chip {
  border: 1px solid var(--border);
  background: var(--surface-subtle);
  color: var(--blue-text);
  border-radius: 5px;
  padding: 2px 8px;
  font-size: 11.5px;
  cursor: pointer;
}

.rel-chip:hover {
  border-color: var(--border-strong);
  background: var(--surface-hover);
}

.rel-chip.mint {
  color: var(--success);
  background: var(--success-soft);
  border-color: transparent;
}

.instructions {
  padding-bottom: 14px;
}

ol {
  display: grid;
  gap: 9px;
  list-style: none;
  padding: 0;
  margin: 9px 0 0;
}

li {
  position: relative;
  display: grid;
  grid-template-columns: 20px minmax(0, 1fr);
  align-items: start;
  gap: 10px;
}

li:not(:last-child)::before {
  content: '';
  position: absolute;
  top: 22px;
  bottom: -8px;
  left: 9px;
  width: 1px;
  background: var(--border);
}

li span {
  display: grid;
  place-items: center;
  width: 20px;
  height: 20px;
  border-radius: 50%;
  background: var(--accent-soft);
  border: 1px solid var(--brand-border);
  font-size: 11px;
  font-weight: 600;
  color: var(--accent);
}

li p {
  margin: 0;
  color: var(--text-primary);
  line-height: 1.65;
  font-size: 12.5px;
  white-space: pre-wrap;
}

.meta-dl,
.archives dl {
  display: grid;
  grid-template-columns: 88px minmax(0, 1fr);
  gap: 8px 10px;
  margin: auto 0 0;
  padding: 11px 13px;
  border-radius: 8px;
  background: #131313;
  border: 1px solid var(--border-soft);
  font-size: 12px;
  line-height: 1.6;
}

dt {
  color: var(--text-muted);
  display: flex;
  align-items: baseline;
  gap: 6px;
}

dd {
  white-space: pre-wrap;
  margin: 0;
  color: var(--text-primary);
}

.identifier {
  font-family: ui-monospace, Consolas, monospace;
  font-size: 11.5px;
  color: var(--text-secondary);
}

.archives {
  margin-top: 12px;
  padding: 10px 12px;
  border-radius: 8px;
  background: var(--surface-subtle);
  border: 1px solid var(--border-soft);
  font-size: 12px;
}

.archives summary {
  cursor: pointer;
  color: var(--text-primary);
  font-weight: 500;
}

.arch-hint {
  margin: 6px 0 8px;
  font-size: 11.5px;
  color: var(--text-muted);
}

.arch-item {
  margin-top: 8px;
  padding-top: 8px;
  border-top: 1px solid var(--border-soft);
}

.archives .changed {
  color: var(--accent);
  font-weight: 500;
}

.detail footer,
.editor footer {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-top: 12px;
  padding-top: 10px;
  border-top: 1px solid var(--border-soft);
}

.doc-icon {
  width: 34px;
  height: 34px;
  display: grid;
  place-items: center;
  border-radius: 8px;
  background: var(--accent-soft);
  color: var(--accent);
  font-size: 16px;
}

.blank {
  text-align: center;
  color: var(--text-secondary);
  padding: 60px 16px;
}

@media (max-width: 900px) {
  .library,
  .starter-grid {
    grid-template-columns: minmax(0, 1fr);
  }

  .library > aside {
    height: 300px;
  }

  .library > article {
    height: auto;
    min-height: 340px;
  }
}
</style>
