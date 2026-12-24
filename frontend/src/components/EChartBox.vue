<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref, watch } from 'vue'
import * as echarts from 'echarts'

const props = withDefaults(defineProps<{
  option: echarts.EChartsOption
  height?: number | string
  ariaLabel?: string
}>(), {
  height: 200,
  ariaLabel: '统计图表',
})

const emit = defineEmits<{
  select: [params: echarts.ECElementEvent]
}>()

const container = ref<HTMLDivElement | null>(null)
let instance: echarts.ECharts | null = null
let observer: ResizeObserver | null = null

function render() {
  if (!container.value) return
  if (!instance) {
    instance = echarts.init(container.value)
    instance.on('click', (params) => {
      emit('select', params as echarts.ECElementEvent)
    })
  }
  instance.setOption(props.option, true)
}

onMounted(() => {
  render()
  if (container.value) {
    observer = new ResizeObserver(() => instance?.resize())
    observer.observe(container.value)
  }
})

watch(() => props.option, render, { deep: true, flush: 'post' })

onBeforeUnmount(() => {
  observer?.disconnect()
  instance?.dispose()
  instance = null
})
</script>

<template>
  <div
    ref="container"
    class="echart-box"
    role="img"
    :aria-label="ariaLabel"
    :style="{ height: typeof height === 'number' ? `${height}px` : height }"
  />
</template>

<style scoped>
.echart-box {
  width: 100%;
  min-width: 0;
}
</style>
