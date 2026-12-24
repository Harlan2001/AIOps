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
    :open="true"
    :footer="null"
    :width="520"
    centered
    wrap-class-name="platform-modal"
    :closable="!initial"
    :mask-closable="!initial"
    :keyboard="!initial"
    @cancel="emit('close')"
  >
    <div class="platform-dialog">
      <header class="platform-dialog-head">
        <h2>{{ initial ? '选择监控平台' : '平台与偏好设置' }}</h2>
        <p v-if="initial">选择首次进入的监控平台，后续将自动记忆，也可随时在侧栏左上角一键切换。</p>
        <template v-if="!initial">
          <h3><UserOutlined /> 账户与署名</h3>
          <AccountSettings v-if="account.enabled" />
          <template v-else>
            <p class="sig-note">暂未启用登录服务。标注署名仅保存在此浏览器，提交标注时可修改。</p>
            <a-input
              v-model:value="signature"
              placeholder="默认标注署名（可选）"
              aria-label="默认标注署名"
              :maxlength="50"
              allow-clear
            />
          </template>
          <h3>监控平台</h3>
        </template>
      </header>

      <div class="platform-grid" role="radiogroup" aria-label="监控平台">
        <button
          v-for="item in PLATFORM_OPTIONS.filter(p => !account.enabled || !account.platforms.length || account.platforms.includes(p.id))"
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

      <p v-if="!initial && pending !== platform.platform" class="switch-note">
        切换后将显示所选平台的会话。未发送的内容会清空，{{ account.enabled ? '已同步的会话保存在当前账号，最近列表显示 50 条。' : '已完成的会话保留在当前标签页。' }}
      </p>
      <footer class="platform-dialog-actions">
        <a-button v-if="!initial" @click="emit('close')">取消</a-button>
        <a-button type="primary" :disabled="!pending" @click="confirm">
          {{ initial ? '进入平台' : pending === platform.platform ? '保存' : '确认切换' }}
        </a-button>
      </footer>
    </div>
  </a-modal>
</template>

<style scoped>
.platform-dialog h3 {
  margin: 16px 0 8px;
  font-size: 13px;
  font-weight: 600;
  color: var(--text-primary);
}

.sig-note {
  margin: 0 0 8px;
  color: var(--text-muted);
  font-size: 12px;
}

.switch-note {
  margin: 12px 0 0;
  font-size: 12px;
  color: var(--accent);
}
</style>

<style>
.platform-modal .ant-modal {
  max-width: calc(100vw - 24px);
}

.platform-modal .ant-modal-content {
  padding: 0;
  overflow: hidden;
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: 12px;
  box-shadow: 0 24px 64px rgba(0, 0, 0, 0.65);
}

.platform-modal .ant-modal-close {
  top: 14px;
  right: 14px;
  color: var(--text-muted);
}

.platform-modal .ant-modal-close:hover {
  color: var(--text-primary);
  background: var(--surface-hover);
}

.platform-dialog {
  padding: 22px 22px 18px;
}

.platform-dialog-head h2 {
  margin: 0 0 6px;
  color: var(--text-primary);
  font-size: 17px;
  font-weight: 600;
}

.platform-dialog-head > p {
  margin: 0 0 16px;
  color: var(--text-secondary);
  font-size: 12px;
  line-height: 1.55;
}

.platform-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(190px, 1fr));
  gap: 10px;
}

.capability {
  margin-top: 10px;
  padding: 2px 7px;
  color: var(--text-secondary);
  border: 1px solid var(--border);
  border-radius: 5px;
  font-size: 11px;
}

.platform-card {
  display: flex;
  min-height: 102px;
  padding: 13px;
  flex-direction: column;
  align-items: flex-start;
  color: var(--text-primary);
  text-align: left;
  background: var(--surface-subtle);
  border: 1px solid var(--border);
  border-radius: 10px;
  cursor: pointer;
  transition: background 140ms ease, border-color 140ms ease;
}

.platform-card:hover {
  background: var(--surface-hover);
  border-color: var(--border-strong);
}

.platform-card.active {
  background: var(--surface-hover);
  border-color: var(--accent);
}

.platform-card-top {
  display: flex;
  width: 100%;
  margin-bottom: 10px;
  align-items: center;
  justify-content: space-between;
}

.platform-avatar {
  display: grid;
  width: 30px;
  height: 30px;
  place-items: center;
  color: var(--text-secondary);
  background: #242424;
  border-radius: 8px;
  font-size: 11.5px;
  font-weight: 650;
}

.platform-card.active .platform-avatar {
  color: var(--accent);
  background: var(--accent-soft);
}

.platform-radio {
  display: grid;
  width: 17px;
  height: 17px;
  place-items: center;
  color: #111;
  border: 1px solid var(--border-strong);
  border-radius: 50%;
  font-size: 10px;
}

.platform-radio.checked {
  color: #111;
  background: var(--accent);
  border-color: var(--accent);
}

.platform-card strong {
  margin-bottom: 3px;
  font-size: 14px;
  font-weight: 600;
}

.platform-card small {
  color: var(--text-muted);
  font-size: 11.5px;
  line-height: 1.45;
}

.platform-dialog-actions {
  display: flex;
  margin-top: 18px;
  gap: 8px;
  justify-content: flex-end;
}
</style>
