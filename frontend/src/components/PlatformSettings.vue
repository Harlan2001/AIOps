<script setup lang="ts">
import { ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { CheckOutlined, UserOutlined } from '@ant-design/icons-vue'
import { PLATFORM_OPTIONS, type PlatformId } from '@/constants/platforms'
import { useExperience } from '@/stores/experience'
import { usePlatformStore } from '@/stores/platform'

import { account } from '@/stores/account'
import AccountSettings from './AccountSettings.vue'

const emit = defineEmits<{ close: [] }>()
const route = useRoute()
const router = useRouter()
const platform = usePlatformStore()
const initial = !platform.ready
const pending = ref<PlatformId | undefined>(initial ? undefined : platform.platform)
const signature = ref(platform.signature)

async function confirm() {
  const id = pending.value
  if (!id) return
  const changed = !initial && id !== platform.platform
  if (changed && useExperience().editing && !window.confirm('切换平台将丢弃未保存的资料修改，继续切换？')) return
  if (route.meta.platform && route.meta.platform !== id) {
    await router.replace({ name: 'diagnose' })
  } else if (changed && Object.keys(route.query).length) {
    await router.replace({ path: route.path, query: {} })
  }
  platform.setPlatform(id, signature.value)
  document.title = `${String(route.meta.title ?? '工作台')} · AIOps · ${platform.current.name}`
  emit('close')
}
</script>

<template>
  <a-modal
    :open="true" :footer="null" :width="560" centered wrap-class-name="platform-modal"
    :closable="!initial" :mask-closable="!initial" :keyboard="!initial" @cancel="emit('close')"
  >
    <div class="platform-dialog">
      <header class="platform-dialog-head">
        <h2>{{ initial ? '选择监控平台' : '设置' }}</h2>
        <AccountSettings v-if="initial && account.enabled" />
        <p v-if="initial && !account.enabled">两个平台均支持会话、监控、运维总览和知识与记忆。可随时在设置中切换。</p>
        <template v-if="!initial">
          <h3><UserOutlined /> 账户信息</h3>
          <AccountSettings v-if="account.enabled" />
          <p v-else>暂未接入登录服务。标注署名仅保存在此浏览器，提交标注时可修改。</p>
          <a-input v-if="!account.enabled" v-model:value="signature" placeholder="默认标注署名（可选）" aria-label="默认标注署名" :maxlength="50" allow-clear />
          <h3>切换平台</h3>
        </template>
      </header>
      <div class="platform-grid" role="radiogroup" aria-label="监控平台">
        <button
          v-for="item in PLATFORM_OPTIONS.filter(p => !account.enabled || account.platforms.includes(p.id))"
          :key="item.id"
          type="button"
          role="radio"
          class="platform-card"
          :class="{ active: pending === item.id }"
          :aria-checked="pending === item.id"
          @click="pending = item.id"
        >
          <span class="platform-card-top">
            <span class="platform-avatar">{{ item.shortName }}</span>
            <span class="platform-radio" :class="{ checked: pending === item.id }">
              <CheckOutlined v-if="pending === item.id" />
            </span>
          </span>
          <strong>{{ item.name }}</strong>
          <small>{{ item.description }}</small>
          <span class="capability">{{ item.id === 'iquant' ? '业务巡检 · 开盘检查' : '业务巡检 · 批量回放' }}</span>
        </button>
      </div>

      <p v-if="!initial && pending !== platform.platform" class="switch-note">切换后将显示所选平台的会话。未发送的内容会清空，{{ account.enabled ? '已同步的会话保存在当前账号，最近列表显示 50 条。' : '已完成的会话保留在当前标签页。' }}</p>
      <footer class="platform-dialog-actions">
        <a-button v-if="!initial" @click="emit('close')">取消</a-button>
        <a-button type="primary" :disabled="!pending" @click="confirm">{{ initial ? '进入平台' : pending === platform.platform ? '保存' : '确认切换' }}</a-button>
      </footer>
    </div>
  </a-modal>
</template>

<style scoped>
.platform-dialog h3 { margin: 20px 0 10px; font-size: 14px; }
.switch-note { margin: 14px 0 0; font-size: 13px; color: var(--warning); }
</style>

<style>
.platform-modal .ant-modal {
  max-width: calc(100vw - 24px);
}

.platform-modal .ant-modal-content {
  padding: 0;
  overflow: hidden;
  background: #090909;
  border: 1px solid rgba(255, 255, 255, 0.12);
  border-radius: 10px;
  box-shadow: 0 24px 64px rgba(0, 0, 0, 0.6);
}

.platform-modal .ant-modal-close {
  top: 16px;
  right: 16px;
  color: var(--text-muted);
}

.platform-modal .ant-modal-close:hover {
  color: var(--text-primary);
  background: var(--surface-hover);
}

.platform-dialog {
  padding: 26px 26px 22px;
}

.platform-dialog-head h2 {
  margin: 0 0 6px;
  color: var(--text-primary);
  font-size: 18px;
  font-weight: 650;
  letter-spacing: -0.01em;
}

.platform-dialog-head p {
  margin: 0 0 20px;
  color: var(--text-muted);
  font-size: 13px;
  line-height: 1.6;
}

.platform-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(200px, 1fr));
  gap: 12px;
}

.capability { margin-top:14px; padding:3px 8px; color:#ccc; border:1px solid var(--border); border-radius:5px; font-size:12px; }
.platform-card {
  display: flex;
  min-height: 112px;
  padding: 16px;
  flex-direction: column;
  align-items: flex-start;
  color: var(--text-primary);
  text-align: left;
  background: #111111;
  border: 1px solid rgba(255, 255, 255, 0.08);
  border-radius: 12px;
  cursor: pointer;
  transition: background 160ms ease, border-color 160ms ease;
}

.platform-card:hover {
  background: #171717;
  border-color: rgba(255, 255, 255, 0.16);
}

.platform-card.active {
  background: #161616;
  border-color: var(--brand);
  box-shadow: 0 0 0 1px var(--brand);
}

.platform-card-top {
  display: flex;
  width: 100%;
  margin-bottom: 12px;
  align-items: center;
  justify-content: space-between;
}

.platform-avatar {
  display: grid;
  width: 34px;
  height: 34px;
  place-items: center;
  color: var(--text-secondary);
  background: #1d1d1d;
  border-radius: 9px;
  font-size: 12px;
  font-weight: 650;
}

.platform-card.active .platform-avatar {
  color: var(--text-primary);
  background: var(--brand-soft);
}

.platform-radio {
  display: grid;
  width: 18px;
  height: 18px;
  place-items: center;
  color: #fff;
  border: 1px solid rgba(255, 255, 255, 0.22);
  border-radius: 50%;
  font-size: 10px;
}

.platform-radio.checked {
  color: #121212;
  background: var(--brand);
  border-color: var(--brand);
}

.platform-card strong {
  margin-bottom: 4px;
  font-size: 15px;
  font-weight: 600;
}

.platform-card small {
  color: var(--text-muted);
  font-size: 12px;
  line-height: 1.5;
}

.platform-dialog-actions {
  display: flex;
  margin-top: 22px;
  gap: 8px;
  justify-content: flex-end;
}

.platform-cancel {
  color: var(--text-secondary);
  background: transparent;
  border-color: rgba(255, 255, 255, 0.14);
}
</style>
