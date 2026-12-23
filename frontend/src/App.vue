<script setup lang="ts">
import zhCN from 'ant-design-vue/es/locale/zh_CN'
import { theme as antTheme } from 'ant-design-vue'
import PlatformSettings from '@/components/PlatformSettings.vue'
import { usePlatformStore } from '@/stores/platform'
import MainLayout from '@/layouts/MainLayout.vue'

import { account, session } from '@/stores/account'
import LocalLogin from '@/components/LocalLogin.vue'
import { useConversations } from '@/stores/conversations'
const platform = usePlatformStore()
void session().then(() => {
  if (account.enabled && account.name && !account.change) {
    if (!account.platforms.includes(platform.platform)) platform.ready = false
    platform.signature = account.name
    useConversations().loadHistory()
  }
})
const theme = {
  algorithm: antTheme.darkAlgorithm,
  token: {
    colorBgBase: '#090909',
    colorPrimary: '#bcbcbc',
    colorInfo: '#bcbcbc',
    colorSuccess: '#5fd0a0',
    colorWarning: '#e6b566',
    colorError: '#ff8f8f',
    colorText: '#f5f5f5',
    colorTextSecondary: '#b4b4b4',
    colorBgLayout: '#090909',
    colorBgContainer: '#181818',
    colorBgElevated: '#1f1f1f',
    colorBorder: 'rgba(255,255,255,0.12)',
    colorBorderSecondary: 'rgba(255,255,255,0.07)',
    borderRadius: 6,
    controlHeight: 32,
    fontSize: 14,
    fontFamily: "-apple-system, BlinkMacSystemFont, 'Segoe UI', 'PingFang SC', 'Microsoft YaHei', sans-serif",
  },
  components: {
    Button: { borderRadius: 6, fontWeight: 500 },
    Card: { borderRadiusLG: 8 },
    Menu: {
      itemBorderRadius: 9,
      itemMarginInline: 12,
      itemBg: 'transparent',
      itemColor: '#b4b4b4',
      itemHoverColor: '#f5f5f5',
      itemHoverBg: '#272727',
      itemSelectedBg: '#2a2a2a',
      itemSelectedColor: '#f5f5f5',
    },
    Table: { headerBg: '#1c1c1c', headerColor: '#b4b4b4' },
    Layout: { headerBg: '#121212', siderBg: '#121212', bodyBg: '#090909' },
  },
}
</script>

<template>
  <a-config-provider :locale="zhCN" :theme="theme">
    <LocalLogin v-if="!account.ready || (account.enabled && (!account.name || account.change))" />
    <MainLayout v-else-if="platform.ready" />
    <PlatformSettings v-else />
  </a-config-provider>
</template>
