<script setup lang="ts">
import { computed, ref, onMounted, onBeforeUnmount, watch, nextTick } from 'vue'
import { onBeforeRouteLeave, onBeforeRouteUpdate, useRoute, useRouter } from 'vue-router'
import { SearchOutlined, EditOutlined, SyncOutlined, InfoCircleOutlined, LinkOutlined, SafetyOutlined, PlusOutlined, BookOutlined, LeftOutlined, RightOutlined, FileTextOutlined } from '@ant-design/icons-vue'
import { message } from 'ant-design-vue'
import KnowledgeCharts from './KnowledgeCharts.vue'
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
const tab = computed(()=>route.query.tab==='experience'?'experience':'knowledge')
const label = computed(()=>tab.value==='experience'?'经验':'知识')
const library = computed(()=>memory.libraries[platform.platform])
const local = computed(()=>library.value[tab.value])
const rules = ref<RuleItem[]>([])
const loading = ref(false)
const failed = ref(false)
const query = ref('')
const filter = ref('all')
const chosen = ref(String(route.query.rule || ''))
const draft = ref<Experience>()
const published = computed<Experience[]>(()=>rules.value.map(rule=>({
  id:rule.id,title:rule.title,scope:[...(rule.keywords??[]),...(rule.err_codes??[])].join(' · '),
  method:rule.guidance?.join('\n') || rule.runbook || '',limit:'以现场证据为准，匹配关键词不能单独确定根因。',source:rule.id,
  revision:0,disabled:false,reason:'',
})))
const knowledge = computed(()=>[...library.value.knowledge,
  ...published.value.filter(rule=>!library.value.knowledge.some(r=>r.id===rule.id))])
const records = computed(()=>tab.value==='knowledge' ? knowledge.value : local.value)
const firstExperience = computed(()=>tab.value==='experience' && !records.value.length)
const byId = computed(()=>new Map(rules.value.map(rule=>[rule.id,rule])))
// 宽屏优先展示用于检索的错误码，其次预览第一条方法，避免把标题再写一遍。
function summary(row:Experience) {
  const codes = tab.value==='knowledge' && !row.revision ? byId.value.get(row.id)?.err_codes : undefined
  if (codes?.length) return '错误码 '+codes[0]+(codes.length>1?' 等 '+codes.length+' 个':'')
  return row.method.split('\n',1)[0]
}
const chartKey = ref('')
const chartData = computed(()=>distribution(records.value))
const group = computed(()=>chartKey.value
  ? [...chartData.value.segments,...chartData.value.bars].find(item=>item.key===chartKey.value)
  : undefined)
function resetFilters() {
  query.value=''
  filter.value='all'
  chartKey.value=''
}
const visible = computed(()=>records.value.filter(row=>
  (!group.value || group.value.ids.has(row.id)) &&
  (filter.value==='all'||(filter.value==='edited'?row.revision>0:row.disabled===(filter.value==='disabled'))) &&
  [row.title,row.scope,row.source,row.method,tab.value==='knowledge'?byId.value.get(row.id)?.runbook:''].join(' ').toLowerCase().includes(query.value.trim().toLowerCase())))
const size = 6
const index = computed(()=>Math.max(0,visible.value.findIndex(r=>r.id===chosen.value)))
const selected = computed(()=>visible.value[index.value])
const archives = computed(()=>library.value.history.filter(item=>item.tab===tab.value && item.row.id===selected.value?.id))
const compareFields = {title:'标题',scope:'适用条件',method:'核对方法',limit:'结论限制',source:'依据来源',disabled:'停用状态',expiresAt:'引用期限'}
const original = computed(()=>tab.value==='knowledge'?published.value.find(r=>r.id===selected.value?.id):undefined)
const page = computed(()=>Math.floor(index.value/size)+1)
const pageCount = computed(()=>Math.max(1,Math.ceil(visible.value.length/size)))
const activeRule = computed(()=>tab.value==='knowledge' ? byId.value.get(selected.value?.id) : undefined)
const methods = computed(()=>methodsOf(selected.value?.method ?? ''))
const conditions = computed(()=>conditionsOf(selected.value?.scope ?? ''))
const rows = computed(()=>visible.value.slice((page.value-1)*size,page.value*size))
const canSave = computed(()=>draft.value && [draft.value.title,draft.value.method,draft.value.source,draft.value.reason].every(s=>s.trim()))
const list = ref<HTMLElement>()
const editor = ref<HTMLElement>()
const catalog = ref<HTMLElement>()
function showDetail(id:string) {
  chosen.value=id
  if (window.matchMedia('(max-width:845px)').matches || (editor.value && editor.value.getBoundingClientRect().top < 0)) {
    void nextTick(()=>editor.value?.scrollIntoView({block:'start'}))
  }
}
watch([page,query,filter,tab,chartKey],()=>{ if (list.value) list.value.scrollTop=0 },{flush:'post'})
watch(selected,async()=>{
  await nextTick()
  const box=list.value
  const active=box?.querySelector<HTMLElement>('[aria-pressed=true]')
  if (!box || !active || box.scrollHeight<=box.clientHeight) return
  const delta=active.getBoundingClientRect().top-box.getBoundingClientRect().top
  if (delta<0 || delta+active.offsetHeight>box.clientHeight) box.scrollTop+=delta
})
watch([query,filter,chartKey],()=>{ chosen.value='' },{flush:'sync'})
function changePage(next:number) {
  if (draft.value || !Number.isInteger(next) || next<1 || next>pageCount.value) return
  chosen.value=visible.value[(next-1)*size]?.id??''
}
function jump(event:Event) {
  const input = event.target as HTMLInputElement
  changePage(Number(input.value))
  input.value=String(page.value)
}
async function refresh() {
  loading.value=true
  failed.value=false
  try {rules.value=(await getRules(platform.platform)).rules}
  catch {failed.value=true}
  finally {loading.value=false}
}
function close() { draft.value=undefined;memory.editing=false }
function discard() {
  if (draft.value && !window.confirm('放弃本次未保存的修改？')) return false
  close()
  return true
}
function beforeUnload(event:BeforeUnloadEvent) {
  if (draft.value) {event.preventDefault();event.returnValue=''}
}
onMounted(()=>{void refresh();window.addEventListener('beforeunload',beforeUnload)})
onBeforeRouteLeave(discard)
onBeforeRouteUpdate(discard)
onBeforeUnmount(()=>{close();window.removeEventListener('beforeunload',beforeUnload)})
watch(()=>route.query,()=>{resetFilters();chosen.value=String(route.query.rule||'')})
function switchTab(next:string) {
  if (tab.value!==next) void router.replace({name:'knowledge',query:next==='experience'?{tab:next}:{}})
}
function edit(row?:Experience) {
  memory.editing=true
  void nextTick(()=>editor.value?.scrollIntoView({block:'nearest'}))
  draft.value=row?{...row,reason:''}:{
    id:'local-'+crypto.getRandomValues(new Uint32Array(3)).join('-'),title:'',scope:'',method:'',
    limit:'',source:'',reason:'',revision:0,disabled:false,
  }
}
function save(row?:Experience,remove=false) {
  if (!row || (row===draft.value && !canSave.value)) return
  try { memory.update(platform.platform,tab.value,row,remove) }
  catch { message.error('浏览器存储不可用，修改未保存');return }
  resetFilters()
  chosen.value=row.id
  close()
  message.success(remove?'已移除本地副本':'已保存到当前标签页')
}
function toggle(row:Experience) {
  save({...row,disabled:!row.disabled,reason:row.disabled?'恢复本地条目':'停用本地条目'})
}
const status = (row:Experience)=> row.disabled?'已停用':row.revision?'本地 v'+row.revision:'已发布'
</script>

<template>
  <div class="page-shell">
    <PageHeader title="知识与记忆">
      <template #extra>
        <a-button v-if="tab==='knowledge'" :disabled="!!draft" :loading="loading" @click="refresh"><SyncOutlined v-if="!loading" />刷新规则</a-button>
        <a-button v-if="!firstExperience" type="primary" :disabled="!!draft" @click="edit()"><PlusOutlined />新增{{ label }}</a-button>
      </template>
    </PageHeader>
    <nav class="view-tabs" aria-label="资料类别">
      <button :aria-pressed="tab==='knowledge'" @click="switchTab('knowledge')"><BookOutlined /><span>平台知识</span><small v-if="!loading && !failed">{{ knowledge.length }}</small></button>
      <button :aria-pressed="tab==='experience'" @click="switchTab('experience')"><FileTextOutlined /><span>排障经验</span><small>{{ library.experience.length }}</small></button>
      <span class="local-note"><InfoCircleOutlined />修改仅保存在当前标签页，不会发布到诊断引擎</span>
    </nav>
    <a-alert v-if="tab==='knowledge' && failed" type="warning" show-icon message="平台规则读取失败，可继续编辑本地资料。" />
    <a-alert v-else-if="route.query.rule && !loading && !records.some(r=>r.id===route.query.rule)" type="warning" message="当前平台没有该规则，请重新搜索。" />
    <KnowledgeCharts v-if="records.length" :data="chartData" :total="records.length" :label="label"
      :active="chartKey" :disabled="!!draft" @select="key=>chartKey=chartKey===key?'':key" />
    <div ref="catalog" :class="firstExperience && !draft ? 'surface-card starter' : 'library'">
      <div v-if="firstExperience && !draft">
        <span class="doc-icon"><BookOutlined /></span>
        <h2>记录第一条排障经验</h2>
        <p>把已核实的排查过程留给下次使用。请先移除日志中的账号、客户信息和密钥。</p>
        <a-button type="primary" @click="edit()"><PlusOutlined />新增经验</a-button>
      </div>
      <div v-if="firstExperience" class="example">
        <small>填写示例 · {{ platform.current.name }}</small>
        <h2>盘前看板未按时更新</h2>
        <dl>
          <dt>适用条件</dt><dd>看板仍显示上一交易日的数据</dd>
          <dt>核对方法</dt><dd>对照源数据日期，再检查发布任务的完成时间和输出记录。</dd>
          <dt>结论限制</dt><dd>仅凭页面未更新，无法判定上游任务失败。</dd>
          <dt>依据来源</dt><dd>填写已核实的工单编号或手册章节</dd>
        </dl>
      </div>
      <aside v-else class="surface-card">
        <div class="tools">
          <a-input v-model:value="query" allow-clear :disabled="!!draft" :placeholder="'搜索'+label" title="按标题、条件、手册编号或方法搜索" aria-label="搜索资料"><template #prefix><SearchOutlined /></template></a-input>
          <a-select v-model:value="filter" :disabled="!!draft" aria-label="资料状态" :options="[{value:'all',label:'全部状态'},{value:'edited',label:'本地编辑'},{value:'active',label:'使用中'},{value:'disabled',label:'已停用'}]" />
        </div>
        <div v-if="group" class="active-group">
          <span>{{ chartKey.startsWith('scope-')?'适用条件':'核对步骤' }} · {{ group.label }}</span>
          <button :disabled="!!draft" @click="chartKey=''">清除图表筛选</button>
        </div>
        <div class="column-labels"><span>序号</span><span>{{ label }}名称</span><span>状态</span></div>
        <div ref="list" class="list">
          <button v-for="(row,i) in rows" :key="row.id" :disabled="!!draft" :aria-pressed="selected?.id===row.id" @click="showDetail(row.id)">
            <span class="number">{{ String((page-1)*size+i+1).padStart(2,'0') }}</span>
            <span class="row-text">
              <span class="title" :title="row.title">{{ row.title }}</span>
              <span class="preview" :title="summary(row)">{{ summary(row) }}</span>
            </span>
            <small :class="{active:!row.disabled}">{{ status(row) }}</small>
          </button>
          <p v-if="!rows.length" class="hint">{{ loading?'正在读取…':records.length?'没有匹配的条目':'暂无'+label+'，可从右上角新增' }}</p>
        </div>
        <footer class="pagination">
          <span>共 {{ visible.length }} 条</span>
          <nav v-if="pageCount>1" aria-label="资料分页">
            <button aria-label="上一页" :disabled="!!draft || page===1" @click="changePage(page-1)"><LeftOutlined /></button>
            <input :key="page" :value="page" :disabled="!!draft" aria-label="页码" inputmode="numeric"
              :maxlength="String(pageCount).length" @focus="($event.target as HTMLInputElement).select()"
              @change="jump" @keydown.enter.prevent="($event.target as HTMLInputElement).blur()"
              @keydown.esc="($event.target as HTMLInputElement).value=String(page)" />
            <span class="slash">/</span><span>{{ pageCount }}</span>
            <button aria-label="下一页" :disabled="!!draft || page===pageCount" @click="changePage(page+1)"><RightOutlined /></button>
          </nav>
        </footer>
      </aside>
      <article v-if="draft" ref="editor" class="surface-card editor">
        <h2>{{ draft.revision || !draft.id.startsWith('local-')?'编辑':'新增' }}{{ label }}</h2>
        <p class="hint">仅填写已脱敏的内容。带 * 的字段为必填项。</p>
        <a-form layout="vertical" @submit.prevent="save(draft)">
          <div class="fields">
            <a-form-item class="wide" label="标题" required><a-input v-model:value="draft.title" :maxlength="100" /></a-form-item>
            <a-form-item label="适用条件"><a-input v-model:value="draft.scope" placeholder="服务、错误码或触发条件" /></a-form-item>
            <a-form-item label="结论限制"><a-input v-model:value="draft.limit" placeholder="哪些结论仍需现场核实" /></a-form-item>
            <a-form-item class="wide" label="核对方法" required><a-textarea v-model:value="draft.method" placeholder="每行写一个核对步骤，保存后自动编号" :rows="4" :maxlength="6000" /></a-form-item>
            <a-form-item label="依据来源" required><a-input v-model:value="draft.source" placeholder="手册章节或已核实的案例编号" /></a-form-item>
            <a-form-item label="变更说明" required><a-input v-model:value="draft.reason" placeholder="记录新增或修改的原因" /></a-form-item>
          </div>
          <footer><a-checkbox v-model:checked="draft.disabled">停用本地条目</a-checkbox>
            <a-space><a-button @click="discard">取消</a-button><a-button html-type="submit" type="primary" :disabled="!canSave">保存修改</a-button></a-space>
          </footer>
        </a-form>
      </article>
      <article v-else-if="selected" ref="editor" class="surface-card detail">
        <button class="back" @click="catalog?.scrollIntoView({block:'start'})"><LeftOutlined />返回目录</button>
        <header>
          <div class="doc-heading">
            <span class="doc-icon"><FileTextOutlined /></span>
            <div><h2>{{ selected.title }}</h2>
              <small>{{ platform.current.name }} · {{ tab==='knowledge'?'平台知识':'排障经验' }}</small> <span class="state" :class="{enabled:!selected.disabled}">{{ status(selected) }}</span>
            </div>
          </div>
          <a-button @click="edit(selected)"><EditOutlined />编辑{{ label }}</a-button>
        </header>
        <div :key="selected.id" class="detail-scroll" tabindex="0" aria-label="资料正文">
          <section class="conditions">
            <h3>适用条件</h3>
            <div><span v-for="(item,i) in conditions" :key="i">{{ item }}</span><span v-if="!conditions.length">未限定</span></div>
          </section>
          <section class="instructions">
            <h3>核对方法</h3>
            <ol v-if="methods.length">
              <li v-for="(line,i) in methods" :key="i"><span>{{ i+1 }}</span><p>{{ line }}</p></li>
            </ol>
            <p v-else class="hint">尚未提供核对方法</p>
          </section>
          <dl>
            <dt><SafetyOutlined />结论限制</dt><dd>{{ selected.limit||'未填写' }}</dd>
            <template v-if="activeRule?.runbook && activeRule.guidance?.length"><dt><BookOutlined />关联手册</dt><dd class="identifier">{{ activeRule.runbook }}</dd></template>
            <template v-if="selected.expiresAt"><dt>模拟经验引用期限</dt><dd>{{ selected.expiresAt }} · {{ selected.caseKey }}</dd></template>
            <dt><LinkOutlined />依据来源</dt><dd class="identifier">{{ selected.source }}</dd>
            <template v-if="selected.revision"><dt><EditOutlined />变更说明</dt><dd>{{ selected.reason }}</dd></template>
            <template v-if="selected.revision && original"><dt><FileTextOutlined />发布版对照</dt><dd>{{ original.title }}<br>{{ original.method }}</dd></template>
          </dl>
          <details v-if="archives.length" class="archives">
            <summary>本地修订历史（{{ archives.length }}）</summary>
            <p>仅本标签页，每条最多 10 个旧版本，每平台最多 100 个。高亮字段与当前版本不同。</p>
            <details v-for="item in archives" :key="item.row.revision">
              <summary>v{{ item.row.revision }} · {{ item.row.reason }} · {{ new Date(item.archivedAt).toLocaleString() }} 归档</summary>
              <dl>
                <template v-for="(text,key) in compareFields" :key="key">
                  <dt>{{ text }}</dt>
                  <dd :class="{changed:item.row[key]!==selected[key]}">
                    {{ key==='disabled'?(item.row.disabled?'已停用':'使用中'):item.row[key] || '—' }}
                    <strong v-if="item.row[key]!==selected[key]">（与当前不同）</strong>
                  </dd>
                </template>
              </dl>
            </details>
          </details>
        </div>
        <footer v-if="selected.revision">
          <a-button size="small" @click="toggle(selected)">{{ selected.disabled?'恢复使用':'停用本地条目' }}</a-button>
          <a-popconfirm title="确认移除本地修改及其修订历史？此操作无法撤销。" ok-text="确认" cancel-text="取消" @confirm="save(selected,true)">
            <a-button size="small" danger>{{ original?'还原发布版':'删除本地条目' }}</a-button>
          </a-popconfirm>
        </footer>
      </article>
      <article v-else-if="!firstExperience" class="surface-card blank">
        <BookOutlined /><h2>{{ records.length?'没有匹配的资料':loading?'正在读取平台规则':'暂无资料' }}</h2>
        <p>{{ records.length?'尝试更短的关键词，或切换资料状态。':'可新增本地条目，记录适用条件、核对步骤和依据来源。' }}</p>
        <a-button v-if="records.length" @click="resetFilters">清空筛选</a-button>
        <a-button v-else @click="edit()">新增{{ label }}</a-button>
      </article>
    </div>
  </div>
</template>

<style scoped>
.page-shell :deep(.page-header) { align-items:center; margin-bottom:12px }
.page-shell :deep(.page-header h1) { margin-bottom:0 }
.local-note { display:flex; gap:6px; align-items:center; margin-left:auto; color:var(--text-muted); font-size:12px }
.view-tabs small { padding:0 6px; min-width:21px; line-height:19px; border-radius:6px; background:var(--surface-2); color:var(--text-secondary); font-size:11px; font-variant-numeric:tabular-nums }
.view-tabs button { display:inline-flex; gap:7px; align-items:center }
.page-shell .view-tabs button[aria-pressed=true] { border-bottom-color:var(--brand) }
.starter { display:grid; grid-template-columns:4fr 5fr; align-items:center; gap:clamp(22px,5vw,80px); padding:clamp(24px,4vw,60px) }
.starter h2 { margin:16px 0 10px }
.starter p { max-width:340px; line-height:1.9; color:var(--text-secondary); margin-bottom:22px; font-size:13px }
.example { background:#131313; border:1px solid var(--border); padding:22px 24px; border-radius:9px }
.archives { padding:12px 0; overflow-wrap:anywhere; line-height:1.8 }
.archives summary { cursor:pointer }
.archives dd { white-space:pre-wrap }
.archives .changed { color:var(--warning) }
.library .example { display:flex; flex-direction:column; justify-content:safe center }
.library .example dl { margin-top:0 }
.example h2 { font-size:16px; margin:8px 0 16px }
.example dl { padding:16px 0 0; border-width:1px 0 0; border-radius:0; font-size:13px }
.back { display:none }
.editor .hint { margin:6px 0 16px }
.editor .fields { display:grid; grid-template-columns:repeat(2,minmax(0,1fr)); gap:0 16px }
.editor .wide { grid-column:1/-1 }
.editor footer { margin-top:6px }
.library { display:grid; grid-template-columns:minmax(340px,37%) minmax(0,1fr); align-items:start; gap:16px; margin-top:14px; font-variant-numeric:tabular-nums }
aside,article,.tools>*,.doc-heading>div { min-width:0 }
aside { display:flex; flex-direction:column; overflow:hidden; background:var(--surface) }
.active-group { display:flex; align-items:center; gap:8px; justify-content:space-between; padding:0 16px 10px; color:var(--success); font-size:12px }
.active-group button { cursor:pointer; background:none; border:0; color:var(--text-secondary); padding:0 }
.active-group button:hover { color:white }
.library,article { scroll-margin-top:calc(var(--context-bar-height) + 14px) }
/* 目录和正文共用视口高度，长文本只能滚动自身，不参与外层网格定高。 */
.library { --panel-height:clamp(380px,calc(100dvh - 326px),550px) }
.library>aside,.library>article,.library>.example { height:var(--panel-height); overflow:hidden }
.library>.example,.library>.blank,.list,.detail-scroll,.editor .fields { overflow-y:auto; scrollbar-width:thin; scrollbar-color:#505050 transparent }
.list,.detail-scroll,.editor form { min-height:0; flex:1 }
.editor,.editor form,.detail-scroll { display:flex; flex-direction:column }
.editor .fields { min-height:0; flex:1; scrollbar-gutter:stable; align-content:start; padding:1px 10px 1px 2px; margin-left:-2px }
.detail-scroll { padding-right:12px; margin-right:-12px }
.detail-scroll>*,.detail header,.detail footer,.editor footer,.pagination { flex:none }
.detail-scroll:focus-visible { outline:1px solid #666; outline-offset:0 }
.detail header { max-height:42%; overflow-y:auto; scrollbar-width:thin }
.list,.detail-scroll { scrollbar-gutter:stable }
@media(max-width:1023px) {
 .library { --panel-height:clamp(380px,calc(100dvh - 384px),560px) }
 .library,article { scroll-margin-top:calc(var(--context-bar-height) + 70px) }
}
.tools { display:grid; grid-template-columns:minmax(0,1fr) 108px; gap:10px; padding:16px }
.column-labels,.list button { display:grid; grid-template-columns:32px minmax(0,1fr) 64px; align-items:center; column-gap:10px; padding:0 10px; text-align:left }
.column-labels { overflow-y:auto; scrollbar-width:thin; scrollbar-gutter:stable; margin:0 8px; min-height:33px; color:var(--text-muted); font-size:12px }
.column-labels span:first-child,.number { text-align:center }
.column-labels span:last-child,.list small { justify-self:center }
.list { margin:0 8px 10px }
.list button { width:100%; min-height:48px; border:none; border-radius:6px; background:none; color:var(--text-secondary); cursor:pointer; line-height:20px }
.list button:hover:not(:disabled,[aria-pressed=true]) { background:var(--surface-2); color:var(--text-primary) }
.list button[aria-pressed=true] { background:#30302f; color:var(--text-primary); box-shadow:inset 2px 0 #dededb }
.list button:disabled { cursor:default }
.number,.hint,small,footer { font-size:12px; color:var(--text-secondary) }
.number { color:var(--text-muted); letter-spacing:.03em }
[aria-pressed=true] .number { color:var(--text-primary) }
.row-text { display:grid; min-width:0; gap:3px }
.title,.preview { white-space:nowrap; text-overflow:ellipsis; overflow:hidden; font-size:13px; color:var(--text-primary) }
.preview { display:none; color:var(--text-muted); font-size:12px; line-height:17px }
.state { display:inline-block; font-size:11px; vertical-align:middle; padding:1px 6px; border-radius:4px; margin-left:5px; color:var(--text-muted); background:var(--surface-selected) }
.state.enabled { color:var(--success); background:var(--success-soft) }
.list small { display:inline-flex; align-items:center; gap:6px; white-space:nowrap; font-size:11px }
.list small::before { content:''; height:5px; width:5px; border-radius:50%; background:var(--text-muted) }
.list small.active::before { background:#77c4a2 }
.list p { margin:22px 10px; text-align:center }
header,footer { display:flex; align-items:center; justify-content:space-between; flex-wrap:wrap; gap:10px }
footer { margin-top:18px; padding-top:16px; border-top:1px solid var(--border) }
.pagination { margin-top:0; height:50px; padding:0 18px; background:#161616; flex-wrap:nowrap; line-height:1 }
.pagination nav { display:inline-grid; grid-template-columns:28px 36px 8px minmax(20px,auto) 28px; align-items:center; justify-items:center; gap:6px }
.pagination nav>* { display:grid; place-items:center; height:28px; line-height:26px; padding:0; margin:0; font-family:inherit; font-size:13px; font-variant-numeric:tabular-nums }
.pagination button,.pagination input { box-sizing:border-box; border:1px solid var(--border); border-radius:6px; color:var(--text-primary); background:var(--surface-2); text-align:center }
.pagination input { width:36px; appearance:none }
.pagination button { width:28px; cursor:pointer }
.pagination button :deep(svg) { font-size:11px }
.pagination button:disabled { color:var(--text-muted); background:transparent; border-color:transparent; cursor:default }
.pagination button:hover:not(:disabled),.pagination input:focus { background:var(--surface-selected); border-color:#737373 }
.pagination .slash { color:var(--text-muted) }
article { padding:22px 24px; overflow-wrap:anywhere; min-height:0 }
.detail { display:flex; flex-direction:column; background:linear-gradient(165deg,#1b1b1b, var(--surface) 55%) }
.detail header { padding-bottom:17px; border-bottom:1px solid var(--border) }
.doc-heading { display:flex; align-items:center; gap:13px; flex:1; min-width:158px }
.doc-icon { width:40px; height:40px; flex:none; display:grid; place-items:center; border-radius:10px; background:#272727; border:1px solid #393939; color:#d9d7d1; font-size:19px }
h2 { font-size:17px; line-height:1.45; font-weight:550; margin:0 0 3px }
h3 { font-size:13px; font-weight:550; margin:0; line-height:24px }
.conditions { display:flex; align-items:baseline; gap:14px; margin:18px 0 20px }
.conditions h3 { flex:none }
.conditions>div { display:flex; flex-wrap:wrap; gap:6px }
.conditions span { background:#232323; border:1px solid #353535; color:#ddd; padding:2px 9px; border-radius:5px; font-size:12px; line-height:19px }
.instructions { padding-bottom:22px }
ol { display:grid; gap:12px; list-style:none; padding:0; margin:12px 0 0 }
li { position:relative; display:grid; grid-template-columns:21px minmax(0,1fr); align-items:start; gap:12px }
li:not(:last-child)::before { content:''; position:absolute; top:24px; bottom:-10px; left:10px; width:1px; background:var(--border) }
li span { display:grid; place-items:center; width:21px; height:21px; margin-top:1px; border-radius:50%; border:1px solid #444; font-size:11px; background:#242424; color:#dedede }
li p { text-wrap:pretty; margin:0; color:#ddd; line-height:23px; font-size:13px; white-space:pre-wrap }
dl { display:grid; grid-template-columns:66px minmax(0,1fr); gap:10px 10px; margin:auto 0 0; padding:15px 16px; border-radius:8px; background:#131313; border:1px solid #292929; font-size:12px; line-height:1.7 }
dt { color:var(--text-secondary) }
.detail dl { grid-template-columns:99px minmax(0,1fr) }
.detail dt { display:flex; align-items:baseline; gap:8px }
.detail dt .anticon { color:var(--text-muted) }
dd { white-space:pre-wrap; margin:0; color:#d5d5d5 }
.identifier { font-family:ui-monospace,Consolas,monospace; font-size:12px; color:#c8c8c8 }
.ant-form-item { margin-bottom:11px }
.blank { text-align:center; color:var(--text-secondary); padding:70px 16px }
.blank .anticon { font-size:24px; margin-bottom:15px }
@media(min-width:846px) and (max-height:780px) {
 .tools { padding:12px 16px }
 .column-labels { min-height:28px }
 .list button { min-height:clamp(40px,calc((100dvh - 466px)/6),46px) }
 .pagination { height:44px }
 .detail,.editor { padding:16px 20px }
 .editor .hint { margin:4px 0 8px }
 .editor .ant-form-item { margin-bottom:7px }
 .editor :deep(.ant-form-item-label) { padding-bottom:3px }
 .detail header { padding-bottom:12px }
 .conditions { margin:12px 0 }
 .instructions { padding-bottom:14px }
 .instructions ol { gap:8px; margin-top:8px }
 .detail dl { padding:10px 12px; gap:6px 10px }
}
@media(min-width:1120px) and (min-height:840px) {
 .preview { display:block }
 .list button { min-height:62px }
 .title { font-size:14px }
 .library { grid-template-columns:minmax(352px,36%) minmax(0,1fr) }
 .detail { padding:26px 28px }
 .instructions li p { font-size:14px; line-height:25px }
 .instructions ol { gap:16px }
 .conditions { margin-block:24px }
 .detail dl { gap:12px; padding:18px }
 .detail header { padding-bottom:21px }
}
@media(max-width:1150px) {
 .editor .fields { grid-template-columns:minmax(0,1fr) }
}
@media(max-width:1100px) {
 .library { gap:12px;grid-template-columns:minmax(300px,39%) minmax(0,1fr) }
 .column-labels,.list button { column-gap:6px; padding-inline:5px; grid-template-columns:30px minmax(0,1fr) 56px }
 article { padding:18px }
 .doc-icon { display:none }
}
@media(max-width:640px) {
 .page-shell :deep(.page-header) { align-items:flex-start }
}
@media(max-width:845px) {
 .local-note { margin:6px 0 10px; width:100% }
 .detail dt .anticon { display:none }
 .detail dl { grid-template-columns:66px minmax(0,1fr) }
 .library,.starter { grid-template-columns:minmax(0,1fr) }
 .starter { padding:16px }
 .library .example { order:2 }
 .example { padding:16px }
 .back { display:inline-flex; align-items:center; gap:5px; color:var(--text-secondary); border:none; padding:0; background:none; font-size:12px; margin-bottom:14px; cursor:pointer }
 .library>aside { height:315px }
 .library>article { height:clamp(360px,calc(100dvh - 140px),560px) }
 .library>.example { height:auto }
 .detail-scroll { margin-right:-6px; padding-right:6px }
 .list { margin-bottom:6px }
 .list button { min-height:42px }
 article,.tools { padding:14px }
 .pagination { height:48px; padding-inline:14px }
 dl { grid-template-columns:56px minmax(0,1fr); padding:12px; gap:9px }
 .conditions { align-items:flex-start }
}
</style>
