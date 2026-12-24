<script setup lang="ts">
import { ref } from 'vue'
import { account, logout } from '@/stores/account'
import { http } from '@/api/client'

defineProps<{ embedded?: boolean }>()

const name = ref('')
const password = ref('')
const platforms = ref<string[]>([...account.platforms])
const busy = ref(false)
const tip = ref('')
const ok = ref(false)

async function create() {
  if (busy.value) return
  tip.value = ''
  ok.value = false
  if (!name.value.trim() || password.value.length < 10 || !platforms.value.length) {
    tip.value = '请填写合法账号、至少 10 位初始密码，并至少勾选一个授权平台'
    return
  }
  busy.value = true
  try {
    await http.post('/v1/workspace/users', {
      name: name.value.trim(),
      password: password.value,
      platforms: platforms.value,
    })
    ok.value = true
    tip.value = `已创建运维账号「${name.value.trim()}」，首次登录须修改初始密码`
    name.value = ''
    password.value = ''
  } catch (e) {
    tip.value = e instanceof Error ? e.message : '创建失败，请检查账号格式和权限范围'
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <div class="account-box">
    <div v-if="!embedded" class="account-summary">
      <span><strong>{{ account.name }}</strong> · 内网工作台</span>
      <a-button size="small" @click="logout">退出登录</a-button>
    </div>

    <div v-if="account.admin" class="create-form">
      <p class="form-hint">为团队成员开通内网运维账号。新账号首次登录时将强制要求重置初始密码。</p>
      <a-form layout="vertical" @submit.prevent="create">
        <a-form-item label="运维账号" required>
          <a-input v-model:value="name" placeholder="2–48 位字母、数字、下划线或短横线" />
        </a-form-item>
        <a-form-item label="初始密码" required>
          <a-input-password v-model:value="password" autocomplete="new-password" placeholder="至少 10 位字符" />
        </a-form-item>
        <a-form-item label="授权平台" required>
          <a-checkbox-group v-model:value="platforms" :options="account.platforms" />
        </a-form-item>
        <a-alert v-if="tip" :type="ok ? 'success' : 'error'" show-icon :message="tip" style="margin-bottom: 12px" />
        <a-button type="primary" html-type="submit" :loading="busy">创建运维账号</a-button>
      </a-form>
    </div>
  </div>
</template>

<style scoped>
.account-summary {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  padding: 9px 12px;
  border-radius: 8px;
  background: var(--surface-subtle);
  border: 1px solid var(--border);
  margin-bottom: 12px;
  font-size: 12.5px;
}

.form-hint {
  margin: 0 0 12px;
  color: var(--text-secondary);
  font-size: 12px;
  line-height: 1.55;
}

.create-form :deep(.ant-form-item) {
  margin-bottom: 12px;
}
</style>
