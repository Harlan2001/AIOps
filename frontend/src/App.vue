<script setup lang="ts">
import { watch } from 'vue'
import zhCN from 'ant-design-vue/es/locale/zh_CN'
import { theme as antTheme } from 'ant-design-vue'
import PlatformSettings from '@/components/PlatformSettings.vue'
import { usePlatformStore } from '@/stores/platform'
import MainLayout from '@/layouts/MainLayout.vue'

import { account, session } from '@/stores/account'
import LocalLogin from '@/components/LocalLogin.vue'
import { useConversations } from '@/stores/conversations'

const platform = usePlatformStore()

function syncWorkspaceAccount() {
  if (account.enabled && account.name && !account.change) {
    // 优先恢复当前账号上次使用的授权平台，仅首次多平台登录时引导选择。
    platform.restoreForUser(account.name, account.platforms)
    platform.signature = account.name
    useConversations().loadHistory()
  }
}

void session().then(syncWorkspaceAccount)
watch(() => [account.enabled, account.name, account.change, account.platforms.join(',')], syncWorkspaceAccount)

const theme = {
  algorithm: antTheme.darkAlgorithm,
  token: {
    colorBgBase: '#090909',
    colorPrimary: '#ff9f43',
    colorInfo: '#78beff',
    colorSuccess: '#4be3b5',
    colorWarning: '#ff9f43',
    colorError: '#ff7b8e',
    colorText: '#f3f3f3',
    colorTextSecondary: '#a8a8a8',
    colorBgLayout: '#090909',
    colorBgContainer: '#161616',
    colorBgElevated: '#1d1d1d',
    colorBorder: '#2b2b2b',
    colorBorderSecondary: '#212121',
    borderRadius: 7,
    controlHeight: 30,
    fontSize: 13,
    fontFamily: "-apple-system, BlinkMacSystemFont, 'Segoe UI', 'PingFang SC', 'Microsoft YaHei', sans-serif",
  },
  components: {
    Button: { borderRadius: 7, fontWeight: 500, controlHeight: 29, controlHeightSM: 25 },
    Input: { controlHeight: 30, borderRadius: 7 },
    Select: { controlHeight: 30, borderRadius: 7 },
    DatePicker: { controlHeight: 30, borderRadius: 7 },
    Card: { borderRadiusLG: 10 },
    Menu: {
      itemBorderRadius: 7,
      itemMarginInline: 10,
      itemBg: 'transparent',
      itemColor: '#a8a8a8',
      itemHoverColor: '#f3f3f3',
      itemHoverBg: '#232323',
      itemSelectedBg: '#262626',
      itemSelectedColor: '#f3f3f3',
    },
    Table: { headerBg: '#1b1b1b', headerColor: '#a8a8a8' },
    Layout: { headerBg: '#111111', siderBg: '#111111', bodyBg: '#090909' },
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
