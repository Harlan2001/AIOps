<script setup lang="ts">
import { computed, reactive, ref, watch } from 'vue'
import {
  ArrowLeftOutlined,
  CheckCircleOutlined,
  CloseOutlined,
  DeleteOutlined,
  ExclamationCircleOutlined,
  PlusOutlined,
} from '@ant-design/icons-vue'
import type { PlatformId } from '@/constants/platforms'
import type { Experience } from '@/stores/experience'
import type { RuleItem } from '@/types/contract'
import { conditionsOf, methodsOf } from './distribution'
import { classifyRuleDomain, domainsForPlatform } from './knowledgeGraph'
import {
  detectSensitiveHints,
  detectTtlPreset,
  templatesForPlatform,
  ttlPresetIso,
  type ExperienceTemplate,
} from './experienceTemplates'

const props = defineProps<{
  draft: Experience
  tab: 'knowledge' | 'experience'
  platform: PlatformId
  platformName: string
  rules: RuleItem[]
  initialTemplateId?: string
}>()

const emit = defineEmits<{
  save: [row: Experience]
  cancel: []
}>()

// 独立本地编辑副本，避免直接修改父组件 prop
const form = reactive<Experience>({ ...props.draft })
const label = computed(() => (props.tab === 'experience' ? '经验' : '知识'))
const isEdit = computed(() => Boolean(form.revision || !form.id.startsWith('local-')))
const templates = computed(() => templatesForPlatform(props.platform))
const activeTemplateId = ref(props.initialTemplateId ?? '')

// 条件胶囊交互：保留与 form.scope 的双向同步
const scopeInput = ref('')
const scopeTags = computed(() => conditionsOf(form.scope))

function setScopeTags(tags: string[]) {
  form.scope = tags.join(' · ')
}

function addScopeTag() {
  const raw = scopeInput.value.trim()
  if (!raw) return
  const incoming = conditionsOf(raw)
  const merged = [...scopeTags.value]
  for (const tag of incoming) {
    if (!merged.includes(tag)) merged.push(tag)
  }
  setScopeTags(merged)
  scopeInput.value = ''
}

function removeScopeTag(idx: number) {
  const next = scopeTags.value.filter((_, i) => i !== idx)
  setScopeTags(next)
}

// 结构化步骤条交互：每行一条核对步骤，仍按换行符存入 form.method
const stepRows = ref<string[]>([])

function syncStepsFromMethod(method: string) {
  const parsed = methodsOf(method)
  stepRows.value = parsed.length ? parsed : ['']
}

syncStepsFromMethod(form.method)

watch(
  () => props.draft,
  next => {
    Object.assign(form, next)
    syncStepsFromMethod(next.method)
    activeTemplateId.value = props.initialTemplateId ?? ''
  },
)

function updateStep(index: number, value: string) {
  // 支持一次粘贴多行步骤自动拆分
  if (value.includes('\n')) {
    const pieces = methodsOf(value)
    if (pieces.length > 1) {
      stepRows.value.splice(index, 1, ...pieces)
      flushSteps()
      return
    }
  }
  stepRows.value[index] = value
  flushSteps()
}

function addStep() {
  stepRows.value.push('')
}

function removeStep(index: number) {
  if (stepRows.value.length <= 1) {
    stepRows.value = ['']
  } else {
    stepRows.value.splice(index, 1)
  }
  flushSteps()
}

function flushSteps() {
  form.method = stepRows.value
    .map(s => s.trim())
    .filter(Boolean)
    .join('\n')
}

// 关联平台知识规则选择（选中后写入 source，从而在星系图谱中自动挂接）
const ruleOptions = computed(() =>
  props.rules.map(r => ({
    value: r.id,
    label: `${r.title} (${r.id})`,
  })),
)

const linkedRule = computed(() =>
  props.rules.find(
    r =>
      form.source === r.id ||
      form.source.toLowerCase().includes(r.id.toLowerCase()),
  ),
)

function onPickRule(ruleId: string | undefined) {
  if (!ruleId) return
  form.source = ruleId
  const found = props.rules.find(r => r.id === ruleId)
  if (found && !form.scope.trim()) {
    const hints = [...(found.keywords ?? []), ...(found.err_codes ?? [])].slice(0, 3)
    if (hints.length) form.scope = hints.join(' · ')
  }
}

// 有效期快选
const ttlPreset = computed(() => detectTtlPreset(form.expiresAt))
function setTtl(days: number | null) {
  form.expiresAt = ttlPresetIso(days)
}

// 套用场景模板
function applyTemplate(tpl: ExperienceTemplate) {
  activeTemplateId.value = tpl.id
  form.title = tpl.title
  form.scope = tpl.scope
  stepRows.value = [...tpl.steps]
  flushSteps()
  form.limit = tpl.limit
  form.reason = tpl.reason
  form.expiresAt = ttlPresetIso(tpl.ttlDays)
  if (tpl.preferredRuleId && props.rules.some(r => r.id === tpl.preferredRuleId)) {
    form.source = tpl.preferredRuleId
  } else if (!form.source.trim()) {
    form.source = `${props.platform}_${tpl.id}_template`
  }
}

function clearDraft() {
  activeTemplateId.value = ''
  form.title = ''
  form.scope = ''
  stepRows.value = ['']
  form.method = ''
  form.limit = ''
  form.source = ''
  form.reason = ''
  form.expiresAt = undefined
}

const canSave = computed(() =>
  [form.title, form.method, form.source, form.reason].every(s => s.trim()),
)

// 实时预览与脱敏自检
const previewSteps = computed(() => methodsOf(form.method))
const targetDomain = computed(() => {
  const domains = domainsForPlatform(props.platform)
  const domId = linkedRule.value
    ? classifyRuleDomain(props.platform, linkedRule.value)
    : classifyRuleDomain(props.platform, {
        id: form.id,
        title: form.title,
        keywords: [form.scope, form.source],
      })
  return domains.find(d => d.id === domId) ?? domains[0]
})

const sensitiveWarnings = computed(() =>
  detectSensitiveHints([
    form.title,
    form.scope,
    form.method,
    form.limit,
    form.source,
    form.reason,
  ]),
)

function submitForm() {
  if (scopeInput.value.trim()) addScopeTag()
  flushSteps()
  if (!canSave.value) return
  emit('save', { ...form })
}
</script>

<template>
  <section class="ed-shell" aria-label="资料编辑工作台">
    <!-- 顶部操作栏 -->
    <div class="ed-topbar">
      <div class="ed-top-left">
        <button type="button" class="back-pill" @click="emit('cancel')">
          <ArrowLeftOutlined />返回列表
        </button>
        <h2>{{ isEdit ? '编辑' : '新增' }}{{ tab === 'experience' ? '排障经验' : '平台知识' }}</h2>
        <span class="ed-sub">{{ platformName }} · 仅保存在当前工作台标签页，不会发布到诊断引擎</span>
      </div>
      <div class="ed-top-right">
        <a-button v-if="!isEdit" size="small" @click="clearDraft">清空重写</a-button>
      </div>
    </div>

    <!-- 快捷运维场景模板条（仅在排障经验模式显示） -->
    <div v-if="tab === 'experience'" class="surface-card tpl-strip">
      <div class="tpl-head">
        <h3>
          场景模板快选
          <small>点击一键填入脱敏结构骨架，所有字段均可自由修改</small>
        </h3>
        <span v-if="activeTemplateId" class="tpl-active-note">
          已套用：{{ templates.find(t => t.id === activeTemplateId)?.name }}
        </span>
      </div>
      <div class="tpl-grid">
        <button
          v-for="tpl in templates"
          :key="tpl.id"
          type="button"
          class="tpl-card"
          :class="{ active: activeTemplateId === tpl.id }"
          @click="applyTemplate(tpl)"
        >
          <div class="tpl-top">
            <span class="tpl-ico" :style="{ color: tpl.color, background: `${tpl.color}22` }">{{ tpl.icon }}</span>
            <span v-if="activeTemplateId === tpl.id" class="tpl-badge">使用中</span>
          </div>
          <span class="tpl-name">{{ tpl.name }}</span>
          <span class="tpl-desc">{{ tpl.summary }}</span>
        </button>
      </div>
    </div>

    <!-- 主体左右双栏：左侧三段式表单 + 右侧实时卡片预览与脱敏自检 -->
    <div class="ed-grid">
      <form class="surface-card form-card" @submit.prevent="submitForm">
        <!-- 分组 1：基本信息与知识关联 -->
        <div class="sec-box">
          <div class="sec-head">
            <span><i class="sec-dot" />1. 基本信息与知识关联</span>
            <small>{{ tab === 'experience' ? '关联平台知识后，将自动挂接到星系图谱' : '定义规则名称与匹配范围' }}</small>
          </div>

          <div class="field-grid">
            <div class="field wide">
              <label class="flabel" for="exp-title">
                <span>标题 <em class="req">*</em></span>
                <small>{{ form.title.length }} / 100</small>
              </label>
              <a-input
                id="exp-title"
                v-model:value="form.title"
                :maxlength="100"
                placeholder="例如：早盘 BIS 机构查询缺 instId 排查经验"
              />
            </div>

            <div v-if="tab === 'experience' && rules.length" class="field">
              <label class="flabel"><span>关联平台知识（可选）</span></label>
              <a-select
                :value="linkedRule?.id"
                allow-clear
                show-search
                option-filter-prop="label"
                placeholder="选择关联的知识规则"
                :options="ruleOptions"
                @change="(val: unknown) => onPickRule(val as string | undefined)"
              />
            </div>

            <div class="field" :class="{ wide: tab !== 'experience' || !rules.length }">
              <label class="flabel" for="exp-source"><span>依据来源 <em class="req">*</em></span></label>
              <a-input
                id="exp-source"
                v-model:value="form.source"
                placeholder="手册章节或已核实的案例编号"
              />
            </div>

            <div class="field wide">
              <label class="flabel" for="exp-scope">
                <span>适用条件</span>
                <small>回车添加标签胶囊，也可直接输入服务名或错误码</small>
              </label>
              <div class="chip-box">
                <span v-for="(tag, idx) in scopeTags" :key="`${tag}-${idx}`" class="scope-chip">
                  {{ tag }}
                  <button type="button" aria-label="移除条件" @click="removeScopeTag(idx)">
                    <CloseOutlined />
                  </button>
                </span>
                <input
                  id="exp-scope"
                  v-model="scopeInput"
                  class="chip-input"
                  placeholder="服务、错误码或触发条件（回车添加）"
                  @keydown.enter.prevent="addScopeTag"
                  @blur="addScopeTag"
                />
              </div>
            </div>
          </div>
        </div>

        <!-- 分组 2：核对步骤与结论边界 -->
        <div class="sec-box">
          <div class="sec-head">
            <span><i class="sec-dot blue" />2. 核对方法与结论边界</span>
            <small>按顺序填写可复现的核查步骤，支持粘贴多行自动拆分</small>
          </div>

          <div class="steps-editor">
            <div v-for="(step, idx) in stepRows" :key="idx" class="step-row">
              <span class="step-num">{{ idx + 1 }}</span>
              <a-input
                :value="step"
                :placeholder="idx === 0 ? '第 1 步：核查日志、报文或业务库证据' : `第 ${idx + 1} 步核对动作`"
                @update:value="(val: unknown) => updateStep(idx, String(val ?? ''))"
              />
              <button
                type="button"
                class="step-remove"
                aria-label="删除步骤"
                @click="removeStep(idx)"
              >
                <DeleteOutlined />
              </button>
            </div>
            <button type="button" class="add-step-btn" @click="addStep">
              <PlusOutlined />添加核对步骤
            </button>
          </div>

          <div class="field wide" style="margin-top: 10px">
            <label class="flabel" for="exp-limit"><span>结论限制</span></label>
            <a-input
              id="exp-limit"
              v-model:value="form.limit"
              placeholder="哪些结论仍需现场核实"
            />
          </div>
        </div>

        <!-- 分组 3：变更说明与引用周期 -->
        <div class="sec-box">
          <div class="sec-head">
            <span><i class="sec-dot mint" />3. 变更说明与生效设置</span>
          </div>
          <div class="field-grid">
            <div class="field" :class="{ wide: tab !== 'experience' }">
              <label class="flabel" for="exp-reason"><span>变更说明 <em class="req">*</em></span></label>
              <a-input
                id="exp-reason"
                v-model:value="form.reason"
                placeholder="记录新增或修改的原因"
              />
            </div>

            <div v-if="tab === 'experience'" class="field">
              <span class="flabel"><span>引用有效期</span></span>
              <div class="ttl-pills" role="group" aria-label="引用有效期">
                <button type="button" :aria-pressed="ttlPreset === 'forever'" @click="setTtl(null)">长期使用</button>
                <button type="button" :aria-pressed="ttlPreset === '7'" @click="setTtl(7)">7 天</button>
                <button type="button" :aria-pressed="ttlPreset === '30'" @click="setTtl(30)">30 天试验</button>
                <button type="button" :aria-pressed="ttlPreset === '90'" @click="setTtl(90)">90 天</button>
              </div>
            </div>
          </div>
        </div>

        <footer class="form-foot">
          <a-checkbox v-model:checked="form.disabled">停用本地条目</a-checkbox>
          <a-space>
            <a-button size="small" @click="emit('cancel')">取消</a-button>
            <a-button size="small" html-type="submit" type="primary" :disabled="!canSave">保存修改</a-button>
          </a-space>
        </footer>
      </form>

      <!-- 右侧：实时生效卡片预览 + 本地脱敏自检 -->
      <aside class="preview-col" aria-label="实时预览与自检">
        <div class="surface-card prev-card">
          <div class="prev-top">
            <span>实时卡片预览</span>
            <span v-if="targetDomain" class="domain-link">
              <i :style="{ background: targetDomain.color }" />
              将归入 {{ targetDomain.label }}
            </span>
          </div>

          <h3 class="prev-title">{{ form.title.trim() || `未命名${label}标题` }}</h3>
          <div class="prev-badges">
            <span class="pbadge" :class="form.disabled ? 'muted' : 'orange'">
              {{ form.disabled ? '已停用草稿' : form.expiresAt ? '试验期有效' : '长期使用' }}
            </span>
            <span v-if="linkedRule" class="pbadge blue">↗ {{ linkedRule.title }}</span>
            <span v-if="form.caseKey" class="pbadge mint">报告核实</span>
          </div>

          <div class="prev-sec">适用条件</div>
          <div class="prev-chips">
            <span v-for="(tag, i) in scopeTags" :key="i">{{ tag }}</span>
            <span v-if="!scopeTags.length" class="empty-chip">暂未限定条件</span>
          </div>

          <div class="prev-sec">核对方法</div>
          <ol v-if="previewSteps.length" class="prev-steps">
            <li v-for="(line, i) in previewSteps" :key="i">
              <b>{{ i + 1 }}</b>
              <span>{{ line }}</span>
            </li>
          </ol>
          <p v-else class="prev-empty">在左侧补充核对步骤后，将自动编号呈现…</p>

          <dl class="prev-meta">
            <dt>结论限制</dt>
            <dd>{{ form.limit.trim() || '建议写明仍需现场复核的边界条件' }}</dd>
            <dt>依据来源</dt>
            <dd class="mono">{{ form.source.trim() || '待填写' }}</dd>
            <dt>变更说明</dt>
            <dd>{{ form.reason.trim() || '待填写' }}</dd>
          </dl>
        </div>

        <div class="surface-card check-card">
          <h4>脱敏与完整度自检</h4>
          <ul class="chk-list">
            <li :class="canSave ? 'ok' : 'wait'">
              <span>必填字段（标题 / 步骤 / 来源 / 说明）</span>
              <strong><CheckCircleOutlined v-if="canSave" /><ExclamationCircleOutlined v-else /> {{ canSave ? '已齐备' : '待补全' }}</strong>
            </li>
            <li :class="form.limit.trim() ? 'ok' : 'wait'">
              <span>已声明结论限制，避免过度归因</span>
              <strong>{{ form.limit.trim() ? '✓ 通过' : '建议补充' }}</strong>
            </li>
            <li :class="sensitiveWarnings.length ? 'warn' : 'ok'">
              <span>敏感信息本地提醒（密码 / 密钥 / 手机号）</span>
              <strong>{{ sensitiveWarnings.length ? sensitiveWarnings[0] : '✓ 未检出' }}</strong>
            </li>
            <li v-if="tab === 'experience'" :class="linkedRule ? 'ok' : 'neutral'">
              <span>知识星系图谱挂接</span>
              <strong>{{ linkedRule ? '✓ 已关联规则' : '独立经验' }}</strong>
            </li>
          </ul>
        </div>
      </aside>
    </div>
  </section>
</template>

<style scoped>
.ed-shell {
  display: flex;
  flex-direction: column;
  gap: 12px;
}

.ed-topbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
}

.ed-top-left {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
}

.ed-top-left h2 {
  margin: 0;
  font-size: 15px;
  font-weight: 600;
  color: var(--text-primary);
}

.ed-sub {
  font-size: 11.5px;
  color: var(--text-muted);
}

.back-pill {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  height: 26px;
  padding: 0 9px;
  border-radius: 6px;
  border: 1px solid var(--border);
  background: var(--surface);
  color: var(--text-secondary);
  font-size: 11.5px;
  cursor: pointer;
  transition: background 150ms ease, color 150ms ease, border-color 150ms ease;
}

.back-pill:hover {
  background: var(--surface-hover);
  border-color: var(--border-strong);
  color: var(--text-primary);
}

.tpl-strip {
  padding: 11px 14px;
}

.tpl-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  margin-bottom: 9px;
  flex-wrap: wrap;
}

.tpl-head h3 {
  margin: 0;
  font-size: 12.5px;
  font-weight: 600;
  color: var(--text-primary);
}

.tpl-head small {
  margin-left: 8px;
  font-weight: 400;
  font-size: 11px;
  color: var(--text-muted);
}

.tpl-active-note {
  font-size: 11px;
  color: var(--accent);
}

.tpl-grid {
  display: grid;
  grid-template-columns: repeat(5, minmax(0, 1fr));
  gap: 8px;
}

.tpl-card {
  text-align: left;
  padding: 9px 10px;
  border-radius: 8px;
  background: #121212;
  border: 1px solid var(--border-soft);
  display: flex;
  flex-direction: column;
  gap: 4px;
  cursor: pointer;
  transition: border-color 160ms ease, background 160ms ease, transform 160ms cubic-bezier(0.22, 1, 0.36, 1);
}

.tpl-card:hover {
  border-color: #3a3a3a;
  background: #181818;
  transform: translateY(-1px);
}

.tpl-card.active {
  background: linear-gradient(180deg, rgba(255, 159, 67, 0.12), rgba(255, 159, 67, 0.03));
  border-color: rgba(255, 159, 67, 0.55);
}

.tpl-top {
  display: flex;
  align-items: center;
  justify-content: space-between;
}

.tpl-ico {
  width: 22px;
  height: 22px;
  border-radius: 6px;
  display: grid;
  place-items: center;
  font-size: 11px;
  font-weight: 700;
}

.tpl-badge {
  font-size: 10px;
  padding: 1px 6px;
  border-radius: 99px;
  background: var(--accent-soft);
  color: var(--accent);
}

.tpl-name {
  font-size: 12px;
  font-weight: 600;
  color: var(--text-primary);
  margin-top: 2px;
}

.tpl-desc {
  font-size: 10.5px;
  color: var(--text-muted);
  line-height: 1.38;
}

.ed-grid {
  display: grid;
  grid-template-columns: minmax(0, 1.36fr) minmax(300px, 0.9fr);
  gap: 12px;
  align-items: start;
}

.form-card {
  padding: 14px 16px;
  display: flex;
  flex-direction: column;
  gap: 12px;
}

.sec-box {
  background: #121212;
  border: 1px solid var(--border-soft);
  border-radius: 9px;
  padding: 11px 13px;
}

.sec-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  margin-bottom: 10px;
  flex-wrap: wrap;
}

.sec-head span {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  font-size: 12px;
  font-weight: 600;
  color: var(--text-primary);
}

.sec-head small {
  font-size: 11px;
  color: var(--text-muted);
}

.sec-dot {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: var(--accent);
}

.sec-dot.blue { background: var(--blue-text); }
.sec-dot.mint { background: var(--success); }

.field-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 10px;
}

.field {
  display: flex;
  flex-direction: column;
  gap: 5px;
  min-width: 0;
}

.field.wide {
  grid-column: 1 / -1;
}

.flabel {
  display: flex;
  align-items: center;
  justify-content: space-between;
  font-size: 11.5px;
  color: var(--text-secondary);
}

.flabel small {
  font-size: 10.5px;
  color: var(--text-muted);
}

.req {
  font-style: normal;
  color: var(--danger);
}

.chip-box {
  min-height: 34px;
  padding: 4px 8px;
  border-radius: 7px;
  border: 1px solid var(--border);
  background: #181818;
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px;
  transition: border-color 150ms ease;
}

.chip-box:focus-within {
  border-color: var(--accent);
}

.scope-chip {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  padding: 2px 7px;
  border-radius: 5px;
  background: #232323;
  border: 1px solid #333333;
  color: var(--text-primary);
  font-size: 11px;
}

.scope-chip button {
  border: 0;
  background: none;
  color: var(--text-muted);
  cursor: pointer;
  padding: 0;
  font-size: 9.5px;
  display: inline-flex;
  align-items: center;
}

.scope-chip button:hover {
  color: var(--danger);
}

.chip-input {
  flex: 1;
  min-width: 150px;
  border: 0;
  outline: none;
  background: transparent;
  color: var(--text-primary);
  font-size: 12px;
  height: 24px;
}

.chip-input::placeholder {
  color: var(--text-muted);
}

.steps-editor {
  display: flex;
  flex-direction: column;
  gap: 7px;
}

.step-row {
  display: grid;
  grid-template-columns: 22px minmax(0, 1fr) 26px;
  align-items: center;
  gap: 8px;
}

.step-num {
  width: 20px;
  height: 20px;
  border-radius: 50%;
  background: var(--accent-soft);
  border: 1px solid var(--brand-border);
  color: var(--accent);
  display: grid;
  place-items: center;
  font-size: 11px;
  font-weight: 700;
}

.step-remove {
  width: 26px;
  height: 26px;
  border-radius: 6px;
  border: 0;
  background: transparent;
  color: var(--text-muted);
  cursor: pointer;
  display: grid;
  place-items: center;
  transition: background 140ms ease, color 140ms ease;
}

.step-remove:hover {
  background: var(--danger-soft);
  color: var(--danger);
}

.add-step-btn {
  height: 28px;
  border-radius: 6px;
  border: 1px dashed #333333;
  background: transparent;
  color: var(--text-secondary);
  font-size: 11.5px;
  cursor: pointer;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 5px;
  transition: border-color 150ms ease, color 150ms ease, background 150ms ease;
}

.add-step-btn:hover {
  border-color: var(--accent);
  color: var(--accent);
  background: rgba(255, 159, 67, 0.06);
}

.ttl-pills {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}

.ttl-pills button {
  height: 30px;
  padding: 0 9px;
  border-radius: 6px;
  border: 1px solid var(--border);
  background: #181818;
  color: var(--text-secondary);
  font-size: 11.5px;
  cursor: pointer;
  transition: border-color 150ms ease, background 150ms ease, color 150ms ease;
}

.ttl-pills button:hover {
  border-color: #3d3d3d;
  color: var(--text-primary);
}

.ttl-pills button[aria-pressed="true"] {
  border-color: var(--brand-border);
  background: var(--accent-soft);
  color: var(--accent);
  font-weight: 500;
}

.form-foot {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding-top: 10px;
  border-top: 1px solid var(--border-soft);
  flex-wrap: wrap;
}

.preview-col {
  display: flex;
  flex-direction: column;
  gap: 12px;
  position: sticky;
  top: 12px;
}

.prev-card,
.check-card {
  padding: 13px 15px;
}

.prev-top {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  font-size: 11px;
  color: var(--text-muted);
  margin-bottom: 9px;
}

.domain-link {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  color: var(--success);
}

.domain-link i {
  width: 6px;
  height: 6px;
  border-radius: 50%;
}

.prev-title {
  margin: 0 0 7px;
  font-size: 14px;
  font-weight: 600;
  color: var(--text-primary);
  line-height: 1.4;
  word-break: break-word;
}

.prev-badges {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  margin-bottom: 10px;
}

.pbadge {
  font-size: 10.5px;
  padding: 2px 7px;
  border-radius: 99px;
}

.pbadge.orange { background: var(--accent-soft); color: var(--accent); }
.pbadge.blue { background: var(--blue-bg); color: var(--blue-text); }
.pbadge.mint { background: var(--success-soft); color: var(--success); }
.pbadge.muted { background: var(--surface-2); color: var(--text-muted); }

.prev-sec {
  font-size: 11px;
  color: var(--text-muted);
  margin: 10px 0 6px;
}

.prev-chips {
  display: flex;
  flex-wrap: wrap;
  gap: 5px;
}

.prev-chips span {
  padding: 2px 7px;
  border-radius: 5px;
  background: #1e1e1e;
  border: 1px solid var(--border);
  font-size: 11px;
  color: var(--text-secondary);
}

.prev-chips .empty-chip {
  border-style: dashed;
  color: var(--text-muted);
}

.prev-steps {
  list-style: none;
  margin: 0;
  padding: 0;
  display: flex;
  flex-direction: column;
  gap: 7px;
}

.prev-steps li {
  display: flex;
  align-items: flex-start;
  gap: 8px;
  font-size: 12px;
  color: var(--text-secondary);
  line-height: 1.5;
}

.prev-steps b {
  width: 17px;
  height: 17px;
  border-radius: 50%;
  background: var(--accent-soft);
  color: var(--accent);
  display: grid;
  place-items: center;
  font-size: 10px;
  flex: none;
  margin-top: 2px;
}

.prev-empty {
  margin: 0;
  font-size: 11.5px;
  color: var(--text-muted);
}

.prev-meta {
  margin: 12px 0 0;
  padding: 9px 11px;
  border-radius: 8px;
  background: #121212;
  border: 1px solid var(--border-soft);
  display: grid;
  grid-template-columns: 60px minmax(0, 1fr);
  gap: 6px 10px;
  font-size: 11.5px;
}

.prev-meta dt {
  color: var(--text-muted);
}

.prev-meta dd {
  margin: 0;
  color: var(--text-secondary);
  word-break: break-word;
}

.prev-meta .mono {
  font-family: ui-monospace, Consolas, monospace;
  font-size: 11px;
  color: var(--blue-text);
}

.check-card h4 {
  margin: 0 0 8px;
  font-size: 12px;
  font-weight: 600;
  color: var(--text-primary);
}

.chk-list {
  list-style: none;
  margin: 0;
  padding: 0;
  display: flex;
  flex-direction: column;
  gap: 7px;
  font-size: 11.5px;
}

.chk-list li {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  color: var(--text-secondary);
}

.chk-list strong {
  font-weight: 500;
  white-space: nowrap;
}

.chk-list li.ok strong { color: var(--success); }
.chk-list li.wait strong { color: var(--accent); }
.chk-list li.warn strong { color: var(--danger); }
.chk-list li.neutral strong { color: var(--text-muted); }

@media (max-width: 1180px) {
  .tpl-grid {
    grid-template-columns: repeat(3, minmax(0, 1fr));
  }
}

@media (max-width: 960px) {
  .ed-grid {
    grid-template-columns: minmax(0, 1fr);
  }

  .preview-col {
    position: static;
  }
}

@media (max-width: 680px) {
  .tpl-grid,
  .field-grid {
    grid-template-columns: minmax(0, 1fr);
  }
}
</style>
