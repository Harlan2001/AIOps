import { createRouter, createWebHistory } from 'vue-router'

import { useConversations } from '@/stores/conversations'
import { usePlatformStore } from '@/stores/platform'

const router = createRouter({
  history: createWebHistory('/'),
  scrollBehavior(to, from, saved) {
    if (saved) return saved
    return to.path === from.path ? false : { top: 0 }
  },
  routes: [
    {
      path: '/knowledge',
      name: 'knowledge',
      component: () => import('@/views/knowledge/KnowledgeView.vue'),
      meta: { title: '知识与记忆' },
    },
    { path: '/', redirect: '/diagnose' },
    {
      path: '/dashboard',
      name: 'dashboard',
      component: () => import('@/views/dashboard/DashboardView.vue'),
      meta: { title: '运维总览' },
    },
    {
      path: '/diagnose',
      name: 'diagnose',
      component: () => import('@/views/diagnose/DiagnoseView.vue'),
      meta: { title: '诊断会话' },
    },
    {
      path: '/batch',
      name: 'batch',
      component: () => import('@/views/batch/BatchView.vue'),
      meta: { title: '批量回放', platform: 'dimple' },
    },
    {
      path: '/realtime',
      name: 'realtime',
      component: () => import('@/views/realtime/RealtimeView.vue'),
      meta: { title: '实时监控' },
    },
    {
      path: '/preopen',
      name: 'preopen',
      component: () => import('@/views/preopen/PreopenView.vue'),
      meta: { title: '业务巡检' },
    },
    {
      path: '/history',
      redirect: to => ({ name: 'realtime', query: { ...to.query, view: 'history' } }),
    },
    {
      path: '/route-error',
      name: 'route-error',
      component: () => import('@/views/system/NotFoundView.vue'),
      meta: { title: '页面加载失败' },
    },
    {
      path: '/:pathMatch(.*)*',
      name: 'not-found',
      component: () => import('@/views/system/NotFoundView.vue'),
      meta: { title: '页面不存在' },
    },
  ],
})

router.beforeEach((to) => {
  const platform = usePlatformStore()
  if (platform.ready && to.meta.platform && to.meta.platform !== platform.platform) {
    return { name: 'diagnose' }
  }
  return true
})

router.afterEach((to, _from, failure) => {
  if (failure) return
  const platform = usePlatformStore()
  // 页面返回按钮和浏览器前进、后退都走这里。历史状态只保存平台和会话标识。
  if (to.name === 'diagnose' && platform.ready && history.state?.chatPlatform === platform.platform) {
    const sessions = useConversations()
    const id = history.state.chatThread
    if (typeof id === 'string' && id !== sessions.current.id) sessions.open(id)
  }
  if (!platform.ready) { document.title = '选择监控平台 · AIOps'; return }
  document.title = `${String(to.meta.title ?? '工作台')} · AIOps · ${platform.current.name}`
})

router.onError(() => {
  if (router.currentRoute.value.name !== 'route-error') {
    void router.replace({ name: 'route-error' })
  }
})

export default router
