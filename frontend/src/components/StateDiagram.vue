<script setup lang="ts">
import { computed } from 'vue'
import type { Diagram, Tone } from '../lib/diagrams'
import type { TransitionEvt } from '../types'

const props = defineProps<{
  diagram: Diagram
  active: string | undefined
  path: string[]
  last?: TransitionEvt
  now: number
}>()

const TONE: Record<Tone, { stroke: string; fill: string }> = {
  ok: { stroke: '#34d399', fill: 'rgba(52,211,153,.16)' },
  info: { stroke: '#22d3ee', fill: 'rgba(34,211,238,.14)' },
  warn: { stroke: '#fbbf24', fill: 'rgba(251,191,36,.14)' },
  bad: { stroke: '#f87171', fill: 'rgba(248,113,113,.2)' },
  idle: { stroke: '#94a3b8', fill: 'rgba(148,163,184,.12)' },
}

const recent = computed(() => props.last && props.now - props.last.ts < 2600 ? props.last : undefined)
const uid = Math.random().toString(36).slice(2, 8)

function edgeActive(triggers: string[]) {
  return !!recent.value && triggers.includes(recent.value.trigger)
}
</script>

<template>
  <div class="panel flex flex-col min-w-0">
    <div class="panel-title justify-between whitespace-nowrap">
      <span>{{ diagram.title }}</span>
      <span class="mono normal-case tracking-normal text-[11px] truncate min-w-0"
            :style="{ color: TONE[diagram.nodes.find(n => n.id === active)?.tone ?? 'idle'].stroke }">
        {{ path.join(' › ') }}
      </span>
    </div>
    <svg viewBox="0 0 380 196" class="w-full h-auto max-h-[300px] px-2 py-2 select-none">
      <defs>
        <marker :id="`arr-${uid}`" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="5" markerHeight="5" orient="auto-start-reverse">
          <path d="M0 0 L10 5 L0 10 z" fill="#4d5d78" />
        </marker>
        <marker :id="`arr-hot-${uid}`" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="5" markerHeight="5" orient="auto-start-reverse">
          <path d="M0 0 L10 5 L0 10 z" fill="#22d3ee" />
        </marker>
        <filter :id="`glow-${uid}`" x="-30%" y="-30%" width="160%" height="160%">
          <feGaussianBlur stdDeviation="3" result="b" />
          <feMerge><feMergeNode in="b" /><feMergeNode in="SourceGraphic" /></feMerge>
        </filter>
      </defs>

      <!-- 父狀態 (Superstate) -->
      <g v-for="n in diagram.nodes.filter(n => n.group)" :key="n.id">
        <rect :x="n.x" :y="n.y" :width="n.w" :height="n.h" rx="8"
              :fill="path.includes(n.id) ? 'rgba(34,211,238,.04)' : 'transparent'"
              :stroke="path.includes(n.id) ? '#22d3ee88' : '#2a3b58'" stroke-dasharray="4 3" />
        <text :x="n.x + 8" :y="n.y + 12" font-size="8.5" font-weight="700" letter-spacing=".08em"
              :fill="path.includes(n.id) ? '#22d3ee' : '#4d5d78'">{{ n.label }}</text>
      </g>

      <!-- 轉移 -->
      <g v-for="(e, i) in diagram.edges" :key="i">
        <path :d="e.d" fill="none" :stroke="edgeActive(e.triggers) ? '#22d3ee' : (e.tone === 'bad' ? '#7f3b45' : '#3a4a66')"
              :stroke-width="edgeActive(e.triggers) ? 2.2 : 1.2"
              :stroke-dasharray="edgeActive(e.triggers) ? '5 3' : undefined"
              :class="{ 'edge-flow': edgeActive(e.triggers) }"
              :marker-end="`url(#${edgeActive(e.triggers) ? 'arr-hot' : 'arr'}-${uid})`" />
        <text :x="e.lx" :y="e.ly" font-size="8" :text-anchor="e.anchor ?? 'middle'" class="mono"
              :fill="edgeActive(e.triggers) ? '#a5f3fc' : (e.tone === 'bad' ? '#b4636d' : '#64748b')">{{ e.label }}</text>
      </g>

      <!-- 葉狀態 -->
      <g v-for="n in diagram.nodes.filter(n => !n.group)" :key="n.id">
        <rect :x="n.x" :y="n.y" :width="n.w" :height="n.h" rx="6"
              :fill="active === n.id ? TONE[n.tone ?? 'info'].fill : '#0d1628'"
              :stroke="active === n.id ? TONE[n.tone ?? 'info'].stroke : '#2a3b58'"
              :stroke-width="active === n.id ? 1.8 : 1"
              :filter="active === n.id ? `url(#glow-${uid})` : undefined"
              :class="{ 'pulse-bad': active === n.id && n.tone === 'bad' }" />
        <text :x="n.x + n.w / 2" :y="n.y + (n.sub ? n.h / 2 - 2 : n.h / 2 + 3.5)" text-anchor="middle"
              font-size="10" font-weight="700"
              :fill="active === n.id ? '#fff' : '#7f90ab'">{{ n.label }}</text>
        <text v-if="n.sub" :x="n.x + n.w / 2" :y="n.y + n.h / 2 + 10" text-anchor="middle" font-size="7.5"
              :fill="active === n.id ? TONE[n.tone ?? 'info'].stroke : '#4d5d78'">{{ n.sub }}</text>
      </g>
    </svg>
  </div>
</template>

<style scoped>
.edge-flow { animation: flow .6s linear infinite; }
@keyframes flow { to { stroke-dashoffset: -16; } }
.pulse-bad { animation: pb 1s ease-in-out infinite; }
@keyframes pb { 50% { stroke-opacity: .3; } }
</style>
