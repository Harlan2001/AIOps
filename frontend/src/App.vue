<script setup lang="ts">
import zhCN from 'ant-design-vue/es/locale/zh_CN'
import { theme as antTheme } from 'ant-design-vue'
import PlatformSettings from '@/components/PlatformSettings.vue'
import { usePlatformStore } from '@/stores/platform'
import MainLayout from '@/layouts/MainLayout.vue'

const platform = usePlatformStore()
const theme = {
  algorithm: antTheme.darkAlgorithm,
  token: {
    colorPrimary: '#4c8dff',
    colorInfo: '#4c8dff',
    colorSuccess: '#5fd0a0',
    colorWarning: '#e6b566',
    colorError: '#ff8f8f',
    colorText: '#f5f5f5',
    colorTextSecondary: '#b4b4bb',
    colorBgLayout: '#0d0d0f',
    colorBgContainer: '#161618',
    colorBgElevated: '#1f1f22',
    colorBorder: 'rgba(255,255,255,0.12)',
    colorBorderSecondary: 'rgba(255,255,255,0.07)',
    borderRadius: 8,
    controlHeight: 38,
    fontSize: 14,
    fontFamily: "-apple-system, BlinkMacSystemFont, 'Segoe UI', 'PingFang SC', 'Microsoft YaHei', sans-serif",
  },
  components: {
    Button: { borderRadius: 8, fontWeight: 500 },
    Card: { borderRadiusLG: 12 },
    Menu: {
      itemBorderRadius: 9,
      itemMarginInline: 12,
      itemBg: 'transparent',
      itemColor: '#b4b4bb',
      itemHoverColor: '#f5f5f5',
      itemHoverBg: '#27272b',
      itemSelectedBg: '#2a2a2e',
      itemSelectedColor: '#f5f5f5',
    },
    Table: { headerBg: '#1c1c1f', headerColor: '#b4b4bb' },
    Layout: { headerBg: '#111113', siderBg: '#111113', bodyBg: '#0d0d0f' },
  },
}
</script>

<template>
  <a-config-provider :locale="zhCN" :theme="theme">
    <MainLayout v-if="platform.ready" />
    <PlatformSettings v-else />
  </a-config-provider>
</template>
