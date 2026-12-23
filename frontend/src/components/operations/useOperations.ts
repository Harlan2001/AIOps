import { ref } from 'vue'
import { useRouter } from 'vue-router'
import { useConversations } from '@/stores/conversations'
import { usePlatformStore } from '@/stores/platform'
import { http } from '@/api/client'

export function useOperations() {
  const platform = usePlatformStore().platform
  const sessions = useConversations()
  const router = useRouter()
  const busy = ref(false)
  const error = ref('')
  async function call<T>(path:string, body?:object, params:object={}) {
    busy.value=true
    error.value=''
    try {
      const response=await http.request<T>({url:'/v1/operations/'+path,method:body?'POST':'GET',
        params:{platform,...params},data:body,timeout:120000})
      return response.data
    } catch { error.value='读取或保存失败，请检查登录和内网连接后重试。' }
    finally { busy.value=false }
  }
  function diagnose(text:string, day:string) {
    sessions.open()
    sessions.current.draft={text,businessDate:day.replace(/-/g,''),policy:'rules'}
    void router.push({name:'diagnose',state:{originPlatform:platform,originThread:sessions.current.id}})
  }
  return {platform,busy,error,call,diagnose}
}
