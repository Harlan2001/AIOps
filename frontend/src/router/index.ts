import { createRouter, createWebHistory } from 'vue-router'

import { usePlatformStore } from '@/stores/platform'

const router = createRouter({
  history: createWebHistory('/'),
  routes: [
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
      meta: { title: '开盘检查', platform: 'iquant' },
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

router.afterEach((to) => {
  const platform = usePlatformStore()
  if (!platform.ready) { document.title = '选择监控平台 · AIOps'; return }
  document.title = `${String(to.meta.title ?? '工作台')} · AIOps · ${platform.current.name}`
})

router.onError(() => {
  if (router.currentRoute.value.name !== 'route-error') {
    void router.replace({ name: 'route-error' })
  }
})

export default router
