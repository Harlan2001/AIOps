<script setup lang="ts">
import { ref } from 'vue'
import { account,logout } from '@/stores/account'
import { http } from '@/api/client'
const name=ref('')
const password=ref('')
const platforms=ref<string[]>([])
const tip=ref('')
async function create() {
  try {
    await http.post('/v1/workspace/users',{name:name.value,password:password.value,platforms:platforms.value})
    tip.value='已创建运维账号，首次登录须改密'
    password.value=''
  } catch (e) { tip.value=e instanceof Error ? e.message : '创建失败' }
}
</script>
<template>
  <p>{{ account.name }} · 内网环境 <a-button size="small" @click="logout">退出登录</a-button></p>
  <details v-if="account.admin">
    <summary>新增运维账号</summary>
    <a-space direction="vertical">
      <a-input v-model:value="name" placeholder="账号，2–48 位字母、数字、下划线或短横线" />
      <a-input-password v-model:value="password" autocomplete="new-password" placeholder="初始密码，至少 10 位" />
      <a-checkbox-group v-model:value="platforms" :options="account.platforms"/>
      <a-button @click="create">创建账号</a-button> {{ tip }}
    </a-space>
  </details>
</template>
<style scoped>summary{cursor:pointer;margin:10px 0}</style>
