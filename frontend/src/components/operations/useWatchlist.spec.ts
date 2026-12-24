import { beforeEach, describe, expect, it, vi } from 'vitest'
import { provideWatchlist } from './useWatchlist'

const mocks=vi.hoisted(()=>({get:vi.fn(),post:vi.fn(),account:{enabled:true,name:'alice'}}))
vi.mock('@/api/client',()=>({http:{get:mocks.get,post:mocks.post}}))
vi.mock('@/stores/account',()=>({account:mocks.account}))
vi.mock('@/stores/platform',()=>({usePlatformStore:()=>({platform:'iquant'})}))
vi.mock('ant-design-vue',()=>({message:{success:vi.fn(),warning:vi.fn()}}))
vi.mock('vue',async importOriginal=>({
  ...await importOriginal<typeof import('vue')>(),provide:vi.fn(),onMounted:vi.fn(),
}))

const service={service:'mds'}
const group={...service,group_key:'a'.repeat(64)}
const result=(items:unknown[])=>({data:{day:'2026-12-24',items}})

describe('个人关注',()=>{
  beforeEach(()=>{
    vi.clearAllMocks()
    mocks.account.name='alice'
  })
  it('服务和分组分别关注，提交时不传账号或报错正文',async()=>{
    mocks.get.mockResolvedValueOnce(result([service])).mockResolvedValueOnce(result([service,group]))
    const list=provideWatchlist()
    await list.reload()
    expect(list.includes(group)).toBe(false)
    const selected={...group,example:'摘要'}
    await list.toggle(selected)
    expect(mocks.post).toHaveBeenCalledWith('/v1/operations/watchlist',{...group,active:true},{params:{platform:'iquant'}})
    expect(list.includes(group)).toBe(true)
    expect(list.includes(service)).toBe(true)
  })
  it('退出后重建的页面不复用原账号数据，也不读写匿名关注',async()=>{
    mocks.get.mockResolvedValueOnce(result([group]))
    const first=provideWatchlist()
    await first.reload()
    mocks.account.name=''
    const next=provideWatchlist()
    await next.reload()
    await next.toggle(group)
    expect(next.includes(group)).toBe(false)
    expect(mocks.get).toHaveBeenCalledTimes(1)
    expect(mocks.post).not.toHaveBeenCalled()
  })
  it('迟到的旧响应不能覆盖新结果，读取失败不伪装成空列表',async()=>{
    let finish!:(value:unknown)=>void
    mocks.get.mockReturnValueOnce(new Promise(resolve=>{finish=resolve})).mockResolvedValueOnce(result([group]))
    const list=provideWatchlist()
    const older=list.reload()
    await list.reload()
    finish(result([]))
    await older
    expect(list.includes(group)).toBe(true)
    mocks.get.mockRejectedValueOnce(new Error())
    await list.reload()
    expect(list.snapshot.value).toBeUndefined()
    expect(list.error.value).toBeTruthy()
  })
})
