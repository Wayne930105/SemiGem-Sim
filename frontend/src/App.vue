<script setup lang="ts">
import { computed } from 'vue'
import { useSim } from './composables/useSim'
import { commDiagram, controlDiagram, processDiagram } from './lib/diagrams'
import StateDiagram from './components/StateDiagram.vue'
import ChamberPanel from './components/ChamberPanel.vue'
import OperatorPanel from './components/OperatorPanel.vue'
import DataTables from './components/DataTables.vue'
import HostConsole from './components/HostConsole.vue'
import ScenarioFaultPanel from './components/ScenarioFaultPanel.vue'
import PacketAnalyzer from './components/PacketAnalyzer.vue'

const { connected, snapshot, lastTransition, toasts, now } = useSim()
const s = computed(() => snapshot.value)

const chips = computed(() => {
  const v = s.value
  if (!v) return []
  const tone = (ok: boolean, warn = false) => ok ? 'ok' : warn ? 'warn' : 'bad'
  return [
    { k: 'HSMS', v: v.hsms.state, t: tone(v.hsms.state === 'SELECTED', v.hsms.state === 'NOT_SELECTED') },
    { k: 'COMM', v: v.comm.state, t: tone(v.comm.state === 'COMMUNICATING', v.comm.state !== 'DISABLED') },
    { k: 'CONTROL', v: v.control.state.replace('_', '-'), t: tone(v.control.state === 'ONLINE_REMOTE', v.control.state.startsWith('ONLINE') || v.control.state === 'ATTEMPT_ONLINE') },
    { k: 'PROCESS', v: v.process.state, t: v.process.state === 'ALARM' ? 'bad' : v.process.state === 'IDLE' ? 'idle' : 'ok' },
  ]
})
const toneCls: Record<string, string> = {
  ok: 'border-emerald-500/40 text-emerald-300 bg-emerald-500/10',
  warn: 'border-amber-500/40 text-amber-300 bg-amber-500/10',
  bad: 'border-red-500/50 text-red-300 bg-red-500/10',
  idle: 'border-slate-500/40 text-slate-300 bg-slate-500/10',
}
const clock = computed(() => new Date(now.value).toLocaleTimeString('en-GB', { hour12: false }))
const alarmCount = computed(() => s.value?.alarms.filter(a => a.active).length ?? 0)
</script>

<template>
  <div class="h-full flex flex-col min-h-0">
    <!-- ===== Header ===== -->
    <header class="shrink-0 flex items-center gap-4 px-4 h-[52px] border-b border-edge bg-[#080e1b]/90 backdrop-blur">
      <div class="flex items-center gap-2.5">
        <svg viewBox="0 0 32 32" class="w-7 h-7"><circle cx="16" cy="16" r="12" fill="none" stroke="#22d3ee" stroke-width="2.5" /><circle cx="16" cy="16" r="5" fill="#34d399" /><path d="M16 1v6M16 25v6M1 16h6M25 16h6" stroke="#22d3ee" stroke-width="2" /></svg>
        <div class="leading-tight">
          <div class="font-extrabold tracking-wide text-[15px]">SemiGem<span class="text-accent">-Sim</span></div>
          <div class="text-[10px] text-mute tracking-wider">SEMI E30 GEM · E5 SECS-II · E37 HSMS — Equipment Simulator</div>
        </div>
      </div>
      <div class="flex items-center gap-2 ml-4">
        <div v-for="c in chips" :key="c.k" class="flex items-center gap-1.5 rounded-md border px-2 py-1 text-[11px]" :class="toneCls[c.t]">
          <span class="font-bold opacity-70 text-[9.5px] tracking-wider">{{ c.k }}</span>
          <span class="mono font-semibold">{{ c.v }}</span>
        </div>
        <div v-if="alarmCount" class="flex items-center gap-1.5 rounded-md border border-red-500/60 bg-red-500/20 px-2 py-1 text-[11px] text-red-200 animate-pulse">
          ⚠ <span class="font-bold">{{ alarmCount }} ACTIVE ALARM</span>
        </div>
      </div>
      <div class="ml-auto flex items-center gap-4 text-[11px]">
        <span class="mono text-dim">{{ clock }}</span>
        <span class="flex items-center gap-1.5" :class="connected ? 'text-eh' : 'text-alarm'">
          <span class="lamp" :class="connected ? 'lamp-on-g' : 'lamp-on-r'" />{{ connected ? 'ENGINE LINKED' : 'RECONNECTING…' }}
        </span>
        <a href="https://github.com/Wayne930105/SemiGem-Sim" target="_blank" class="text-mute hover:text-ink" title="Source">GitHub ↗</a>
      </div>
    </header>

    <!-- ===== 三欄戰情室 ===== -->
    <main class="flex-1 min-h-0 grid grid-cols-1 xl:grid-cols-[330px_minmax(0,1fr)_minmax(400px,31%)] gap-3 p-3">
      <!-- 左：Host / 劇本 / 故障注入 -->
      <aside class="scroll flex flex-col gap-3 min-h-0 xl:pr-1">
        <ScenarioFaultPanel />
        <HostConsole />
      </aside>

      <!-- 中：狀態機 / 儀表 / 資料表（以 Container Query 依欄寬自動切換 1 / 2 欄） -->
      <section class="scroll flex flex-col gap-3 min-h-0 min-w-0 xl:pr-1 @container">
        <div class="grid grid-cols-1 @3xl:grid-cols-2 gap-3">
          <div class="flex flex-col gap-3 min-w-0">
            <StateDiagram :diagram="commDiagram" :active="s?.comm.state" :path="s?.comm.path ?? []" :last="lastTransition.Communication" :now="now" />
            <StateDiagram :diagram="controlDiagram" :active="s?.control.state" :path="s?.control.path ?? []" :last="lastTransition.Control" :now="now" />
            <StateDiagram :diagram="processDiagram" :active="s?.process.state" :path="s ? [s.process.state] : []" :last="lastTransition.Process" :now="now" />
          </div>
          <div class="flex flex-col gap-3 min-w-0">
            <ChamberPanel />
            <OperatorPanel />
          </div>
        </div>
        <DataTables class="min-h-[320px] shrink-0" />
      </section>

      <!-- 右：封包分析器 -->
      <section class="min-h-[600px] xl:min-h-0">
        <PacketAnalyzer />
      </section>
    </main>

    <!-- ===== Toasts ===== -->
    <div class="fixed bottom-4 left-1/2 -translate-x-1/2 flex flex-col gap-1.5 items-center z-50 pointer-events-none">
      <TransitionGroup name="toast">
        <div v-for="t in toasts" :key="t.id"
             class="pointer-events-auto max-w-[640px] rounded-md border px-3 py-1.5 text-[12px] shadow-lg backdrop-blur"
             :class="t.ok ? 'border-emerald-500/40 bg-[#0b2420]/95 text-emerald-200' : 'border-red-500/50 bg-[#2a1016]/95 text-red-200'">
          {{ t.ok ? '✓' : '⛔' }} {{ t.message }}
        </div>
      </TransitionGroup>
    </div>
  </div>
</template>

<style>
.toast-enter-active, .toast-leave-active { transition: all .2s ease; }
.toast-enter-from, .toast-leave-to { opacity: 0; transform: translateY(8px); }
</style>
