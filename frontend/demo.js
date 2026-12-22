// 本地评审专用。独立端口、无代理、无后端连接。模拟批量回放和审批均不会执行外部动作。
import process from 'node:process'
import { createServer } from 'vite'
import vue from '@vitejs/plugin-vue'
import { fileURLToPath } from 'node:url'

const day = (offset = 0) => {
  const d = new Date()
  d.setDate(d.getDate() + offset)
  return [d.getFullYear(), String(d.getMonth()+1).padStart(2,'0'), String(d.getDate()).padStart(2,'0')].join('')
}
const display = key => [key.slice(0,4),key.slice(4,6),key.slice(6)].join('-')
const titles = {
  ficc:['BIS 请求参数缺失','连接池等待超时','风险敞口超限','通道会话心跳缺失','交易时间校验失败'],
  metal:['合约结算价缺失','可用资金不足','会员风险敞口超限','合规校验未通过','委托数量超限'],
}
const reasons = {
  ficc:['BIS 请求缺少 instId，需核对同一追踪号的出站记录。','连接池在等待窗口内未分配到可用连接。','风控检查命中当日敞口限额。','未取得有效心跳，尚不能判断会话是否断开。','交易请求时间不在当前市场开放区间。'],
  metal:['委托校验时没有取得该合约当日结算价。','资金校验可用余额低于本笔委托所需金额。','该笔委托触发会员敞口限制。','委托未通过合规校验，需核对命中的规则。','委托量超过当前可用额度。'],
}
function rule(line,i) {
  return {id:line+'_'+i,title:titles[line][i],keywords:line==='ficc' ? [['BIS','instId'],['Risk','连接池'],['风控','敞口'],['Front','心跳'],['市场','日历']][i]
    : [['委托','结算价'],['资金','可用余额'],['敞口','会员'],['委托','合规'],['限额','数量']][i],
    err_codes:[4100+i],runbook:reasons[line][i]+' 按业务日期与流水号核对原始请求、处理记录及回执。'}
}
function diagnosis(line,i,text,date=day()) {
  const root = reasons[line][i]
  return {text,ldate:date,source:line==='ficc'?'iquant_log':'ftr_err',
    rule_res:{type:rule(line,i),class:line==='ficc'&&i!==2?'ora':'biz',verdict:root,core_investigation:line==='ficc'&&i===0},
    answer:{root,actions:[line==='ficc'?'按同一追踪号核对上游请求与接收记录。':'在同一业务日核对委托、合约与资金快照。'],confidence:0.92}}
}
const annotations = new Map()
function records(line) {
  return [18,23,19,32,27,33,28,18,28,24,41,31,32,45].flatMap((n,d)=>Array.from({length:n},(_,j)=>{
    const i=[0,1,0,2,3,1,0,4,2,0][j%10], row=diagnosis(line,i,titles[line][i],day(d-13))
    const id=(line==='ficc'?10000:20000)+d*100+j
    const source=line==='ficc' ? i===2?'iquant_day_abnormal_event':'iquant_log'
      : ['dimple_member_wrong_order','dimple_self_run_trader_wrong','dimple_member_exposure','dimple_compliance_alarm','dimple_quota_and_limit'][i]
    return {id,source,diag_class:row.rule_res.class,diag_type:row.rule_res.type.id,diag_status:j===13?'error':'success',
      error_text:row.text,root_cause:row.answer.root,created_at:display(row.ldate)+' 10:'+String(j).padStart(2,'0')+':18',
      business_date:row.ldate,trigger_type:j<32?'scheduled':'manual',input_mode:'text',diag_path:'规则诊断',
      result_json:JSON.stringify(row),escalated:j===6,...annotations.get(id)}
  })).reverse()
}
function snapshot() {
  const plan=[
    ['10:25','核心服务 · Risk','未通过','健康检查未通过','core_services'],
    ['10:20','交易通道 B','待核实','未取得有效心跳','trade_channels'],
    ['10:15','日志采集检查','执行失败','读取超时'],
    ['10:10','业务数据到达检查','逾期未执行','尚无执行记录'],
    ...['交易通道 A','基础信息','市场日历','权限数据','BIS 服务','行情服务','风控配置','交易时段'].map((n,i)=>['09:0'+i,n,'通过','已完成核对']),
  ].map(([scheduled,name,status,reason,dimension],i)=>({key:String(i),scheduled,name,status,reason,dimension}))
  const blockers=[{dimension:'core_services',object:'Risk',reason:'健康检查未通过，请先核对服务状态。'}]
  return {status:'ok',checked_at:display(day())+' 10:30:00',preopen_state:'not_ready',blockers,plan,
    calendar:{session:'trading',is_trading_day:true},dimensions:{
      trade_channels:{state:'pass',channels:['A','B'].map((v,i)=>({id:'通道 '+v,market:'银行间',network:'reachable',state:'pass',
        session_status:i?'evidence_unavailable':'established',reason:i?'未取得有效心跳证据':'已获取心跳'}))},
      core_services:{state:'fail',blockers,services:['BIS','Risk','Front','Gateway'].map((name,i)=>({name,health:i===1?'down':'up',
        health_reason:i===1?'连接池健康检查未通过':'各项依赖均正常',components:{数据库:i===1?'异常':'正常',消息队列:'正常'}}))},
      bis_init:{state:'pass',tasks:{calendar:{name:'交易日历',status:'2'},market:{name:'市场基础信息',status:'2'},account:{name:'账户权限',status:'2'}}}
    }}
}
function reply(path,q,body) {
  const line=q.get('platform')==='dimple'||q.get('line')==='metal'||body.platform==='dimple'?'metal':'ficc'
  if (path==='/v1/inspections') {
    const n=line==='ficc'?1:2
    const metric=(value,average,limit)=>({value,average,limit})
    const phase=(metrics)=>({checked_at:new Date().toISOString(),metrics})
    // 预置接口响应，只用于离线页面预览。
    const checks={}
    for (const [phase,values] of Object.entries({
      pre:{initialization:0,board_missing:n,channel_missing:0},
      live:{volume:640*n,frequency:18*n,novel:2*n,failures:-5},
      post:{daily_volume:-3070*n,clearing:7,unmatched:0}
    })) for (const [id,delta] of Object.entries(values)) {
      checks[id]={phase,delta,status:delta>0?'alert':'normal',event_id:'demo-'+id}
    }
    return {source:'mock',checks,platform:n===1?'iquant':'dimple',phases:{
      pre:phase({initialization:metric(0,0,0),board_missing:metric(n,0,0),channel_missing:metric(0,0,0)}),
      live:phase({volume:metric(12640*n,9600*n,12000*n),frequency:metric(338*n,241*n,320*n),
        novel:metric(2*n,0,0),failures:metric(3,4,8)}),
      post:phase({daily_volume:metric(18930*n,17820*n,22000*n),clearing:metric(42,26,35),
        unmatched:metric(0,0,0)})}}
  }
  if (path==='/healthz') return {status:'ok',gauss:{ok:true,msg:'模拟连接'},rules_count:5,time:new Date().toISOString()}
  if (path==='/v1/iquant/preopen/status') return snapshot()
  if (path==='/v1/rules') return {rules:titles[line].map((_,i)=>rule(line,i))}
  if (path==='/v1/diagnose') return diagnosis(line,0,body.text||titles[line][0])
  if (path==='/v1/diagnose/workflow') {
    const done=body.action==='query'
    return {kind:'core',run_id:'preview',key:'bis',title:'BIS 请求校验',version:'1',revision:body.revision?body.revision+1:1,decision:body.action,evidence:[],facts:[],pending:[],recovery:[],
      steps:[{id:'request',title:'核对 Risk 出站请求',state:done?'completed':'ready',can_query:!done && body.action!=='stop',
        purpose:'确认出站请求是否携带 instId。',detail:done?'出站记录未携带 instId。':'仅读取本次追踪号对应的请求摘要。',
        snapshot:{target:{environment:'演示环境',database:'Risk',table:'出站请求记录'}}}]}
  }
  if (path==='/v1/batch-diagnose') {
    const results=Array.from({length:8},(_,j)=>{
      const i=j%5, record={text:titles.metal[i],source:body.source,ldate:body.date}
      if(j===2)return {record,error:'未取得回执，请核对业务日与来源。'}
      const result=diagnosis('metal',i,record.text,body.date)
      if(j===1) result.rule_res.missing_params=[{step:1,missing:['委托编号']}]
      return {record,result}
    })
    return {results,total:results.length,max_batch:200,truncated:false}
  }
  const data=records(line)
  const id=Number(path.split('/')[3])
  if(id) {
    const detail=data.find(r=>r.id===id)
    if(!detail)return null
    if(path.endsWith('/annotation')){ annotations.set(id,body);return {status:'ok'} }
    if(path.endsWith('/escalate'))return {...JSON.parse(detail.result_json),escalated:true}
    return detail
  }
  const range=data.filter(r=>(!q.get('start_date')||r.business_date>=q.get('start_date'))&&(!q.get('end_date')||r.business_date<=q.get('end_date')))
  const live=range.filter(r=>r.trigger_type==='scheduled'&&r.business_date===day())
  if(path==='/v1/diagnoses/monitor-summary') {
    const biz=live.filter(r=>r.diag_class==='biz').length
    return {total:live.length,biz,technical:live.length-biz,failed:live.filter(r=>r.diag_status==='error').length,
      collection:line==='metal'?{state:'finished',total:8,failed:0,time:display(day())+' 10:30:00'}:undefined}
  }
  if(path==='/v1/diagnoses/stats') {
    const groups=field=>[...new Set(range.map(r=>r[field]))].map(key=>({key,count:range.filter(r=>r[field]===key).length})).sort((a,b)=>b.count-a.count)
    const abnormal=range.filter(r=>r.diag_status==='error').length
    return {total:range.length,by_date:groups('business_date').reverse(),by_class:groups('diag_class'),by_source:groups('source'),
      top_types:groups('diag_type'),abnormal,abnormal_rate:abnormal/(range.length||1),escalated:range.filter(r=>r.escalated).length}
  }
  if(path==='/v1/diagnoses'){
    const rows=range.filter(r=>(q.get('realtime_only')!=='true'||r.trigger_type==='scheduled')
      &&(!q.get('category')||q.get('category')===(r.diag_class==='ora'?'technical':r.diag_class))
      &&q.get('missing_type')!=='true'&&(q.get('escalated')!=='true'||r.escalated)
      &&['diag_type','source','annot_status','diag_status'].every(k=>!q.get(k)||q.get(k)===r[k]))
    const start=Number(q.get('offset'))
    return {items:rows.slice(start,start+Number(q.get('limit')||10)),total:rows.length}
  }
  return null
}

export function createDemoServer(port=5175,strictPort=true) {
  return createServer({
    mode:'demo',configFile:false,envFile:false,resolve:{alias:{'@':fileURLToPath(new URL('./src',import.meta.url))}},
    server:{host:'127.0.0.1',port,strictPort,open:false},
    plugins:[vue(),{name:'isolated-preview',configureServer(vite){
      vite.middlewares.use(async(req,res,next)=>{
        const {pathname,searchParams}=new URL(req.url,'http://localhost')
        if(!pathname.startsWith('/v1/')&&pathname!=='/healthz')return next()
        res.setHeader('Content-Type','application/json; charset=utf-8')
        try {
          let payload=''
          for await(const chunk of req) payload+=chunk
          const data=reply(pathname,searchParams,payload?JSON.parse(payload):{})
          if(!data)res.statusCode=404
          res.end(JSON.stringify(data||{detail:'演示环境未配置该操作'}))
        } catch {res.statusCode=400;res.end(JSON.stringify({detail:'请检查演示请求'}))}
      })
    }}],
  })
}

if (process.argv[1]===fileURLToPath(import.meta.url)) {
  const server=await createDemoServer()
  await server.listen()
  server.printUrls()
}
