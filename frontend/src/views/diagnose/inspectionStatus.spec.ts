import { describe,expect,it } from 'vitest'
import { stageStatus,type StageRecord } from './inspectionStatus'
import type { BusinessSnapshot } from '@/views/preopen/business'

const base={pending:0,failed:false,loading:false}
const idle:StageRecord={state:'idle',checked_at:null,missed:0,upcoming:null}
const stamp='2026-12-23T08:37:00'

describe('首页巡检通知',()=>{
  it('无计划时不猜测检查时间，已有计划按后端到期状态显示',()=>{
    expect(stageStatus('post',base).label).toBe('尚未巡检')
    expect(stageStatus('post',{...base,stage:{...idle,upcoming:stamp}})).toMatchObject({label:'未到时间',detail:'08:37 计划'})
    expect(stageStatus('post',{...base,stage:{...idle,missed:1}}).label).toBe('未执行')
  })

  it('通过需要完成时间，读取失败和数据不足均不显示正常',()=>{
    const stage:StageRecord={...idle,state:'normal',checked_at:stamp}
    expect(stageStatus('pre',{...base,stage})).toMatchObject({label:'检查通过',detail:'08:37 完成'})
    expect(stageStatus('pre',{...base,stage,failed:true}).label).toBe('读取失败')
    expect(stageStatus('pre',{...base,stage:{...stage,checked_at:null}}).tone).not.toBe('ok')
    expect(stageStatus('live',{...base,stage:{...idle,state:'review'}}).label).toBe('待复核')
  })

  it('待处理告警不会被已通过的检查或未来计划覆盖',()=>{
    const stage:StageRecord={...idle,state:'normal',checked_at:stamp,upcoming:stamp}
    expect(stageStatus('live',{...base,stage,pending:2})).toMatchObject({tone:'alert',detail:'2 项待处理'})
  })

  it('快照缺项和未定阈值不算检查通过，模拟结果保留标记',()=>{
    const snapshot:BusinessSnapshot={platform:'dimple',source:'mock',phases:{live:{checked_at:stamp,metrics:{}}},
      checks:{volume:{phase:'live',status:'normal'},frequency:{phase:'live',status:'unconfigured'}}}
    expect(stageStatus('live',{...base,snapshot}).label).toBe('数据不足')
    snapshot.checks.volume.status='alert'
    expect(stageStatus('live',{...base,snapshot}).detail).toContain('模拟')
  })
})
