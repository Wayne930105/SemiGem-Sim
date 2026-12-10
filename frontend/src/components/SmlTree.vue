<script setup lang="ts">
import type { TreeNode } from '../types'

defineOptions({ name: 'SmlTree' })
defineProps<{ node: TreeNode; depth?: number }>()
</script>

<template>
  <div :style="{ paddingLeft: (depth ?? 0) ? '14px' : '0' }" :class="(depth ?? 0) ? 'border-l border-edge/70' : ''">
    <div class="flex items-baseline gap-1.5 py-[1px] group">
      <span class="mono text-[11px] px-1 rounded"
            :class="node.fmt === 'L' ? 'text-ctrl bg-violet-500/10' : 'text-sky-300 bg-sky-500/10'">{{ node.fmt }}{{ node.fmt === 'L' ? ` [${node.count}]` : '' }}</span>
      <span v-if="node.value !== undefined" class="mono text-[11.5px] text-emerald-300 break-all">{{ node.value }}</span>
      <span v-if="node.label" class="text-[10.5px] font-bold text-amber-300/90">{{ node.label }}</span>
      <span v-if="node.desc" class="text-[10px] text-mute leading-tight">— {{ node.desc }}</span>
    </div>
    <SmlTree v-for="(c, i) in node.children ?? []" :key="i" :node="c" :depth="(depth ?? 0) + 1" />
  </div>
</template>
