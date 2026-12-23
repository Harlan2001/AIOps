import { expect, it } from 'vitest'
import { findCase, revise } from './experience'

it('只复用同一版本和证据模式的有效经验',()=>{
  const now = Date.now()
  const row = {id:'x',title:'模拟',scope:'测试',method:'查重',limit:'模拟',reason:'测试',revision:1,
    source:'规则',disabled:false,caseKey:'volume.v1.duplicates',expiresAt:new Date(now+1000).toISOString()}
  expect(findCase([row],row.caseKey,now)).toBe(row)
  expect(findCase([row],'volume.v1.still_high',now)).toBeUndefined()
  expect(findCase([row],'volume.v2.duplicates',now)).toBeUndefined()
  expect(findCase([row],row.caseKey,now+1000)).toBeUndefined()
  expect(findCase([{...row,disabled:true}],row.caseKey,now)).toBeUndefined()
  expect(findCase([{...row,source:''}],row.caseKey,now)).toBeUndefined()
})

it('修订只留最近十版，同名经验与资料分开，删除清理本条历史',()=>{
  const row={id:'same',title:'模拟资料',scope:'测试',method:'查重',limit:'模拟',reason:'修订',revision:0,source:'规则',disabled:false}
  let library=revise({knowledge:[],experience:[],history:[]},'knowledge',row)
  library=revise(library,'experience',row)
  for (let i=0;i<12;i++) library=revise(library,'knowledge',{...row,method:String(i)})
  expect(library.history.map(h=>h.row.revision)).toEqual([12,11,10,9,8,7,6,5,4,3])
  expect(library.knowledge[0].revision).toBe(13)
  expect(library.experience[0].revision).toBe(1)
  library=revise(library,'knowledge',row,true)
  expect(library.history).toEqual([])
  expect(library.experience).toHaveLength(1)
})
