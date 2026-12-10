<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import * as echarts from 'echarts/core'
import { LineChart } from 'echarts/charts'
import { GridComponent, LegendComponent, MarkLineComponent, TooltipComponent } from 'echarts/components'
import { CanvasRenderer } from 'echarts/renderers'
import { useSim } from '../composables/useSim'

echarts.use([LineChart, GridComponent, LegendComponent, MarkLineComponent, TooltipComponent, CanvasRenderer])

const { snapshot, trend } = useSim()
const el = ref<HTMLDivElement>()
let chart: echarts.ECharts | null = null
let ro: ResizeObserver | null = null

const s = computed(() => snapshot.value)
const maxTemp = computed(() => Number(s.value?.ecids.find(e => e.id === 2003)?.value ?? 450))
const activeAlarm = (id: number) => !!s.value?.alarms.find(a => a.alid === id)?.active

const tempTone = computed(() => {
  const t = s.value?.chamber.temp ?? 0
  if (t > maxTemp.value) return 'text-alarm'
  if (t > maxTemp.value - 30) return 'text-warn'
  return 'text-ink'
})

const vacuumOk = computed(() => {
  const c = s.value?.chamber
  return !!c && c.pumpOn && c.pressure <= c.pressureSetpoint * 1.2
})

const procBar = computed(() => {
  const p = s.value?.process
  if (!p) return { pct: 0, label: '', color: '#334155' }
  switch (p.state) {
    case 'SETUP': return { pct: 100, label: `SETUP · 抽真空/升溫 ${p.setupElapsed.toFixed(1)}s`, color: '#22d3ee', stripe: true }
    case 'EXECUTING': return { pct: p.progress, label: `EXECUTING · ${p.progress.toFixed(0)}% · 剩餘 ${p.remaining.toFixed(1)}s`, color: '#34d399' }
    case 'PAUSED': return { pct: p.progress, label: `PAUSED · ${p.progress.toFixed(0)}%`, color: '#fbbf24' }
    case 'ABORTING': return { pct: 100, label: 'ABORTING · 緊急破真空', color: '#fb923c', stripe: true }
    case 'ALARM': return { pct: 100, label: 'ALARM · START 已鎖定', color: '#f87171' }
    default: return { pct: 0, label: `IDLE · ${p.recipe || '未選配方'}`, color: '#334155' }
  }
})

function render() {
  if (!chart) return
  const data = trend.value
  const t0 = data.length ? data[data.length - 1].t : 0
  chart.setOption({
    series: [
      { data: data.map(p => [(p.t - t0) / 1000, p.temp]), markLine: { data: [{ yAxis: maxTemp.value }] } },
      { data: data.map(p => [(p.t - t0) / 1000, Math.max(p.pressure, 0.001)]) },
    ],
  })
}

function initChart(dom: HTMLDivElement) {
  chart = echarts.init(dom, undefined, { renderer: 'canvas' })
  chart.setOption({
    animation: false,
    grid: { left: 40, right: 46, top: 26, bottom: 22 },
    legend: { top: 0, right: 4, itemWidth: 12, itemHeight: 3, textStyle: { color: '#7f90ab', fontSize: 10 } },
    tooltip: { trigger: 'axis', backgroundColor: '#0c1322', borderColor: '#2a3b58', textStyle: { color: '#d7e1f0', fontSize: 11 },
      valueFormatter: (v: number) => (typeof v === 'number' ? (v < 10 ? v.toPrecision(3) : v.toFixed(1)) : v) },
    xAxis: { type: 'value', min: -150, max: 0, axisLabel: { color: '#4d5d78', fontSize: 9, formatter: '{value}s' },
      splitLine: { lineStyle: { color: '#16223a' } }, axisLine: { lineStyle: { color: '#2a3b58' } } },
    yAxis: [
      { type: 'value', name: '°C', min: 0, max: 600, nameTextStyle: { color: '#f59e0b', fontSize: 9 },
        axisLabel: { color: '#4d5d78', fontSize: 9 }, splitLine: { lineStyle: { color: '#16223a' } } },
      { type: 'log', name: 'Torr', min: 0.01, max: 1000, nameTextStyle: { color: '#22d3ee', fontSize: 9 },
        axisLabel: { color: '#4d5d78', fontSize: 9 }, splitLine: { show: false } },
    ],
    series: [
      { name: 'ChamberTemp', type: 'line', showSymbol: false, lineStyle: { width: 1.6, color: '#f59e0b' }, itemStyle: { color: '#f59e0b' },
        markLine: { symbol: 'none', silent: true, lineStyle: { color: '#f87171', type: 'dashed' },
          label: { formatter: 'MaxTempAlarmLimit {c}', color: '#f87171', fontSize: 9, position: 'insideEndTop' }, data: [] } },
      { name: 'ChamberPressure', type: 'line', yAxisIndex: 1, showSymbol: false, lineStyle: { width: 1.6, color: '#22d3ee' }, itemStyle: { color: '#22d3ee' } },
    ],
  })
  ro = new ResizeObserver(() => chart?.resize())
  ro.observe(dom)
  render()
}

// 圖表容器位於 v-if 內（等第一份快照才渲染），因此以 watch 取得 DOM 後才初始化
watch(el, dom => { if (dom && !chart) initChart(dom) })
onMounted(() => { if (el.value) initChart(el.value) })
onBeforeUnmount(() => { ro?.disconnect(); chart?.dispose() })
watch(trend, render)
</script>

<template>
  <div class="panel flex flex-col @container">
    <div class="panel-title justify-between">
      <span>Chamber · Virtual Sensors (HAL)</span>
      <span class="mono normal-case tracking-normal text-[11px] text-dim">{{ s?.mdln }} · SOFTREV {{ s?.softrev }}</span>
    </div>
    <div class="grid grid-cols-1 @2xl:grid-cols-[230px_minmax(0,1fr)] gap-3 p-3" v-if="s">
      <div class="flex flex-col gap-2.5">
        <div class="grid grid-cols-2 gap-2">
          <div class="rounded-lg border border-edge bg-[#0a1120] p-2.5">
            <div class="lbl">ChamberTemp</div>
            <div class="mono text-2xl font-bold leading-tight" :class="tempTone">{{ s.chamber.temp.toFixed(1) }}<span class="text-xs text-dim ml-0.5">°C</span></div>
            <div class="mono text-[10px] text-mute">SP {{ s.chamber.heaterSetpoint }} · LIM {{ maxTemp }}</div>
          </div>
          <div class="rounded-lg border border-edge bg-[#0a1120] p-2.5">
            <div class="lbl">Pressure</div>
            <div class="mono text-2xl font-bold leading-tight text-accent">{{ s.chamber.pressure < 10 ? s.chamber.pressure.toPrecision(3) : s.chamber.pressure.toFixed(0) }}<span class="text-xs text-dim ml-0.5">Torr</span></div>
            <div class="mono text-[10px] text-mute">SP {{ s.process.targetPressure ?? '—' }}</div>
          </div>
        </div>
        <div class="grid grid-cols-2 gap-x-3 gap-y-1.5 text-[11px] rounded-lg border border-edge bg-[#0a1120] p-2.5">
          <div class="flex items-center gap-1.5"><span class="lamp" :class="s.chamber.heaterOn && 'lamp-on-a'" />Heater</div>
          <div class="flex items-center gap-1.5"><span class="lamp" :class="s.chamber.pumpOn && 'lamp-on-c'" />Vacuum Pump</div>
          <div class="flex items-center gap-1.5"><span class="lamp" :class="vacuumOk && 'lamp-on-g'" />Vacuum OK</div>
          <div class="flex items-center gap-1.5"><span class="lamp" :class="s.chamber.heaterInterlock && 'lamp-on-r'" />Heater ILK</div>
          <div class="flex items-center gap-1.5"><span class="lamp" :class="s.faults.emo && 'lamp-on-r'" />EMO</div>
          <div class="flex items-center gap-1.5"><span class="lamp" :class="(activeAlarm(1001) || activeAlarm(1002) || activeAlarm(1003)) && 'lamp-on-r'" />Alarm</div>
        </div>
        <div>
          <div class="flex justify-between text-[11px] mb-1">
            <span class="mono" :style="{ color: procBar.color === '#334155' ? '#7f90ab' : procBar.color }">{{ procBar.label }}</span>
            <span class="mono text-dim">#{{ s.process.waferCount }}</span>
          </div>
          <div class="h-2.5 rounded bg-[#0a1120] border border-edge overflow-hidden">
            <div class="h-full transition-all duration-200" :class="{ stripes: procBar.stripe }"
                 :style="{ width: procBar.pct + '%', background: procBar.color }" />
          </div>
        </div>
      </div>
      <div ref="el" class="h-[210px] @2xl:h-full @2xl:min-h-[180px]" />
    </div>
  </div>
</template>

<style scoped>
.stripes {
  background-image: linear-gradient(45deg, rgba(255,255,255,.18) 25%, transparent 25%, transparent 50%, rgba(255,255,255,.18) 50%, rgba(255,255,255,.18) 75%, transparent 75%) !important;
  background-size: 14px 14px;
  animation: mv .6s linear infinite;
}
@keyframes mv { to { background-position: 14px 0; } }
</style>
