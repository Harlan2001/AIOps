<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'

const props = defineProps<{ text: string }>()
const emit = defineEmits<{ reading: [active:boolean] }>()
const viewport = ref<HTMLElement>()
const line = ref<HTMLElement>()
const distance = ref(0)
const hovered = ref(false)
const focused = ref(false)
const reading = computed(() => distance.value > 0 && (hovered.value || focused.value))
const motion = window.matchMedia('(prefers-reduced-motion: reduce)')
const reduced = ref(motion.matches)
const updateMotion = () => { reduced.value = motion.matches }
let observer: ResizeObserver | undefined

// 按实际列宽测量，中英文、长标识和窗口缩放使用同一套计算。
function measure() {
  if (!viewport.value || !line.value) return
  distance.value = Math.max(0, line.value.scrollWidth - viewport.value.clientWidth)
}
function onFocus(event: FocusEvent) {
  focused.value = (event.target as HTMLElement).matches(':focus-visible')
}
watch(() => props.text, measure, { flush:'post' })
watch(reading, active => emit('reading', active))
onMounted(() => {
  observer = new ResizeObserver(measure)
  if (viewport.value) observer.observe(viewport.value)
  motion.addEventListener('change', updateMotion)
  measure()
})
onBeforeUnmount(() => {
  if (reading.value) emit('reading', false)
  observer?.disconnect()
  motion.removeEventListener('change', updateMotion)
})
</script>

<template>
  <span ref="viewport" class="overflow-text" :class="{ moving:reading && !reduced }"
    :tabindex="distance > 0 ? 0 : undefined" :title="reduced && distance > 0 ? text : undefined"
    :style="{ '--travel': -distance + 'px', '--duration': Math.max(1, distance / 42) + 's' }"
    @pointerenter="hovered = $event.pointerType === 'mouse'" @pointerleave="hovered = false"
    @focus="onFocus" @blur="focused = false">
    <span :key="text" ref="line" class="line">{{ text }}</span>
  </span>
</template>

<style scoped>
.overflow-text,.line { display:block; min-width:0; overflow:hidden; white-space:nowrap; }
.line { text-overflow:ellipsis; }
.overflow-text:focus-visible { outline:1px solid var(--border-strong); outline-offset:2px; border-radius:2px; }
/* 避免鼠标划过触发快速闪动。只走一次，最后一个字停在列内。 */
.moving .line { width:max-content; animation:read-line var(--duration) linear .45s both; }
@keyframes read-line {
  from { transform:translateX(0); }
  to { transform:translateX(var(--travel)); }
}
</style>
